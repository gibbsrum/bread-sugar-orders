"""Exercise the same authenticated two-route readiness check used during upgrades."""
import json
import secrets
import ssl
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from rebuild.lan_server import create_server
from rebuild.windows.upgrader import verify


def main(cert, key):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    token = secrets.token_hex(32)
    with TemporaryDirectory() as tmp, create_server(('127.0.0.1', 0), object(), {'test': token}, tls, object()) as server:
        config = Path(tmp) / 'client.json'
        config.write_text(json.dumps(dict(host='127.0.0.1', port=server.server_port,
                              certificate=str(cert.resolve()), device='test', token=token)))
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            for _ in range(40):
                verify(config)
        finally:
            server.shutdown()
            thread.join()
    print('PASS 80 authenticated HTTPS health responses')


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
