"""Desktop-side durable checkout and handoff over authenticated HTTPS."""
import http.client
import json
import secrets
import ssl
from pathlib import Path

from .snapshot import MAX_BYTES, encode, export, replace, validate


class LanConnection:
    def __init__(self, path, shop="bread"):
        from .shops import ROUTES
        self.prefix = ROUTES[shop]
        path = Path(path).resolve()
        config = json.loads(path.read_text(encoding='utf-8'))
        self.host, self.port = config['host'], config['port']
        self.device, self.token = config['device'], config['token']
        self.tls = ssl.create_default_context(cafile=str(path.parent / config['certificate']))

    def call(self, route, payload):
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=10, context=self.tls)
        try:
            conn.request('POST', self.prefix + route, encode(payload), {
                'Authorization': 'Bearer ' + self.token, 'X-Device-ID': self.device,
                'Content-Type': 'application/json',
            })
            response = conn.getresponse()
            data = response.read(MAX_BYTES + 8193)
            if len(data) > MAX_BYTES + 8192:
                raise RuntimeError('局域网响应超过大小限制')
            result = json.loads(data)
            if response.status != 200:
                raise RuntimeError(result.get('error', f'局域网请求失败：HTTP {response.status}'))
            return result
        finally:
            conn.close()

    def run(self, db, context):
        scope = json.dumps([self.host, self.port, self.device])
        with db.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute("""CREATE TABLE IF NOT EXISTS lan_session (
                id INTEGER PRIMARY KEY CHECK(id=1), scope TEXT NOT NULL, ticket TEXT,
                base INTEGER, baseline BLOB, pending BLOB
            )""")
            row = conn.execute('SELECT scope,ticket,base,baseline,pending FROM lan_session').fetchone()
            if row is None:
                if any(export(conn)['tables'].values()):
                    raise RuntimeError('首次局域网测试必须使用空的独立数据库')
                conn.execute('INSERT INTO lan_session (id,scope) VALUES(1,?)', (scope,))
                ticket = base = baseline = pending = None
            else:
                configured, ticket, base, baseline, pending = row
                if configured != scope:
                    raise RuntimeError('此数据库已经绑定到另一台局域网设备或服务器')
            if context != '退出' and ticket is None:
                ticket = secrets.token_hex(32)
                conn.execute('UPDATE lan_session SET ticket=? WHERE id=1', (ticket,))
            if base is not None and pending is None and context == '退出':
                pending = encode(validate(export(conn, include_product_history=True)))
                conn.execute('UPDATE lan_session SET pending=? WHERE id=1', (pending,))

        if pending is not None:
            snapshot = None if pending == baseline else json.loads(pending)
            ack = self.call('/finish', {'ticket': ticket, 'base_revision': base, 'snapshot': snapshot})
            if ack.get('revision') != base + (snapshot is not None):
                raise RuntimeError('未能确认局域网提交')
            with db.get_conn() as conn:
                conn.execute('UPDATE lan_session SET ticket=NULL,base=NULL,baseline=NULL,pending=NULL WHERE id=1')
            if context != '退出':
                return self.run(db, context)
        if context == '退出':
            return False

        result = self.call('/acquire', {'ticket': ticket})
        revision, writable = result['revision'], result['writable']
        if type(revision) is not int or revision < 0 or type(writable) is not bool:
            raise RuntimeError('录单权响应无效')
        if base is not None:
            if not writable or revision != base:
                raise RuntimeError('原录单权或版本已变化，本地修改已保留')
            return True
        snapshot = validate(result['snapshot'])
        with db.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            replace(conn, snapshot, merge_product_history=True)
            if writable:
                conn.execute('UPDATE lan_session SET base=?,baseline=? WHERE id=1', (revision, encode(snapshot)))
        return writable
