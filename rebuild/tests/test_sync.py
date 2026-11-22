import base64
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from rebuild.core import DatabaseManager
from rebuild.snapshot import encode, sha, export
from rebuild.sync import SnapshotSync
from rebuild.transport import SyncError


class Server:
    def __init__(self):
        self.head = {'revision': 0, 'snapshot_id': None}
        self.parts, self.replays = {}, {}
        self.fail_commit_once = False
        self.corrupt = False
        self.failure = None
        self.calls = []

    def call(self, path, method='GET', body=None, request_id=None):
        self.calls.append(path)
        if self.failure:
            raise self.failure
        if request_id in self.replays:
            return copy.deepcopy(self.replays[request_id])
        if path == '/auth/whoami':
            return {'role': 'scanner'}
        if path == '/rebuild/chunks':
            self.parts[(body['snapshot_id'], body['part'])] = copy.deepcopy(body)
            result = {'snapshot_id': body['snapshot_id'], 'part': body['part'], 'sha256': body['sha256']}
        elif path == '/rebuild/commit':
            if body['expected_revision'] != self.head['revision']:
                raise SyncError('版本冲突', 409)
            parts = sorted((v for (s, _), v in self.parts.items() if s == body['snapshot_id']), key=lambda r:r['part'])
            self.head = {'revision': self.head['revision']+1, 'snapshot_id': body['snapshot_id'], 'sha256': body['sha256'], 'total': len(parts),
                         'created_at': '2026-11-21T15:20:51.010Z'}
            result = copy.deepcopy(self.head)
            self.replays[request_id] = result
            if self.fail_commit_once:
                self.fail_commit_once = False
                raise SyncError('提交已到云端但响应丢失')
        elif path == '/rebuild/head':
            return copy.deepcopy(self.head)
        else:
            segments = path.split('/')
            result = copy.deepcopy(self.parts[(segments[3], int(segments[5]))])
            if self.corrupt:
                result['content'] = base64.b64encode(b'damaged').decode()
            return result
        self.replays[request_id] = result
        return copy.deepcopy(result)


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.server = Server()
        self.a = DatabaseManager(Path(self.tmp.name)/'a.db')
        self.b = DatabaseManager(Path(self.tmp.name)/'b.db')

    def sync(self, db):
        return SnapshotSync(db, self.server, 'test-scope').run()

    def seed(self, db):
        db.save_product('A1', '商品', '3.25')
        db.save_buyer('001', '客户')
        db.add_order('001', 'A1')

    def data(self, db):
        with db.get_conn() as conn:
            return export(conn)

    def test_sequential_two_computers(self):
        self.seed(self.a)
        self.sync(self.a); self.sync(self.b)
        self.assertEqual(self.data(self.a), self.data(self.b))
        self.b.add_order('001', 'A1')
        self.sync(self.b); self.sync(self.a)
        self.assertEqual(len(self.data(self.a)['tables']['orders']), 2)
        self.assertEqual(self.server.head['revision'], 2)
        self.assertIsNotNone(self.a.sync_status()['last_download'])

    def test_database_version_time_tracks_changes_not_repeat_downloads(self):
        self.assertIsNone(self.a.sync_status()['data_version_time'])
        self.seed(self.a)
        local_time = self.a.sync_status()['data_version_time']
        self.assertIsNotNone(local_time)
        self.sync(self.a)
        self.assertEqual(self.a.sync_status()['data_version_time'], local_time)
        self.assertEqual(self.a.sync_status()['cloud_version_time'], self.server.head['created_at'])
        with patch('rebuild.core.now', return_value='2026-11-22T10:00:00+08:00'):
            self.sync(self.b)
        with patch('rebuild.core.now', return_value='2026-11-22T11:00:00+08:00'):
            self.sync(self.b)
        state = self.b.sync_status()
        self.assertEqual(state['data_version_time'], '2026-11-22T10:00:00+08:00')
        self.assertEqual(state['last_download'], '2026-11-22T11:00:00+08:00')
        self.assertEqual(state['cloud_version_time'], '2026-11-21T15:20:51.010Z')

    def test_lost_commit_response_retries_exact_request_after_restart(self):
        self.seed(self.a)
        self.server.fail_commit_once = True
        with self.assertRaises(SyncError): self.sync(self.a)
        self.assertIsNone(self.a.sync_status()['last_upload'])
        self.a = DatabaseManager(self.a.db_name)
        self.sync(self.a)
        self.assertEqual(self.server.head['revision'], 1)
        self.assertEqual(len(self.data(self.a)['tables']['orders']), 1)

    def test_conflicting_cloud_does_not_overwrite_local(self):
        self.sync(self.a); self.sync(self.b)
        self.seed(self.a); self.sync(self.a)
        self.seed(self.b)
        before = self.data(self.b)
        with self.assertRaises(SyncError): self.sync(self.b)
        self.assertEqual(self.data(self.b), before)
        self.assertIsNone(self.b.sync_status()['last_upload'])
        self.assertEqual(self.server.head['revision'], 1)

    def test_corruption_does_not_replace_local(self):
        self.seed(self.a); self.sync(self.a)
        before = self.data(self.b)
        self.server.corrupt = True
        with self.assertRaisesRegex(RuntimeError, '校验失败'): self.sync(self.b)
        self.assertEqual(self.data(self.b), before)
        self.assertIsNone(self.b.sync_status()['last_download'])

    def test_network_and_auth_failure_preserve_data_and_times(self):
        self.seed(self.a)
        for error in (SyncError('断网'), SyncError('授权过期', 401), SyncError('超时')):
            self.server.failure = error
            with self.assertRaises(SyncError): self.sync(self.a)
            self.assertEqual(len(self.data(self.a)['tables']['orders']), 1)
            self.assertIsNone(self.a.sync_status()['last_upload'])

    def test_connection_binding_prevents_wrong_cloud(self):
        self.sync(self.a)
        with self.assertRaisesRegex(RuntimeError, '另一云端'):
            SnapshotSync(self.a, self.server, 'wrong-scope').run()

    def test_new_change_during_uncertain_upload_is_never_downloaded_over(self):
        self.seed(self.a)
        self.server.fail_commit_once = True
        with self.assertRaises(SyncError): self.sync(self.a)
        self.a.add_order('001','A1')
        with self.assertRaisesRegex(RuntimeError, '又有修改'): self.sync(self.a)
        self.assertEqual(len(self.data(self.a)['tables']['orders']), 2)
        self.sync(self.a)
        self.assertEqual(self.server.head['revision'], 2)

    def test_cloud_changes_during_download_does_not_replace_local(self):
        self.seed(self.a); self.sync(self.a)
        original = self.server.call
        heads = 0
        def changing(path, *args, **kwargs):
            nonlocal heads
            result = original(path, *args, **kwargs)
            if path == '/rebuild/head':
                heads += 1
                if heads == 2: result['revision'] += 1
            return result
        self.server.call = changing
        with self.assertRaisesRegex(RuntimeError, '下载期间更新'):
            self.sync(self.b)
        self.assertEqual(self.data_empty(self.b), 0)
        self.assertIsNone(self.b.sync_status()['last_download'])

    def data_empty(self, db):
        with db.get_conn() as conn:
            return conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0]
