"""真实Tk控件检查，需图形会话；语音和提示框替换为测试桩。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from rebuild.ui import OMSApp


class UITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.speech = patch.object(OMSApp, 'speak_text')
        self.speech.start()
        self.addCleanup(self.speech.stop)
        self.alert = patch('rebuild.ui.messagebox')
        self.alerts = self.alert.start()
        self.addCleanup(self.alert.stop)
        self.sync_alert = patch('rebuild.sync_ui.messagebox', self.alerts)
        self.sync_alert.start()
        self.addCleanup(self.sync_alert.stop)
        for module in ('rebuild.business_ui.messagebox','rebuild.backup_ui.messagebox'):
            substitute=patch(module,self.alerts);substitute.start();self.addCleanup(substitute.stop)
        self.app = OMSApp(Path(self.temp.name) / 'ui.db', local_demo=True)
        self.app.withdraw()
        self.addCleanup(self.app.destroy)
        self.app.db.save_product('A1', '完整商品名', '12.35')
        self.app.db.save_buyer('001', '客户甲')
        self.app.db.save_buyer('002', '客户乙')
        self.app.update()

    def scan(self, code):
        self.app.scan_entry.insert(0, code)
        self.app.process_scan_input()

    def test_all_product_changes_open_without_selection(self):
        app = self.app
        app.geometry('1060x740+100+65')
        app.deiconify()
        app.update()
        app.db.save_product('B2', '旧商品', '8')
        app.db.import_records([
            {'code': 'A1', 'name': '新版甲', 'price_cents': 1200},
            {'code': 'B2', 'name': '新版乙', 'price_cents': 800},
            {'code': 'C3', 'name': '新建品', 'price_cents': 900},
        ], 'products')
        self.assertEqual([row[0] for row in app.db.product_import_history()], ['B2', 'A1'])
        self.assertFalse(app.tree_prod.selection())
        app.show_product_import_history()
        app.update()
        dialog = next(w for w in app.winfo_children()
                      if getattr(w, 'title', lambda: None)() == '商品变更记录')
        content = next(w for w in dialog.winfo_children() if w.winfo_class() == 'Text').get('1.0', 'end')
        self.assertIn('商品 B2', content)
        self.assertIn('商品 A1', content)
        self.assertNotIn('商品 C3', content)
        for coord, size in (('rootx', 'width'), ('rooty', 'height')):
            center = lambda window: getattr(window, 'winfo_' + coord)() + getattr(window, 'winfo_' + size)() / 2
            self.assertLess(abs(center(dialog) - center(app)), 40)
        dialog.destroy()

    def test_autocomplete_sizes_to_text_and_scrolls_when_capped(self):
        from tkinter import font

        self.app.geometry('1060x740+10+10')
        self.app.deiconify()
        self.app.update()
        entry = self.app.manual_prod_entry
        name = '全年限定奶油面包手帐装饰与复古邮票套装' * 2
        self.app.update_combobox_autocomplete(entry, [('A1', name)])
        self.app.update()
        listing = entry.custom_listbox
        metrics = font.Font(root=self.app, font=listing.cget('font'))
        self.assertGreaterEqual(listing.winfo_width(), metrics.measure('A1 | ' + name))
        popup = entry.custom_popdown
        right_edge = self.app.winfo_rootx() + self.app.winfo_width()
        self.assertEqual(popup.winfo_rootx(), min(entry.winfo_rootx(), right_edge - popup.winfo_width()))
        self.assertEqual(popup.winfo_rooty(), entry.winfo_rooty() + entry.winfo_height())
        self.app.update_combobox_autocomplete(entry, [('A1', name * 4)] * 15)
        self.app.update()
        self.assertTrue(all(scrollbar.winfo_ismapped() for scrollbar in entry.autocomplete_scrollbars))
        self.assertLessEqual(entry.custom_popdown.winfo_width(), self.app.winfo_width())
        listing.selection_set(0)
        self.app.choose_autocomplete(entry)
        self.assertEqual(entry.get(), 'A1 | ' + name * 4)
        self.assertIsNone(entry.custom_popdown)
        self.app.update_combobox_autocomplete(entry, [('A1', name)])
        self.app.update_combobox_autocomplete(entry, [])
        self.assertIsNone(entry.custom_popdown)

    def test_workspace_navigation_and_button_shortcuts(self):
        for index, button in enumerate(self.app.navigation_buttons):
            button.invoke()
            self.app.update()
            self.assertEqual(self.app.notebook.index('current'), index)
            self.assertTrue(button.instate(['selected']))
        self.assertEqual(self.app.shortcut_controls['discount'].cget('text'), '快速折扣（F7）')
        self.app.preferences.value['keys']['discount'] = 'F10'
        self.app.refresh_shortcuts()
        self.assertEqual(self.app.shortcut_controls['discount'].cget('text'), '快速折扣（F10）')

    def test_pair_locked_mode_and_historical_receipt(self):
        self.scan('001')
        self.assertIsNone(self.app.current_product)
        self.scan('a1')
        self.assertEqual(self.app.current_product[0], 'A1')
        with self.app.db.get_conn() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0], 0)
        self.scan('001')
        self.assertIsNone(self.app.current_product)
        self.app.keep_prod_var.set(True)
        self.scan('A1')
        self.scan('002')
        self.scan('001')
        self.app.db.save_product('A1', '改价新名称', '9.99')
        self.scan('001')
        self.app.confirm_second()
        self.app.search_entry.set('001')
        self.app.load_checkout_data()
        rows = self.app.tree_checkout.get_children()
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(len(self.app.tree_checkout.item(r, 'values')) == 8 for r in rows))
        self.app.prepay_var.set('10')
        buyer, prepay, total, due, stamp, items = self.app._aggregate_receipt_data()
        self.assertAlmostEqual(total, 34.69)
        self.assertAlmostEqual(due, 24.69)
        self.assertEqual(len(items), 2)
        self.app.generate_stats_chart()
        self.app.show_daily_detail(__import__('datetime').date.today().isoformat())

    def test_lan_owner_stays_green_after_local_change(self):
        app = self.app
        app.local_demo = False
        app.sync_ui.lan = True
        app.sync_gate.ready = True
        app.db.add_order('001', 'A1')
        state = app.db.sync_status()
        self.assertGreater(state['local_revision'], state['uploaded_revision'])
        app.after_cancel(app._status_job)
        app.poll_db_timestamp()
        self.assertIn('本机持有录单权', app.lbl_sync_time.cget('text'))
        self.assertEqual(app.lbl_sync_time.cget('bg'), '#ECFDF3')

    def test_lan_status_colors(self):
        app = self.app
        app.local_demo = False
        app.sync_ui.lan = True
        for busy, ready, error, bg in [
            (True, False, '', '#EFF8FF'),
            (False, False, '另一台电脑持有录单权 · 当前只读', '#FFF0D5'),
            (False, False, '连接失败', '#FEE4E2'),
            (False, True, '', '#ECFDF3'),
        ]:
            app.sync_ui.busy = busy
            app.sync_gate.ready, app.sync_gate.error = ready, error
            app.after_cancel(app._status_job)
            app.poll_db_timestamp()
            self.assertEqual(app.lbl_sync_time.cget('bg'), bg)

    def test_unknown_customer_does_not_create_order(self):
        self.scan('A1')
        self.scan('999')
        with self.app.db.get_conn() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0], 0)
        self.assertIn('未建档', self.app.lbl_sys_msg.cget('text'))
        self.assertIsNone(self.app.db.get_buyer('999'))

    def test_checkboxes_use_shipping_column(self):
        self.app.db.add_order('001', 'A1')
        self.app.load_checkout_data()
        self.app.toggle_all_checks()
        row = self.app.tree_checkout.item(self.app.tree_checkout.get_children()[0], 'values')
        self.assertEqual(row[0], '☑')
        self.assertEqual(row[7], '未发货')

    def test_shift_range_checks_only_unshipped_in_display_order(self):
        order_ids = [self.app.db.add_order('001', 'A1') for _ in range(5)]
        with self.app.db.get_conn() as conn:
            conn.execute('UPDATE orders SET batch_num=1 WHERE order_id=?', (order_ids[2],))
        self.app.deiconify()
        self.app.notebook.select(1)
        self.app.search_entry.set('001')
        self.app.batch_cbox.set('全部')
        self.app.load_checkout_data()
        self.app.update()
        tree = self.app.tree_checkout

        def click(row, shift=False):
            tree.see(row)
            self.app.update()
            x, y, _, _ = tree.bbox(row, 'check')
            for event in ('<ButtonPress-1>', '<ButtonRelease-1>'):
                tree.event_generate(event, x=x+5, y=y+5, state=1 if shift else 0)
            self.app.update()

        def checked():
            return [row for row in tree.get_children() if tree.set(row, 'check') == '☑']

        rows = tree.get_children()
        click(rows[0])
        selected = tree.selection()
        click(rows[3], shift=True)
        self.assertEqual(checked(), [rows[0], rows[1], rows[3]])
        self.assertEqual(tree.selection(), selected)
        click(rows[3], shift=True)
        self.assertEqual(checked(), [])
        self.assertEqual(tree.heading('check', 'text'), '☐ 全选')
        click(rows[4])
        click(rows[0], shift=True)
        self.assertEqual(checked(), [rows[0], rows[1], rows[3], rows[4]])
        self.assertEqual(tree.heading('check', 'text'), '☑ 全选')
        click(rows[1])
        self.assertEqual(checked(), [rows[0], rows[3], rows[4]])
        self.app.load_checkout_data()
        rows = tree.get_children()
        click(rows[3], shift=True)
        self.assertEqual(checked(), [rows[3]])

    def test_start_and_close_use_explicit_sync_gate(self):
        self.app.local_demo = False
        with patch.object(self.app.sync_ui, 'start') as start:
            self.app.startup_gate()
            start.assert_called_once_with('启动')
        with patch.object(self.app.sync_ui, 'start') as start:
            self.app.request_close()
            start.assert_called_once_with('退出')
        self.app.sync_ui.failure('启动', '断网')
        self.assertEqual(str(self.app.scan_entry.cget('state')), 'disabled')
        alerts = [w for w in self.app.winfo_children() if w.winfo_class() == 'Toplevel']
        self.assertTrue(alerts)
        self.assertIsNotNone(self.app.grab_current())
        self.assertIsNone(self.app.db.sync_status()['last_upload'])

    def test_failed_exit_requires_explicit_confirmation(self):
        self.app.sync_ui.failure('退出', '上传超时')
        def widgets(parent):
            for item in parent.winfo_children():
                yield item
                yield from widgets(item)
        button = next(w for w in widgets(self.app) if w.winfo_class() == 'TButton' and w.cget('text') == '保留未同步数据后退出')
        with patch.object(self.app, 'destroy') as destroy:
            self.alerts.askyesno.return_value = False
            button.invoke()
            destroy.assert_not_called()
            self.alerts.askyesno.return_value = True
            button.invoke()
            destroy.assert_called_once()
        self.assertEqual(self.alerts.askyesno.call_args.kwargs['default'], 'no')

    def test_auth_dialog_has_safe_recovery_controls(self):
        from types import SimpleNamespace
        self.app.sync_ui.connection = SimpleNamespace(base='https://example.invalid', device='test-device')
        self.app.sync_ui.authorize(self.app, lambda: None)
        def texts(parent):
            for item in parent.winfo_children():
                if item.winfo_class() == 'TButton': yield item.cget('text')
                yield from texts(item)
        labels = list(texts(self.app))
        for label in ('激活设备', '重试未确认授权', '续期授权', '清除被拒绝的请求'):
            self.assertIn(label, labels)

    def test_invalid_credit_cannot_silently_become_zero(self):
        self.scan('A1'); self.scan('001')
        self.app.search_entry.set('001'); self.app.load_checkout_data()
        self.app.prepay_var.set('-25')
        self.assertIn('无效',self.app.lbl_total.cget('text'))
        with self.assertRaises(ValueError): self.app.receipt_bill()
        self.app.prepay_var.set('25')
        bill=self.app.receipt_bill()
        self.assertEqual(bill['snapshot']['starting_cents'],2500)
        self.assertEqual(bill['snapshot']['total_cents'],1235)


if __name__ == '__main__':
    unittest.main()
