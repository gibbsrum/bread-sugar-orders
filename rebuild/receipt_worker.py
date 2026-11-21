"""独立Qt绘图进程，主界面继续使用Tk，不启动第二套事件循环。"""
import argparse
import json
import sys
from pathlib import Path
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication
from .receipt_renderer import FONT, render_image


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    # Qt's offscreen plugin on Windows can render every character as a missing-glyph box.
    platform = 'windows' if sys.platform == 'win32' else 'offscreen'
    app = QGuiApplication(['receipt', '-platform', platform])
    if sys.platform == 'win32':
        for weight in (QFont.Weight.Normal, QFont.Weight.Bold):
            metrics = QFontMetrics(QFont(FONT, 17, weight))
            if not all(metrics.inFontUcs4(ord(char)) for char in '店铺一购物对账单0123456789¥'):
                raise RuntimeError('图片字体缺少中文或金额字符，请检查 Windows 中文字体')
    bill = json.loads(args.request.read_text(encoding='utf-8'))
    args.out.mkdir(parents=True, exist_ok=True)
    image = render_image(bill)
    if not image.save(str(args.out/'page-1.png')):
        raise RuntimeError('保存长图失败')
    if not image.save(str(args.out/'page-1.bmp')):
        raise RuntimeError('准备剪贴板图片失败')
    (args.out/'manifest.json').write_text(json.dumps({'pages': 1, 'sizes': [[image.width(), image.height()]]}), encoding='utf-8')


if __name__ == '__main__': main()
