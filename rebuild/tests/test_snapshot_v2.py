import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from rebuild.core import DatabaseManager, now
from rebuild.snapshot import export, replace, validate


class SnapshotV2Tests(unittest.TestCase):
    def test_discount_and_undo_survive_snapshot_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            a=DatabaseManager(Path(folder)/'a.db'); b=DatabaseManager(Path(folder)/'b.db')
            a.save_product('A1','商品','12.35'); a.save_buyer('01','客户')
            a.add_order('01','A1',820,'微瑕')
            removed=a.add_order('01','A1'); a.undo_entry(removed)
            with a.get_conn() as conn: doc=export(conn)
            with b.get_conn() as conn: replace(conn,doc)
            with b.get_conn() as conn:
                self.assertEqual(conn.execute('SELECT price_cents,original_price_cents,discount_reason FROM orders').fetchall(),[(820,1235,'微瑕')])
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM entry_audit').fetchone()[0],3)

    def test_v1_upgrade_does_not_drop_invalid_rows(self):
        stamp=now()
        doc={'format':1,'tables':{'products':[['A1','商品',2,stamp]],'buyers':[['1','客户','1',0]],'orders':[[1,'1','A1',stamp,0,'商品',200]],'buyer_history_log':[]}}
        result=validate(doc)
        self.assertEqual(result['format'],2)
        self.assertEqual(result['tables']['orders'][0][-2:],[200,''])
        self.assertEqual(doc['format'],1)
        doc['tables']['orders'][0].pop()
        with self.assertRaises(ValueError): validate(doc)

    def test_schema_upgrade_does_not_mark_clean_data_as_unsent(self):
        with tempfile.TemporaryDirectory() as folder:
            db=DatabaseManager(Path(folder)/'old.db')
            db.save_product('A1','旧档案商品','3.25'); db.save_buyer('1','客户'); db.add_order('1','A1')
            with db.get_conn() as conn:
                conn.execute('ALTER TABLE orders DROP COLUMN original_price_cents')
                conn.execute('ALTER TABLE orders DROP COLUMN discount_reason')
                conn.execute('UPDATE sync_state SET uploaded_revision=local_revision')
            before=db.sync_status()
            upgraded=DatabaseManager(db.db_name)
            self.assertEqual(upgraded.sync_status()['local_revision'],before['local_revision'])
            self.assertEqual(upgraded.sync_status()['uploaded_revision'],before['uploaded_revision'])
            with upgraded.get_conn() as conn:
                self.assertEqual(conn.execute('SELECT original_price_cents FROM orders').fetchone()[0],325)
