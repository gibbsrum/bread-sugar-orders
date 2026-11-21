import unittest
import tempfile
import subprocess
import sys
import json
from pathlib import Path


class ReceiptTests(unittest.TestCase):
    def test_complete_names_in_one_long_image_and_no_new_fields(self):
        from rebuild.receipt_renderer import entries, settlement_text
        name='完整商品名称'*40
        bill={'state':'issued','created_at':'2026-11-20T01:00:00+08:00','snapshot':{'label':'模拟客户🙂','items':[{'product_code':'A1','product_name':name,'unit_price_cents':820,'quantity':2}], 'total_cents':1640,'starting_cents':2500}}
        text=settlement_text(bill)
        self.assertIn(name,text)
        self.assertIn('¥-8.60',text)
        self.assertLess(text.index('时间'),text.index('买家'))
        for forbidden in ('单号','场次','批次','版本','A1'):
            self.assertNotIn(forbidden,text)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)
            bill['snapshot']['items'] = [dict(bill['snapshot']['items'][0], product_code=f'A{i}') for i in range(130)]
            bill['snapshot']['total_cents'] = 1640*130
            (path/'request.json').write_text(json.dumps(bill,ensure_ascii=False),encoding='utf-8')
            subprocess.run([sys.executable,'-m','rebuild.receipt_worker','--request',str(path/'request.json'),'--out',str(path)],check=True,capture_output=True,timeout=45)
            report=json.loads((path/'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(report['pages'],1)
            self.assertGreater(report['sizes'][0][1],32767)
            self.assertFalse((path/'page-2.png').exists())
            with (path/'page-1.bmp').open('rb') as bmp:
                header = bmp.read(54)
                offset = int.from_bytes(header[10:14], 'little')
                stride = (1120 * int.from_bytes(header[28:30], 'little') + 31) // 32 * 4
                bytes_per_pixel = int.from_bytes(header[28:30], 'little') // 8
                bmp.seek(offset + stride * 120 + 70 * bytes_per_pixel)
                self.assertEqual(bmp.read(3), bytes.fromhex('dd df f6'))
            for index in range(report['pages']):
                self.assertEqual((path/f'page-{index+1}.png').read_bytes()[:8],b'\x89PNG\r\n\x1a\n')
                self.assertEqual((path/f'page-{index+1}.bmp').read_bytes()[:2],b'BM')
