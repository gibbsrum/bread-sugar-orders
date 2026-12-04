"""本地事务核心；不依赖网络，不读取旧系统数据库。"""
import datetime
import re
import sqlite3
from decimal import Decimal, InvalidOperation
from pathlib import Path
from contextlib import nullcontext
from .business import BusinessRules
from .text_fields import single_line


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def classify(code):
    code = str(code).strip()
    if re.fullmatch(r"[0-9]+", code) and any(c != "0" for c in code):
        return "buyer", code
    if re.fullmatch(r"[A-Za-z0-9]+", code) and re.search(r"[A-Za-z]", code):
        return "product", code.upper()
    raise ValueError("无效条码：客户编号须为正整数；商品编号须为英文字母和数字，且包含字母。")


def cents(value):
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("价格必须是有效数字") from None
    if not amount.is_finite() or amount < 0 or amount > 1_000_000 or amount * 100 != (amount * 100).to_integral_value():
        raise ValueError("价格须在0至100万元之间，最多两位小数")
    return int(amount * 100)


class TransactionConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc, traceback):
        try:
            return super().__exit__(exc_type, exc, traceback)
        finally:
            self.close()


class DatabaseManager(BusinessRules):
    def __init__(self, db_name, shop="bread"):
        from .shops import NAMES
        self.shop = shop
        self.shop_name = NAMES[shop]
        self.db_name = str(Path(db_name).resolve())
        Path(self.db_name).parent.mkdir(parents=True, exist_ok=True)
        with self.get_conn() as conn:
            identity = conn.execute('PRAGMA application_id').fetchone()[0]
            expected = 1247104586 if shop == 'juanjuan' else 0
            if identity != expected:
                empty = not conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
                if identity or not empty:
                    raise ValueError('数据库所属店铺与启动入口不一致')
                conn.execute('PRAGMA application_id=1247104586')
        self.init_db()

    def get_conn(self):
        conn = sqlite3.connect(self.db_name, timeout=15, factory=TransactionConnection)
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def init_db(self):
        with self.get_conn() as conn:
            conn.executescript('''
            CREATE TABLE IF NOT EXISTS products (
                prod_id TEXT PRIMARY KEY, prod_name TEXT NOT NULL, price REAL NOT NULL CHECK(price>=0), create_time TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS buyers (
                buyer_id TEXT PRIMARY KEY, buyer_name TEXT NOT NULL, master_id TEXT NOT NULL, is_manual INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS orders (
                order_id INTEGER PRIMARY KEY AUTOINCREMENT,
                buyer_id TEXT NOT NULL REFERENCES buyers(buyer_id),
                prod_id TEXT NOT NULL REFERENCES products(prod_id),
                create_time TEXT NOT NULL, batch_num INTEGER NOT NULL DEFAULT 0 CHECK(batch_num>=0),
                prod_name TEXT NOT NULL, price_cents INTEGER NOT NULL CHECK(price_cents>=0));
            CREATE TABLE IF NOT EXISTS buyer_history_log (
                log_id INTEGER PRIMARY KEY AUTOINCREMENT, buyer_id TEXT NOT NULL,
                old_name TEXT NOT NULL, new_name TEXT NOT NULL, modify_time TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sync_state (
                id INTEGER PRIMARY KEY CHECK(id=1), local_revision INTEGER NOT NULL DEFAULT 0,
                uploaded_revision INTEGER NOT NULL DEFAULT 0, cloud_revision INTEGER NOT NULL DEFAULT 0,
                last_download TEXT, last_upload TEXT);
            INSERT OR IGNORE INTO sync_state(id) VALUES(1);
            ''')
            conn.executescript('''
            CREATE TABLE IF NOT EXISTS sync_binding (id INTEGER PRIMARY KEY CHECK(id=1), scope TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sync_pending (id TEXT PRIMARY KEY, content TEXT NOT NULL,
                sha256 TEXT NOT NULL, base_revision INTEGER NOT NULL, local_revision INTEGER NOT NULL);
            ''')
            conn.execute('BEGIN IMMEDIATE')
            sync_columns = {row[1] for row in conn.execute('PRAGMA table_info(sync_state)')}
            add_version_time = 'data_version_time' not in sync_columns
            if add_version_time:
                conn.execute('ALTER TABLE sync_state ADD COLUMN data_version_time TEXT')
            if 'cloud_version_time' not in sync_columns:
                conn.execute('ALTER TABLE sync_state ADD COLUMN cloud_version_time TEXT')
            columns = {row[1] for row in conn.execute('PRAGMA table_info(orders)')}
            if 'original_price_cents' not in columns:
                revision_before = conn.execute('SELECT local_revision FROM sync_state WHERE id=1').fetchone()[0]
                conn.execute('ALTER TABLE orders ADD COLUMN original_price_cents INTEGER NOT NULL DEFAULT 0')
                conn.execute('ALTER TABLE orders ADD COLUMN discount_reason TEXT NOT NULL DEFAULT ""')
                conn.execute('UPDATE orders SET original_price_cents=price_cents')
                conn.execute('UPDATE sync_state SET local_revision=? WHERE id=1', (revision_before,))
            conn.execute('''CREATE TABLE IF NOT EXISTS entry_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, order_id INTEGER NOT NULL,
                payload TEXT NOT NULL, recorded_at TEXT NOT NULL)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS product_import_history (
                id INTEGER PRIMARY KEY, prod_id TEXT NOT NULL, recorded_at TEXT NOT NULL,
                old_name TEXT NOT NULL, new_name TEXT NOT NULL,
                old_price_cents INTEGER NOT NULL, new_price_cents INTEGER NOT NULL,
                updated_orders INTEGER NOT NULL)''')
            if add_version_time:
                conn.execute('''UPDATE sync_state SET data_version_time=(
                    SELECT stamp FROM (
                        SELECT create_time AS stamp FROM products
                        UNION ALL SELECT create_time FROM orders
                        UNION ALL SELECT modify_time FROM buyer_history_log
                        UNION ALL SELECT recorded_at FROM entry_audit
                    ) WHERE julianday(stamp) IS NOT NULL
                    ORDER BY julianday(stamp) DESC LIMIT 1
                ) WHERE id=1''')
            for name, columns in (
                ('buyers_by_master', 'buyers(master_id)'),
                ('orders_by_buyer_batch', 'orders(buyer_id, batch_num)'),
                ('orders_by_product', 'orders(prod_id)'),
                ('products_by_code_nocase', 'products(prod_id COLLATE NOCASE)'),
                ('buyer_history_by_buyer', 'buyer_history_log(buyer_id)'),
            ):
                conn.execute(f'CREATE INDEX IF NOT EXISTS {name} ON {columns}')
            for table in ("products", "buyers", "orders", "buyer_history_log", "entry_audit"):
                for action in ("INSERT", "UPDATE", "DELETE"):
                    if add_version_time:
                        conn.execute(f'DROP TRIGGER IF EXISTS dirty_{table}_{action}')
                    conn.execute(f'''CREATE TRIGGER IF NOT EXISTS dirty_{table}_{action}
                        AFTER {action} ON {table} BEGIN
                        UPDATE sync_state SET local_revision=local_revision+1,
                            data_version_time=strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
                        WHERE id=1; END''')

    def get_product(self, code):
        with self.get_conn() as conn:
            return conn.execute("SELECT prod_id,prod_name,price,create_time FROM products WHERE prod_id=? COLLATE NOCASE", (str(code).strip(),)).fetchone()

    def search_products(self, term, *, numeric_sort=True):
        term = term.strip()
        if not term:
            return []
        order = ', CAST(prod_id AS INTEGER), prod_id' if numeric_sort else ''
        with self.get_conn() as conn:
            return conn.execute(
                f"""SELECT prod_id, prod_name FROM products
                    WHERE prod_id LIKE ? COLLATE NOCASE OR prod_name LIKE ? COLLATE NOCASE
                    ORDER BY (prod_id = ? COLLATE NOCASE) DESC,
                             (prod_id LIKE ? COLLATE NOCASE) DESC{order}
                    LIMIT 15""",
                (f'%{term}%', f'%{term}%', term, f'{term}%'),
            ).fetchall()

    def get_buyer(self, code):
        with self.get_conn() as conn:
            return conn.execute("SELECT buyer_id,buyer_name,master_id,is_manual FROM buyers WHERE buyer_id=?", (code,)).fetchone()

    def save_product(self, code, name, price, _conn=None):
        name = single_line(name)
        kind, code = classify(code)
        if kind != "product" or not name.strip() or len(name.strip())>200 or len(code.strip())>64:
            raise ValueError("请填写合法商品编号与名称")
        amount = cents(price)
        with (self.get_conn() if _conn is None else nullcontext(_conn)) as conn:
            if _conn is None:
                conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute('SELECT prod_id FROM products WHERE prod_id=? COLLATE NOCASE', (code,)).fetchone()
            code = existing[0] if existing else code
            conn.execute('''INSERT INTO products VALUES(?,?,?,?) ON CONFLICT(prod_id)
                DO UPDATE SET prod_name=excluded.prod_name,price=excluded.price
                WHERE products.prod_name<>excluded.prod_name OR products.price<>excluded.price''', (code.strip(), name.strip(), amount / 100, now()))

    def save_buyer(self, code, name, _conn=None):
        name = single_line(name)
        if classify(code)[0] != "buyer" or not name.strip() or len(name.strip())>200 or len(code.strip())>64:
            raise ValueError("请填写合法客户编号与名称")
        code, name = code.strip(), name.strip()
        with (self.get_conn() if _conn is None else nullcontext(_conn)) as conn:
            old = conn.execute("SELECT buyer_name,is_manual FROM buyers WHERE buyer_id=?", (code,)).fetchone()
            if old and old[0] != name:
                if old[1]:
                    raise ValueError(f"客户 {code} 名称已人工锁定，请先解除锁定后更新")
                conn.execute("INSERT INTO buyer_history_log(buyer_id,old_name,new_name,modify_time) VALUES(?,?,?,?)", (code, old[0], name, now()))
            conn.execute('''INSERT INTO buyers VALUES(?,?,?,0) ON CONFLICT(buyer_id)
                DO UPDATE SET buyer_name=excluded.buyer_name WHERE buyers.buyer_name<>excluded.buyer_name''', (code, name, code))

    def add_order(self, buyer_id, prod_id, deal_cents=None, reason=""):
        with self.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM buyers WHERE buyer_id=?", (buyer_id,)).fetchone():
                raise ValueError("客户未建档，请先录入客户编号和名称")
            product = conn.execute("SELECT prod_name,price,prod_id FROM products WHERE prod_id=? COLLATE NOCASE", (str(prod_id).strip(),)).fetchone()
            if not product:
                raise ValueError("商品未建档")
            prod_id = product[2]
            original = cents(product[1])
            price = original if deal_cents is None else deal_cents
            if type(price) is not int or not 0 <= price <= original:
                raise ValueError('折扣价必须是非负整数分，且不能高于原价')
            if price != original and not reason.strip():
                raise ValueError('请填写折扣原因')
            reason = reason.strip() if price != original else ''
            if len(reason) > 300:
                raise ValueError('折扣原因不能超过300字')
            result = conn.execute('''INSERT INTO orders(buyer_id,prod_id,create_time,prod_name,price_cents,original_price_cents,discount_reason)
                VALUES(?,?,?,?,?,?,?)''', (buyer_id, prod_id, now(), single_line(product[0]), price, original, reason))
            order_id = result.lastrowid
            import json
            payload = json.dumps({'buyer_id': buyer_id, 'prod_id': prod_id, 'price_cents': price,
                                  'original_price_cents': original, 'discount_reason': reason}, ensure_ascii=False)
            conn.execute('INSERT INTO entry_audit(action,order_id,payload,recorded_at) VALUES(?,?,?,?)', ('create', order_id, payload, now()))
            return order_id

    def undo_entry(self, order_id):
        import json
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            cursor = conn.execute('SELECT * FROM orders WHERE order_id=?', (order_id,))
            row = cursor.fetchone()
            if not row:
                raise ValueError('这条录入已不存在')
            values = dict(zip([c[0] for c in cursor.description], row))
            if values['batch_num'] != 0:
                raise ValueError('这条录入已经发货，不能直接撤销')
            conn.execute('INSERT INTO entry_audit(action,order_id,payload,recorded_at) VALUES(?,?,?,?)',
                         ('undo', order_id, json.dumps(values, ensure_ascii=False), now()))
            buyer_id = values['buyer_id']
            buyer_name = conn.execute('SELECT buyer_name FROM buyers WHERE buyer_id=?', (buyer_id,)).fetchone()[0]
            conn.execute('DELETE FROM orders WHERE order_id=?', (order_id,))
            return buyer_id, buyer_name, values['prod_name']

    def delete_order(self, order_id):
        return self.remove_orders([order_id])

    def import_records(self, records, kind):
        if kind not in ('products','customers') or not records:
            raise ValueError('请选择正确导入类型并提供数据')
        seen=set()
        for index, row in enumerate(records,1):
            raw = row.get('code') if isinstance(row, dict) else None
            code = raw.strip() if isinstance(raw, str) else ''
            key = code.upper() if kind == 'products' else code
            if not key or key in seen:
                raise ValueError(f'第{index}行编号缺失或重复，未导入任何数据')
            seen.add(key)
        changed=0
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            for index,row in enumerate(records,1):
                before=conn.total_changes
                try:
                    if kind=='products':
                        amount=row.get('price_cents')
                        if type(amount) is not int or not 0<=amount<=100000000:raise ValueError('价格分格式错误')
                        self.update_imported_product(conn, row['code'], row['name'], amount)
                    else:self.save_buyer(row['code'],row['name'],_conn=conn)
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    raise ValueError(f'第{index}行：{exc}；整批未导入') from None
                changed+=conn.total_changes>before
        return changed,len(records)-changed

    def update_imported_product(self, conn, code, name, amount):
        previous = conn.execute('SELECT prod_id,prod_name,price FROM products WHERE prod_id=? COLLATE NOCASE',
                                (code.strip(),)).fetchone()
        name = single_line(name)
        self.save_product(code, name, Decimal(amount)/100, _conn=conn)
        if previous is None:
            return
        actual_code, old_name, old_price = previous
        old_cents = cents(old_price)
        if (old_name, old_cents) == (name, amount):
            return
        if old_cents != amount:
            result = conn.execute('''UPDATE orders SET prod_name=?, price_cents=?, original_price_cents=?,
                discount_reason='' WHERE prod_id=? AND batch_num=0
                AND (prod_name<>? OR price_cents<>? OR original_price_cents<>? OR discount_reason<>'')''',
                (name, amount, amount, actual_code, name, amount, amount))
        else:
            result = conn.execute('UPDATE orders SET prod_name=? WHERE prod_id=? AND batch_num=0 AND prod_name<>?',
                                  (name, actual_code, name))
        conn.execute('''INSERT INTO product_import_history
            (prod_id,recorded_at,old_name,new_name,old_price_cents,new_price_cents,updated_orders)
            VALUES (?,?,?,?,?,?,?)''', (actual_code, now(), old_name, name, old_cents, amount, result.rowcount))

    def product_import_history(self):
        with self.get_conn() as conn:
            return conn.execute('''SELECT prod_id,recorded_at,old_name,new_name,old_price_cents,new_price_cents,updated_orders
                FROM product_import_history ORDER BY recorded_at DESC, id DESC''').fetchall()

    def sync_status(self):
        with self.get_conn() as conn:
            conn.row_factory = sqlite3.Row
            return dict(conn.execute("SELECT * FROM sync_state WHERE id=1").fetchone())

    def backup(self, destination):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self.get_conn() as source, sqlite3.connect(destination, factory=TransactionConnection) as target:
            source.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("备份完整性验证失败")
        return destination
