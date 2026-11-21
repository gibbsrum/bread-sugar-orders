"""同一服务端快照生成文字及长图；不重新查询或计算订单归属。"""
from collections import OrderedDict
import sys
from .time_display import display_time
FONT = "PingFang SC" if sys.platform == "darwin" else "Microsoft YaHei"
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QImage, QPainter, QColor, QFont, QFontMetrics, QPen, QPainterPath

STATES={'issued':'待客户核对','confirmed':'客户已确认','cancelled':'已撤销 · 请勿使用'}

def money(cents):
    return ('-' if cents<0 else '')+f'{abs(cents)//100}.{abs(cents)%100:02d}'

def entries(bill):
    """沿用旧小票字段；跨账号/场次合并，同商品不同成交价分行。"""
    s=bill['snapshot']
    result=[('title',s['label'])]
    grouped=OrderedDict()
    for item in s['items']:
        key=(item['product_code'],item['product_name'],item['unit_price_cents'])
        grouped[key]=grouped.get(key,0)+item['quantity']
    for index,((_,name,price),qty) in enumerate(grouped.items(),1):
        result.append(('item',f'{index}. {name}  ¥{money(price)} × {qty} = ¥{money(qty*price)}'))
    result.append(('body',f"商品总额：¥{money(s['total_cents'])}"))
    result.append(('body',f"预付筐底：-¥{money(s['starting_cents'])}"))
    result.append(('total',f"应付总计：¥{money(s['total_cents']-s['starting_cents'])}"))
    return result

def settlement_text(bill):
    if bill['state']=='cancelled':
        raise ValueError('已撤销的结算单不能导出。')
    content=entries(bill)
    return '\n\n'.join(['店铺一 · 购物对账单',f"时间：{display_time(bill['created_at'], minutes=True)}",f"买家：{content[0][1]}"]+[text for _,text in content[1:]])

def render_image(bill):
    if bill['state']=='cancelled':
        raise ValueError('已撤销的结算单不能导出。')
    width = 1120
    fonts={'title':QFont(FONT,26,QFont.Weight.Bold),
           'body':QFont(FONT,17),'item':QFont(FONT,18),'total':QFont(FONT,24,QFont.Weight.Bold)}
    # Font substitution on macOS and Windows is handled by Qt.
    blocks = []
    for kind,text in entries(bill):
        font=fonts[kind]
        metrics=QFontMetrics(font)
        # Split exceptionally long notes into visual lines to avoid cropping any content.
        lines=[]
        for paragraph in text.split('\n'):
            current=''
            for char in paragraph:
                if metrics.horizontalAdvance(current+char)>width-168 and current:
                    lines.append(current);current=''
                current+=char
            lines.append(current)
        max_lines=max(1,1000//metrics.lineSpacing())
        for start in range(0,len(lines),max_lines):
            block='\n'.join(lines[start:start+max_lines]);h=len(lines[start:start+max_lines])*metrics.lineSpacing()+28
            blocks.append((kind, block, h))

    height = max(700, 239 + sum(h for _, _, h in blocks) + 100)
    image = QImage(width, height, QImage.Format.Format_RGB32)
    if image.isNull():
        raise RuntimeError('内存不足，无法生成整张对账单长图')
    background = QColor('#FFF9EF')
    image.fill(background)
    p=QPainter(image);p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor('#B88962'),3));p.setBrush(QColor('#F3D6AB'))
    path=QPainterPath();path.moveTo(76,112);path.cubicTo(58,62,110,40,137,62);path.cubicTo(170,40,206,68,191,111);path.lineTo(191,150);path.quadTo(130,166,76,150);path.closeSubpath();p.drawPath(path)
    p.setPen(QPen(QColor('#AA7757'),3));p.drawLine(112,94,105,120);p.drawLine(145,91,138,119)
    p.setPen(QColor('#6B4938'));p.setFont(QFont(FONT,27,QFont.Weight.Bold));p.drawText(QRectF(225,60,800,52),Qt.AlignmentFlag.AlignLeft,'店铺一')
    p.setFont(QFont(FONT,17));p.drawText(QRectF(225,116,800,38),Qt.AlignmentFlag.AlignLeft,'购物对账单')
    p.setFont(QFont(FONT,14));p.drawText(QRectF(225,155,800,32),Qt.AlignmentFlag.AlignLeft,display_time(bill['created_at'], minutes=True))
    p.setPen(QPen(QColor('#DFCBB7'),2,Qt.PenStyle.DashLine));p.drawLine(76,211,1044,211)
    p.end()

    # Qt raster painting uses a limited coordinate range. Draw each block at
    # a local origin and copy its pixels so text past row 32767 is visible.
    pixels = image.bits()
    stride = image.bytesPerLine()
    y = 239
    for kind, text, h in blocks:
        band = QImage(width, h, QImage.Format.Format_RGB32)
        if band.isNull():
            raise RuntimeError('内存不足，无法排版对账单')
        band.fill(background)
        painter = QPainter(band)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if kind == 'total':
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#F6DFDD'))
            painter.drawRoundedRect(QRectF(64, 0, 992, h-8), 10, 10)
        painter.setPen(QColor('#6B4938'))
        painter.setFont(fonts[kind])
        painter.drawText(QRectF(84, 0, 952, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, text)
        painter.end()
        pixels[y*stride:(y+h)*stride] = band.constBits()
        y += h
    return image
