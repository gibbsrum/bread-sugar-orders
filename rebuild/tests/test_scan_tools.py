from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from rebuild.preferences import Preferences, validate_keys, DEFAULTS
import test_ui


class ScanToolTests(unittest.TestCase):
    setUp = test_ui.UITests.setUp
    scan = test_ui.UITests.scan
    # Keep separate cases without inheriting the older generic UI cases twice.
    def test_session_discount_applies_to_scan_and_manual_until_cleared(self):
        self.assertIsNone(self.app.session_discount)
        self.app.db.save_product('B2', '另一商品', '1.01')
        for value in ('NaN', '0', '10', '8.123'):
            with self.assertRaises(ValueError):
                self.app.set_session_discount(value)
        self.app.set_session_discount('8.5')
        self.assertIn('8.5 折', self.app.session_discount_banner.cget('text'))
        self.assertEqual(self.app.session_discount_banner.winfo_manager(), 'pack')
        self.scan('A1')
        self.scan('001')
        self.app.cancel_pair()
        self.app.manual_prod_entry.set('B2')
        self.app.manual_buyer_entry.set('002')
        self.app.submit_manual_entry()
        self.app.set_session_discount(None)
        self.assertEqual(self.app.session_discount_banner.winfo_manager(), '')
        self.scan('A1')
        self.scan('002')
        with self.app.db.get_conn() as conn:
            rows = conn.execute('SELECT price_cents,original_price_cents,discount_reason FROM orders ORDER BY order_id').fetchall()
        self.assertEqual(rows, [(1050,1235,'全场折扣 8.5 折'),(86,101,'全场折扣 8.5 折'),(1235,1235,'')])
        self.assertNotIn('session_discount', self.app.preferences.value)

    def test_discount_once_and_confirmed_repeat(self):
        self.app.keep_prod_var.set(True)
        self.scan('A1')
        self.app.set_discount('A1', '8.20', '微瑕', False)
        self.scan('001')
        self.assertIsNone(self.app.discount)
        self.scan('001'); self.scan('001')
        with self.app.db.get_conn() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0], 1)
        self.app.confirm_second()
        with self.app.db.get_conn() as conn:
            rows = conn.execute('SELECT price_cents,original_price_cents,discount_reason FROM orders ORDER BY order_id').fetchall()
        self.assertEqual(rows, [(820, 1235, '微瑕'), (1235, 1235, '')])
        self.assertEqual(self.app.db.get_product('A1')[2], 12.35)
        self.assertIsNone(self.app.pending_second)

    def test_continuous_discount_switch_product_and_cancel(self):
        self.app.keep_prod_var.set(True)
        self.scan('A1'); self.app.set_discount('A1','9','折扣',True)
        self.scan('001'); self.scan('002')
        self.assertIsNotNone(self.app.discount)
        self.app.db.save_product('B2','另一商品','15')
        self.scan('b2')
        self.assertEqual(self.app.current_product[0], 'A1')
        self.app.cancel_pair()
        self.scan('b2')
        self.assertEqual(self.app.current_product[0], 'B2')
        self.assertIsNone(self.app.discount)
        self.app.cancel_pair()
        self.assertIsNone(self.app.current_product)
        self.assertIsNone(self.app.current_buyer)

    def test_undo_preserves_audit_and_refuses_shipped(self):
        self.scan('A1'); self.scan('001')
        self.app.undo_recent()
        with self.app.db.get_conn() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0],0)
            self.assertEqual([r[0] for r in conn.execute('SELECT action FROM entry_audit ORDER BY id')],['create','undo'])
        self.scan('A1'); self.scan('002')
        with self.app.db.get_conn() as conn: conn.execute('UPDATE orders SET batch_num=1')
        self.app.undo_recent()
        with self.app.db.get_conn() as conn: self.assertEqual(conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0],1)
        self.assertIn('已经发货',self.app.lbl_sys_msg.cget('text'))

    def test_discount_reason_can_be_checked_in_order_detail(self):
        self.scan('A1'); self.app.set_discount('A1','8.20','微瑕折扣')
        self.scan('001'); self.app.search_entry.set('001'); self.app.load_checkout_data()
        self.app.tree_checkout.selection_set(self.app.tree_checkout.get_children()[0])
        self.app.show_order_detail()
        text=self.alerts.showinfo.call_args.args[1]
        self.assertIn('原价：¥12.35',text)
        self.assertIn('成交价：¥8.20',text)
        self.assertIn('微瑕折扣',text)

    def test_shortcuts_respect_blocking_dialog_and_page(self):
        with patch.object(self.app,'toggle_mode') as toggle:
            self.app.sync_ui.failure('启动','断网')
            self.app.dispatch_action(toggle)
            toggle.assert_not_called()


class PreferenceTests(unittest.TestCase):
    def test_conflicts_and_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            prefs=Preferences(Path(folder)/'prefs.json')
            keys=dict(DEFAULTS); keys['discount']='F6'
            with self.assertRaises(ValueError): validate_keys(keys)
            keys['discount']='Control-d'
            prefs.value['keys']=keys; prefs.value['volume']=65; prefs.save()
            again=Preferences(prefs.path)
            self.assertEqual(again.value['keys']['discount'],'Control-d')
            self.assertEqual(again.value['volume'],65)
