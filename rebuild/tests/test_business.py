import json
import tempfile
import unittest
from pathlib import Path
from rebuild.core import DatabaseManager
from rebuild.import_xlsx import parse_paste
from rebuild.snapshot import export,validate


class BusinessTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.db=DatabaseManager(Path(self.temp.name)/'orders.db')
        self.db.save_product('A1','原商品','12.35');self.db.save_product('B2','另一商品','5')
        for code,name in [('001','客户甲'),('002','客户乙'),('003','客户乙同名')]:self.db.save_buyer(code,name)

    def test_group_ship_partial_and_complete_batch_undo_never_reuses(self):
        a=self.db.add_order('001','A1');b=self.db.add_order('002','B2');other=self.db.add_order('003','A1')
        self.db.bind_buyer('002','001')
        self.assertEqual(self.db.resolve_group('002'),'001')
        with self.assertRaises(ValueError):self.db.ship('客户乙')
        with self.assertRaises(ValueError):self.db.ship('001',[a,other])
        batch,count=self.db.ship('002',[a]);self.assertEqual(count,1)
        batch2,count2=self.db.ship('001');self.assertGreater(batch2,batch);self.assertEqual(count2,1)
        self.assertEqual(self.db.unship('002',batch),1)
        batch3,_=self.db.ship('001',[a]);self.assertGreater(batch3,batch2)
        with self.db.get_conn() as conn:
            self.assertEqual(conn.execute('SELECT batch_num FROM orders WHERE order_id=?',(other,)).fetchone()[0],0)
            validate(export(conn))

    def test_binding_canonicalizes_and_preserves_distinct_old_packages(self):
        self.db.add_order('001','A1');self.db.ship('001')
        self.db.add_order('002','A1');self.db.ship('002')
        self.db.bind_buyer('003','002')
        self.db.bind_buyer('001','003')
        self.assertEqual(self.db.resolve_group('001'),'002')
        with self.db.get_conn() as conn:
            batches=conn.execute('SELECT DISTINCT batch_num FROM orders').fetchall()
            self.assertEqual(len(batches),2)
            validate(export(conn))
        with self.assertRaises(ValueError):self.db.bind_buyer('002','001')
        self.db.unbind_buyer('001')
        self.assertEqual(self.db.resolve_group('001'),'001')

    def test_atomic_import_and_unchanged_replay(self):
        valid={'code':'C3','name':'新增','price_cents':500}
        with self.assertRaises(ValueError):self.db.import_records([valid,{'code':'D4','name':'异常','price_cents':-1}],'products')
        self.assertIsNone(self.db.get_product('C3'))
        self.assertEqual(self.db.import_records([valid],'products'),(1,0))
        before=self.db.sync_status()['local_revision']
        self.assertEqual(self.db.import_records([valid],'products'),(0,1))
        self.assertEqual(self.db.sync_status()['local_revision'],before)
        with self.assertRaises(ValueError):self.db.import_records([valid,valid],'products')

    def test_locked_name_import_rolls_back_every_row(self):
        self.db.rename_buyer('001','人工锁定名')
        with self.assertRaises(ValueError):self.db.import_records([{'code':'004','name':'新客户'},{'code':'001','name':'导入名'}],'customers')
        self.assertIsNone(self.db.get_buyer('004'))
        self.assertEqual(self.db.restore_buyer_name('001'),'客户甲')
        self.assertEqual(self.db.get_buyer('001')[3],0)
        self.db.import_records([{'code':'001','name':'最新名'}],'customers')
        with self.db.get_conn() as conn:
            self.assertEqual(conn.execute('SELECT new_name FROM buyer_history_log ORDER BY log_id DESC LIMIT 1').fetchone()[0],'最新名')

    def test_remove_restore_is_atomic_and_preserves_snapshots(self):
        one=self.db.add_order('001','A1',820,'微瑕');two=self.db.add_order('002','B2')
        self.db.ship('002')
        with self.assertRaises(ValueError):self.db.remove_orders([one,two])
        self.assertEqual(self.db.remove_orders([one]),1)
        with self.assertRaises(ValueError):self.db.delete_product('A1')
        with self.assertRaises(ValueError):self.db.delete_buyer('001')
        event=self.db.removed_orders()[0]['id']
        self.db.restore_removed(event)
        self.assertEqual(self.db.removed_orders(),[])
        with self.assertRaises(ValueError):self.db.restore_removed(event)
        with self.db.get_conn() as conn:
            self.assertEqual(conn.execute('SELECT price_cents,original_price_cents,discount_reason FROM orders WHERE order_id=?',(one,)).fetchone(),(820,1235,'微瑕'))
            validate(export(conn))

    def test_paste_headers_quoted_newline_and_invalid_price(self):
        parsed=parse_paste('商品编号\t商品名称\t单价\nA1\t"完整\n商品名称"\t12.35','products')
        self.assertEqual(parsed[0]['name'],'完整\n商品名称')
        self.assertEqual(parsed[0]['price_cents'],1235)
        customers=parse_paste('客户名称\t客户编号\n客户\t001','customers')
        self.assertEqual(customers[0]['code'],'001')
        for text in ('A1\t商品\t-5','A1\t商品\t¥5','A1\t商品\t5\nA1\t重复\t6'):
            with self.assertRaises(ValueError):parse_paste(text,'products')
