"""Exercise discovery and resume an old-format checkout after an address change."""
import json
import secrets
import ssl
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from rebuild.core import DatabaseManager
from rebuild.discovery import announce
from rebuild.lan_client import LanConnection
from rebuild.lan_handoff import HandoffStore
from rebuild.lan_server import create_server
from rebuild.snapshot import TABLES


def exercise(cert, key):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    with TemporaryDirectory() as temp:
        root = Path(temp)
        store = HandoffStore(root/'host.db', {'format':2,'tables':{k:[] for k in TABLES}})
        token = secrets.token_hex(32)
        with create_server(('',0), store, {'test':token}, tls) as server:
            port = server.server_port
            announce(port)
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                cfg = root/'secondary.json'
                cfg.write_text(json.dumps(dict(host='127.0.0.2', port=port, certificate=str(cert.resolve()), device='test', token=token)))
                client = LanConnection(cfg)
                client.host = '192.0.2.1'
                db = DatabaseManager(root/'client.db')
                assert client.run(db,'启动')
                assert client.cache.is_file()
                db.save_product('TEST01','测试商品','1')
                with db.get_conn() as conn:
                    conn.execute('UPDATE lan_session SET scope=?',(json.dumps(['127.0.0.2',port,'test']),))
                restarted = LanConnection(cfg)
                assert restarted.run(db,'启动')
                restarted.run(db,'退出')
                assert restarted.run(db,'启动')
                assert db.get_product('TEST01')[1]=='测试商品'
                print('PASS UDP discovery, certificate pin, cache, legacy checkout and handoff')
            finally:
                server.shutdown()
                worker.join()


if __name__=='__main__':
    exercise(*map(Path,sys.argv[1:]))
