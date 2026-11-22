from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import url2pathname

from test_ui import UITests as UIHarness


class ReceiptTests(TestCase):
    setUp = UIHarness.setUp

    def test_legacy_html_receipt(self):
        self.app.db.save_product('A1', '商品 <完整名称>', '12.35')
        self.app.db.add_order('001', 'A1')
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
            self.assertIn('12.35', receipt)
            self.assertIn('col-qty', receipt)
            self.assertIn('应付总计', receipt)
        finally:
            path.unlink()
