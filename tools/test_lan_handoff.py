"""Exercise both desktop clients against the HTTPS host using disposable databases."""
import argparse
import json
import secrets
import ssl
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rebuild.core import DatabaseManager
from rebuild.lan_client import LanConnection
from rebuild.lan_handoff import HandoffStore
from rebuild.lan_server import create_server
from rebuild.snapshot import export


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('certificate', type=Path)
    parser.add_argument('key', type=Path)
    args = parser.parse_args()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(args.certificate, args.key)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        primary, secondary = [DatabaseManager(root / f'{name}.db') for name in ('primary', 'secondary')]
        with primary.get_conn() as conn:
            store = HandoffStore(root / 'host.db', export(conn))
        tokens = {name: secrets.token_hex(32) for name in ('primary', 'secondary')}
        with create_server(('127.0.0.1', 0), store, tokens, tls) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                configs = {}
                for device, token in tokens.items():
                    configs[device] = root / f'{device}.json'
                    configs[device].write_text(json.dumps({
                        'host': '127.0.0.1', 'port': server.server_port, 'device': device,
                        'token': token, 'certificate': str(args.certificate.resolve()),
                    }), encoding='utf-8')
                exercise(primary, secondary, configs)
            finally:
                server.shutdown()
                thread.join()


def exercise(primary, secondary, configs):
    main = LanConnection(configs['primary'])
    other = LanConnection(configs['secondary'])
    assert main.run(primary, '启动')
    assert not other.run(secondary, '启动')
    # A pre-upgrade local history row may reuse an ID already used by the host.
    with secondary.get_conn() as conn:
        conn.execute('INSERT INTO product_import_history VALUES(?,?,?,?,?,?,?,?)',
                     (1, 'OLD01', '2026-11-20T12:00:00', 'Old name', 'New name', 500, 600, 0))
    primary.save_product('TEST01', 'LAN test', '12.35')
    primary.save_buyer('990001', 'Test buyer')
    primary.import_records([{'code':'TEST01','name':'Updated product','price_cents':1235}], 'products')
    primary.import_records([{'code':'990001','name':'Updated buyer'}], 'customers')
    primary.add_order('990001', 'TEST01', 820, 'LAN test')
    with patch.object(main, 'call', side_effect=TimeoutError('LAN disconnected')):
        assert_timeout(main, primary)
    assert not other.run(secondary, '启动')
    send = main.call

    def lose_reply(route, payload):
        send(route, payload)
        raise TimeoutError('commit response lost')

    with patch.object(main, 'call', side_effect=lose_reply):
        assert_timeout(main, primary)
    assert other.run(secondary, '启动')
    with secondary.get_conn() as conn:
        assert conn.execute('SELECT price_cents FROM orders').fetchall() == [(820,)]
        assert conn.execute('SELECT old_name,new_name FROM buyer_history_log').fetchall() == [('Test buyer','Updated buyer')]
        assert conn.execute('SELECT old_name,new_name FROM product_import_history ORDER BY id').fetchall() == [
            ('LAN test','Updated product'), ('Old name','New name')]
    other.run(secondary, '退出')
    restarted = LanConnection(configs['primary'])
    assert restarted.run(primary, '启动')
    assert len(primary.product_import_history()) == 2
    restarted.run(primary, '退出')
    print('PASS: HTTPS, exclusivity, offline exit, lost reply, restart and order recovery')


def assert_timeout(client, database):
    try:
        client.run(database, '退出')
    except TimeoutError:
        return
    raise AssertionError('expected simulated timeout')


if __name__ == '__main__':
    main()
