from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import url2pathname

from test_ui import UITests as UIHarness


class ReceiptTests(TestCase):
    setUp = UIHarness.setUp

    def test_receipt_rejects_rows_from_previous_customer_filter(self):
        self.app.db.add_order('001', 'A1')
        self.app.search_entry.set('001')
        self.app.load_checkout_data()
        self.app.search_entry.set('002')
        with self.assertRaisesRegex(ValueError, '重新筛选'):
            self.app.receipt_bill()

    def test_legacy_html_receipt(self):
        self.app.db.save_product('A1', '商品 <完整名称>', '12.35')
        self.app.db.add_order('001', 'A1')
        self.app.db.add_order('001', 'A1', 820, '单品优惠')
        self.app.db.save_product('B2', '另一商品', '8.25')
        self.app.set_session_discount('8')
        self.app.create_order_record(self.app.db.get_buyer('001'), self.app.db.get_product('B2'))
        self.app.search_entry.set('001')
        self.app.load_checkout_data()
        with patch('rebuild.ui.webbrowser.open', return_value=True) as browser:
            self.app.preview_receipt_html()
        url = urlsplit(browser.call_args.args[0])
        self.assertEqual(url.scheme, 'file')
        path = Path(url2pathname(url.path))
        try:
            receipt = path.read_text(encoding='utf-8')
            self.assertIn('商品 &lt;完整名称&gt;', receipt)
            self.assertIn('商品 &lt;完整名称&gt;</div>', receipt)
            self.assertIn('商品 &lt;完整名称&gt;（折）</div>', receipt)
            self.assertIn('另一商品（折）</div>', receipt)
            self.assertIn('12.35', receipt)
            self.assertIn('8.20', receipt)
            self.assertIn('6.60', receipt)
            self.assertEqual(receipt.count('（折）'), 2)
            self.assertIn('col-qty', receipt)
            self.assertIn('应付总计', receipt)
        finally:
            path.unlink()
