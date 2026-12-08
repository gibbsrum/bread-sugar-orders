"""Authenticated HTTPS endpoint for the LAN handoff store."""
import json
import logging
import secrets
import ssl
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .lan_handoff import HandoffConflict, HandoffStore
from .snapshot import MAX_BYTES


def create_server(address, store, credentials, tls, juanjuan=None):
    """Use a distinct secret for each device and an explicitly configured TLS context."""
    if not credentials or any(len(value) < 32 for value in credentials.values()):
        raise ValueError('每台设备需要独立的高强度访问密钥')
    if len(set(credentials.values())) != len(credentials):
        raise ValueError('设备访问密钥不能重复')
    if not isinstance(tls, ssl.SSLContext):
        raise ValueError('必须配置 HTTPS')
    credentials = {device: value.encode('ascii') for device, value in credentials.items()}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            logging.getLogger(__name__).info('%s - %s', self.address_string(), format % args)

        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def do_POST(self):
            device = self.headers.get('X-Device-ID', '')
            token = credentials.get(device)
            supplied = self.headers.get('Authorization', '').encode('utf-8')
            if token is None or not secrets.compare_digest(supplied, b'Bearer ' + token):
                self.reply(401, {'error': '设备未获授权'})
                return
            target = store
            route = self.path
            if juanjuan is not None and route.startswith('/juanjuan/'):
                target = juanjuan
                route = route.removeprefix('/juanjuan')
            if route not in ('/health', '/acquire', '/finish'):
                self.reply(404, {'error': '接口不存在'})
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if route == '/health':
                    if not 0 <= size <= 1024:
                        raise ValueError('健康检查请求过大')
                    if len(self.rfile.read(size)) != size:
                        raise ValueError('健康检查请求不完整')
                    from .version import VERSION
                    self.reply(200, {'version': VERSION, 'shop': 'bread' if target is store else 'juanjuan'})
                    return
                if not 0 < size <= MAX_BYTES + 8192:
                    raise ValueError('请求大小无效')
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict) or not isinstance(payload.get('ticket'), str):
                    raise ValueError('请求格式无效')
                ticket = payload['ticket']
                if route == '/acquire':
                    response = target.acquire(device, ticket)
                else:
                    base = payload['base_revision']
                    if type(base) is not int or base < 0:
                        raise ValueError('基础版本无效')
                    response = {'revision': target.finish(device, ticket, base, payload.get('snapshot'))}
            except HandoffConflict as exc:
                self.reply(409, {'error': str(exc)})
            except (ValueError, KeyError, TypeError, TimeoutError):
                self.reply(400, {'error': '请求格式或快照无效'})
            else:
                self.reply(200, response)

        def reply(self, status, response):
            body = json.dumps(response, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

    class Server(ThreadingHTTPServer):
        def finish_request(self, request, client_address):
            request.settimeout(10)
            with tls.wrap_socket(request, server_side=True) as secured:
                super().finish_request(secured, client_address)

    return Server(address, Handler)


def main():
    parser = argparse.ArgumentParser(description='局域网订单接力测试服务')
    parser.add_argument('config', type=Path)
    args = parser.parse_args()
    config_path = args.config.resolve()
    config = json.loads(config_path.read_text(encoding='utf-8-sig'))
    root = config_path.parent
    logging.basicConfig(filename=root / 'server.log', encoding='utf-8',
                        level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    seed = json.loads((root / config['seed']).read_text(encoding='utf-8-sig'))
    store = HandoffStore(root / config['database'], seed)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(root / config['certificate'], root / config['private_key'])
    address = ('0.0.0.0', config['port'])
    from .snapshot import TABLES
    new_path = root / 'juanjuan' / 'handoff.sqlite3'
    if new_path.resolve() == (root / config['database']).resolve():
        raise ValueError('两家店的主机数据库路径重复')
    new_path.parent.mkdir(exist_ok=True)
    juanjuan = HandoffStore(new_path, {'format': 2, 'tables': {name: [] for name in TABLES}})
    with create_server(address, store, config['devices'], tls, juanjuan) as server:
        logging.getLogger(__name__).info('LAN handoff listening on %s:%s', address[0], server.server_port)
        from .discovery import announce
        announce(server.server_port)
        server.serve_forever()


if __name__ == '__main__':
    main()
