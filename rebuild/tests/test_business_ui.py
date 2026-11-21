import tempfile
import unittest
from unittest.mock import patch
import test_ui


class BusinessUITests(unittest.TestCase):
    setUp=test_ui.UITests.setUp
    scan=test_ui.UITests.scan

    def test_full_shipping_and_unship_ignore_product_filter(self):
        self.app.db.save_product('B2','另一个商品','5')
        self.app.db.add_order('001','A1');self.app.db.add_order('001','B2')
        self.app.search_entry.set('001');self.app.search_prod_entry.set('A1');self.app.load_checkout_data()
        self.assertEqual(len(self.app.tree_checkout.get_children()),1)
        self.alerts.askyesno.return_value=True
        self.app.do_checkout()
        with self.app.db.get_conn() as conn:self.assertEqual(conn.execute('SELECT COUNT(*) FROM orders WHERE batch_num=1').fetchone()[0],2)
        self.app.batch_cbox.set('批次 1');self.app.load_checkout_data()
        self.assertEqual(len(self.app.tree_checkout.get_children()),1)
        self.app.undo_checkout_batch()
        with self.app.db.get_conn() as conn:self.assertEqual(conn.execute('SELECT COUNT(*) FROM orders WHERE batch_num=0').fetchone()[0],2)

    def test_ambiguous_customer_is_never_auto_shipped(self):
        self.app.db.save_buyer('003','客户甲同名')
        self.app.db.add_order('001','A1');self.app.db.add_order('003','A1')
        self.app.search_entry.set('客户甲');self.app.load_checkout_data()
        self.assertEqual(len(self.app.tree_checkout.get_children()),2)
        self.app.do_checkout()
        self.alerts.showwarning.assert_called()
        with self.app.db.get_conn() as conn:self.assertEqual(conn.execute('SELECT COUNT(*) FROM orders WHERE batch_num>0').fetchone()[0],0)

    def test_customer_change_resets_credit_but_alias_lookup_keeps_group(self):
        self.app.db.add_order('001','A1');self.app.db.add_order('002','A1')
        self.app.search_entry.set('001');self.app.load_checkout_data();self.app.prepay_var.set('25')
        self.app.search_entry.set('002');self.app.load_checkout_data()
        self.assertEqual(self.app.prepay_var.get(),'0')
        self.app.db.rename_buyer('001','最新昵称')
        self.app.search_entry.set('客户甲');self.app.load_checkout_data()
        self.assertEqual(len(self.app.tree_checkout.get_children()),1)
        self.assertEqual(self.app.receipt_bill()['snapshot']['label'],'最新昵称')
