import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rebuild.backup import create_bundle, verify_bundle
from rebuild.backup_retention import retention_candidates
from rebuild.backup_service import BackupService
from rebuild.core import DatabaseManager
from rebuild.runtime_log import RuntimeLog


class RetentionAndLogTests(unittest.TestCase):
    def test_preview_is_read_only_and_cleanup_includes_manual_backups(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            db = DatabaseManager(path / 'orders.db')
            root = path / 'backups'
            now = datetime(2026, 11, 22, 8, tzinfo=timezone.utc)
            retained = [
                create_bundle(db, root, '自动', now - timedelta(hours=1)),
                create_bundle(db, root, '手动', now - timedelta(hours=2)),
                create_bundle(db, root, '手动', now - timedelta(days=3)),
                create_bundle(db, root, '自动', now - timedelta(days=21)),
            ]
            expired = [
                create_bundle(db, root, '自动', now - timedelta(days=3, hours=1)),
                create_bundle(db, root, '手动', now - timedelta(days=21, hours=1)),
                create_bundle(db, root, '手动', now - timedelta(days=80)),
            ]
            damaged = create_bundle(db, root, '自动', now - timedelta(days=90))
            (damaged / 'manifest.json').write_text('{}', encoding='utf-8')
            unrelated = root / 'private'
            unrelated.mkdir()
            self.assertEqual({p for p, _ in retention_candidates(root, now)}, set(expired))
            self.assertTrue(all(p.exists() for p in expired))
            service = BackupService(db, path / 'backup-state.json')
            service.create('自动', now)
            self.assertTrue(all(p.exists() for p in expired))
            service.state['retention_enabled'] = True
            latest = service.create('手动', now + timedelta(minutes=1))
            self.assertTrue(all(not p.exists() for p in expired))
            self.assertTrue(all(p.exists() for p in [*retained, damaged, unrelated, latest]))
            verify_bundle(latest)
            self.assertTrue(Path(db.db_name).exists())

    def test_keep_latest_three_even_when_all_expired(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            db = DatabaseManager(path / 'orders.db')
            now = datetime.now(timezone.utc)
            root = path / 'backups'
            backups = [create_bundle(db, root, '手动', now-timedelta(days=60+i)) for i in range(4)]
            self.assertEqual([p for p, _ in retention_candidates(root, now)], backups[3:])

    def test_runtime_log_retention_and_failure_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'events.sqlite3'
            log = RuntimeLog(path)
            log.write('启动程序')
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("INSERT INTO events VALUES ('2000-01-01T00:00:00+08:00','过期',1,'')")
            log.write('退出同步', False)
            events = log.entries()
            self.assertEqual([event[1] for event in events], ['退出同步', '启动程序'])
            self.assertEqual(log.entries(events[0][0][:10], failed=True), events[:1])
            self.assertFalse(log.entries('2000-01-01'))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone(), (2,))
