"""确定格式的业务快照；不包含本机凭据或同步状态。"""
import hashlib
import json
from collections import Counter
from datetime import datetime
from .core import classify, cents

TABLES = {
    'products': ('prod_id', 'prod_name', 'price', 'create_time'),
    'buyers': ('buyer_id', 'buyer_name', 'master_id', 'is_manual'),
    'orders': ('order_id', 'buyer_id', 'prod_id', 'create_time', 'batch_num', 'prod_name', 'price_cents', 'original_price_cents', 'discount_reason'),
    'entry_audit': ('id', 'action', 'order_id', 'payload', 'recorded_at'),
    'buyer_history_log': ('log_id', 'buyer_id', 'old_name', 'new_name', 'modify_time'),
}
MAX_BYTES = 128 * 131072
PRODUCT_HISTORY = ('id', 'prod_id', 'recorded_at', 'old_name', 'new_name',
                   'old_price_cents', 'new_price_cents', 'updated_orders')


def encode(doc):
    return json.dumps(doc, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def validate(doc):
    if isinstance(doc, dict) and doc.get('format') == 1 and isinstance(doc.get('tables'), dict):
        import copy
        doc = copy.deepcopy(doc)
        old_orders = doc['tables'].get('orders')
        if not isinstance(old_orders, list) or any(not isinstance(row, list) or len(row) != 7 for row in old_orders):
            raise ValueError('旧版订单快照结构错误')
        doc['tables']['orders'] = [list(row) + [row[6], ''] for row in old_orders]
        doc['tables']['entry_audit'] = []
        doc['format'] = 2
    if not isinstance(doc, dict) or doc.get('format') != 2 or not isinstance(doc.get('tables'), dict) or set(doc['tables']) - {'product_import_history'} != set(TABLES):
        raise ValueError('云端快照格式不兼容')
    tables = doc['tables']
    for name, columns in (TABLES | {'product_import_history': PRODUCT_HISTORY}).items():
        if name not in tables:
            continue
        rows = tables[name]
        if not isinstance(rows, list) or len(rows) > 100000 or any(not isinstance(r, (list, tuple)) or len(r) != len(columns) for r in rows):
            raise ValueError('云端快照表结构错误')
    def string(value):
        if not isinstance(value, str) or not value or len(value) > 1000:
            raise ValueError('快照含无效文字')
    def integer(value, minimum=0):
        if type(value) is not int or not minimum <= value <= 2**53-1:
            raise ValueError('快照含无效整数')
    def timestamp(value):
        string(value)
        datetime.fromisoformat(value.replace('Z', '+00:00'))
    def unique(rows):
        ids = [r[0] for r in rows]
        if len(set(ids)) != len(ids):
            raise ValueError('快照含重复编号')
        return set(ids)
    ps, bs = unique(tables['products']), unique(tables['buyers'])
    if len({code.upper() for code in ps}) != len(ps):
        raise ValueError('商品编号忽略大小写后重复')
    unique(tables['orders']); unique(tables['buyer_history_log'])
    for code, name, price, stamp in tables['products']:
        if classify(code)[0] != 'product':
            raise ValueError('商品码错误')
        string(name); cents(price); timestamp(stamp)
    for code, name, master, locked in tables['buyers']:
        if classify(code)[0] != 'buyer' or master not in bs or type(locked) is not int or locked not in (0, 1):
            raise ValueError('客户资料错误')
        string(name)
    roots={r[0]:r[2] for r in tables['buyers']}
    if any(roots.get(master)!=master for master in roots.values()):
        raise ValueError('账号关联必须指向独立主编号，不能循环或形成多层关联')
    for id_, buyer, product, stamp, batch, name, price, original, reason in tables['orders']:
        integer(id_, 1); timestamp(stamp); integer(batch); string(name); integer(price); integer(original)
        if not isinstance(reason, str) or len(reason) > 300 or original > 100000000 or price > original or (price != original and not reason):
            raise ValueError('折扣信息不完整')
        if buyer not in bs or product not in ps or price > 100000000:
            raise ValueError('订单关联或成交价错误')
    for id_, buyer, old, new, stamp in tables['buyer_history_log']:
        integer(id_, 1); string(old); string(new); timestamp(stamp)
        if buyer not in bs:
            raise ValueError('客户历史关联错误')
    history = tables.get('product_import_history', [])
    unique(history)
    for id_, code, stamp, old, new, old_price, new_price, updated in history:
        integer(id_, 1); string(code); timestamp(stamp); string(old); string(new)
        integer(old_price); integer(new_price); integer(updated)
        if classify(code)[0] != 'product' or max(old_price, new_price) > 100000000:
            raise ValueError('商品导入历史有无效编号或价格')
    unique(tables['entry_audit'])
    for id_, action, order, payload, stamp in tables['entry_audit']:
        integer(id_, 1); integer(order, 1); timestamp(stamp)
        if action not in ('create','undo','ship','unship','move','delete','restore') or not isinstance(payload, str) or len(payload) > 10000:
            raise ValueError('录入审计记录错误')
        json.loads(payload)
    if len(encode(doc)) > MAX_BYTES:
        raise ValueError('快照超过16MB，未上传或覆盖任何数据，请先联系维护人员')
    return doc


def export(conn, *, include_product_history=False):
    tables = {name: [list(r) for r in conn.execute(f"SELECT {','.join(columns)} FROM {name} ORDER BY {columns[0]}")]
              for name, columns in TABLES.items()}
    if include_product_history:
        history = [list(row) for row in conn.execute(
            f"SELECT {','.join(PRODUCT_HISTORY)} FROM product_import_history ORDER BY id")]
        if history:
            tables['product_import_history'] = history
    return {'format': 2, 'tables': tables}


def replace(conn, doc, *, merge_product_history=False):
    doc = validate(doc)
    for name in ('entry_audit', 'orders', 'buyer_history_log', 'buyers', 'products'):
        conn.execute(f'DELETE FROM {name}')
    for name, columns in TABLES.items():
        conn.executemany(f"INSERT INTO {name}({','.join(columns)}) VALUES({','.join('?' for _ in columns)})", doc['tables'][name])
    if merge_product_history and 'product_import_history' in doc['tables']:
        remote = doc['tables']['product_import_history']
        local = list(conn.execute(
            f"SELECT {','.join(PRODUCT_HISTORY[1:])} FROM product_import_history ORDER BY id"))
        known = Counter(tuple(row[1:]) for row in remote)
        conn.execute('DELETE FROM product_import_history')
        conn.executemany('INSERT INTO product_import_history VALUES(?,?,?,?,?,?,?,?)', remote)
        for row in local:
            if known[tuple(row)]:
                known[tuple(row)] -= 1
            else:
                conn.execute(
                    f"INSERT INTO product_import_history({','.join(PRODUCT_HISTORY[1:])}) VALUES(?,?,?,?,?,?,?)", row)
    if conn.execute('PRAGMA foreign_key_check').fetchall():
        raise ValueError('下载数据外键校验失败，已取消替换')
