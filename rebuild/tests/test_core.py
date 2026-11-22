import sqlite3
import tempfile
import unittest
from pathlib import Path
from rebuild.core import DatabaseManager, classify, TransactionConnection
from rebuild.sync import SyncGate


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.db'
        self.db = DatabaseManager(self.path)
        self.db.save_product('12A', '原商品', '12.35')
        self.db.save_buyer('0012', '客户原名')

    def test_codes_and_unknown_customers(self):
        self.assertEqual(classify('0012'), ('buyer', '0012'))
        self.assertEqual(classify('12A'), ('product', '12A'))
        self.assertEqual(classify('12a'), ('product', '12A'))
        for value in ('-1', '0', '客户', '12;名字;时间', '12 A'):
            with self.assertRaises(ValueError):
                classify(value)
        with self.assertRaisesRegex(ValueError, '未建档'):
            self.db.add_order('999', '12A')
        self.assertIsNone(self.db.get_buyer('999'))

    def test_historical_price_and_no_order_time(self):
        self.db.add_order('0012', '12A')
        self.db.save_product('12A', '商品新名', '9.99')
        self.db.add_order('0012', '12A')
        with self.db.get_conn() as conn:
            rows = conn.execute('SELECT prod_name,price_cents,create_time FROM orders ORDER BY order_id').fetchall()
            columns = [row[1] for row in conn.execute('PRAGMA table_info(orders)')]
        self.assertEqual([(r[0], r[1]) for r in rows], [('原商品', 1235), ('商品新名', 999)])
        self.assertNotIn('order_time', columns)
        self.assertTrue(all(r[2] for r in rows))

    def test_name_history_and_protection(self):
        self.db.save_buyer('0012', '客户新名')
        with self.db.get_conn() as conn:
            self.assertEqual(conn.execute('SELECT old_name,new_name FROM buyer_history_log').fetchall(), [('客户原名', '客户新名')])
            conn.execute('UPDATE buyers SET is_manual=1 WHERE buyer_id=?', ('0012',))
        with self.assertRaisesRegex(ValueError, '锁定'):
            self.db.save_buyer('0012', '客户其他名')
        self.assertEqual(self.db.get_buyer('0012')[1], '客户新名')

    def test_pending_revision_survives_restart_and_backup(self):
        self.db.add_order('0012', '12A')
        state = DatabaseManager(self.path).sync_status()
        self.assertGreater(state['local_revision'], state['uploaded_revision'])
        self.assertIsNone(state['last_upload'])
        dest = self.db.backup(Path(self.temp.name) / 'backup.db')
        with sqlite3.connect(dest, factory=TransactionConnection) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0], 1)
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_failure_never_looks_successful(self):
        gate = SyncGate()
        self.assertTrue(gate.run(lambda: None))
        def fail():
            raise OSError('上传失败')
        self.assertFalse(gate.run(fail))
        self.assertFalse(gate.ready)
        self.assertFalse(gate.can_close())
        self.assertTrue(gate.can_close(explicitly_keep_unsynced=True))
        self.assertEqual(gate.error, '上传失败')


if __name__ == '__main__':
    unittest.main()
