"""Exercise both shop routes with disposable credentials and databases."""
import argparse
import json
import ssl
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from rebuild.backup import create_bundle, verify_bundle
from rebuild.core import DatabaseManager
from rebuild.lan_client import LanConnection
from rebuild.lan_handoff import HandoffStore
from rebuild.lan_server import create_server
from rebuild.shops import NAMES, before_upgrade
from rebuild.snapshot import TABLES


def main(certificate, key):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certificate, key)
    with TemporaryDirectory() as temp:
        root = Path(temp)
        seed = {'format': 2, 'tables': {name: [] for name in TABLES}}
        stores = [HandoffStore(root / shop, seed) for shop in NAMES]
        tokens = {name: name * 40 for name in ('a', 'b')}
        with create_server(('127.0.0.1', 0), stores[0], tokens, tls, stores[1]) as server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                for device, token in tokens.items():
                    config = root / (device + '.json')
                    config.write_text(json.dumps(dict(host='127.0.0.1', port=server.server_port,
                        device=device, token=token, certificate=str(certificate.resolve()))))
                    clients = []
                    for shop in NAMES:
                        db = DatabaseManager(root / device / shop / 'orders.db', shop)
                        client = LanConnection(config, shop)
                        assert client.run(db, '启动')
                        if device == 'a':
                            db.save_product('TEST01', shop, '10')
                            db.save_buyer('001', shop)
                            db.add_order('001', 'TEST01')
                        assert db.get_product('TEST01')[1] == shop
                        bundle = create_bundle(db, root / 'backups')
                        verify_bundle(bundle, shop)
                        try:
                            verify_bundle(bundle, next(other for other in NAMES if other != shop))
                        except ValueError:
                            pass
                        else:
                            raise AssertionError('Accepted backup from different shop')
                        before_upgrade(Path(db.db_name), shop)
                        clients.append((client, db))
                    for client, db in clients:
                        client.run(db, '退出')
            finally:
                server.shutdown()
                worker.join()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('certificate', type=Path)
    parser.add_argument('key', type=Path)
    args = parser.parse_args()
    main(args.certificate, args.key)
    print('PASS dual-shop HTTPS handoff and backups')
