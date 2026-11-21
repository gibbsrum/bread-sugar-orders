import csv
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from rebuild.core import DatabaseManager
from rebuild.backup import create_bundle,verify_bundle
from rebuild.backup_service import BackupService


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=DatabaseManager(self.root/'orders.db')
        self.db.save_product('A1','<script>恶意文本</script>','12.35')
        self.db.save_buyer('001','=HYPERLINK("bad")')
        self.db.add_order('001','A1',820,'微瑕')

    def test_verified_offline_view_and_spreadsheet_safety(self):
        bundle=create_bundle(self.db,self.root/'backups #本地')
        report=verify_bundle(bundle)
        self.assertEqual(report['counts']['orders'],1);self.assertEqual(report['total_cents'],820)
        html=(bundle/'打开查看.html').read_text(encoding='utf-8')
        self.assertIn('&lt;script&gt;恶意文本&lt;/script&gt;',html)
        self.assertNotIn('<script>恶意文本',html)
        self.assertIn('Content-Security-Policy',html)
        self.assertIn('8.20',html)
        with (bundle/'客户资料.csv').open(encoding='utf-8-sig',newline='') as stream:
            row=list(csv.reader(stream))[1]
        self.assertEqual(row[0],"'001")
        self.assertTrue(row[1].startswith("'="))
        with self.db.get_conn() as conn:
            self.assertGreater(conn.execute('SELECT local_revision-uploaded_revision FROM sync_state').fetchone()[0],0)

    def test_tampering_rejected_and_prior_bundle_retained(self):
        directory=self.root/'backups'
        first=create_bundle(self.db,directory)
        with patch.object(self.db,'backup',side_effect=OSError('磁盘满')):
            with self.assertRaises(OSError):create_bundle(self.db,directory)
        self.assertEqual([p.resolve() for p in directory.iterdir() if p.is_dir()],[first])
        verify_bundle(first)
        (first/'购买明细.csv').write_text('damage')
        with self.assertRaisesRegex(ValueError,'校验失败'):verify_bundle(first)

    def test_schedule_catchup_retry_and_restart(self):
        clock=datetime(2026,11,20,tzinfo=timezone.utc)
        service=BackupService(self.db,self.root/'state.json')
        self.assertTrue(service.due(clock));service.create(clock=clock)
        self.assertFalse(service.due(clock+timedelta(hours=5)))
        self.assertTrue(service.due(clock+timedelta(hours=6)))
        again=BackupService(self.db,service.path)
        self.assertEqual(again.state['last_success'],clock.isoformat())
        last=again.state['last_bundle']
        with patch('rebuild.backup_service.create_bundle',side_effect=OSError('无写入权限')):
            with self.assertRaises(OSError):again.create(clock=clock+timedelta(hours=6))
        self.assertEqual(again.state['last_bundle'],last)
        self.assertFalse(again.due(clock+timedelta(hours=6,minutes=10)))
        self.assertTrue(again.due(clock+timedelta(hours=6,minutes=15)))
        verify_bundle(last)
