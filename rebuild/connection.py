"""连接设置只保存API及设备编号；凭据、未确认的授权请求保存在系统钥匙串。"""
import json
import uuid
from pathlib import Path
from .credentials import CredentialVault, DeviceSession
from .transport import Transport
from .sync import SnapshotSync

DEFAULT_API = 'https://orders-test.invalid'


class Connection:
    def __init__(self, path, api=None, device=None):
        self.path = Path(path)
        config = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}
        self.base = (api or config.get('api') or DEFAULT_API).rstrip('/')
        self.device = device or config.get('device') or 'rebuild-'+uuid.uuid4().hex
        # Validate address before persisting it.
        Transport(self.base, self.device, lambda: '')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({'api': self.base, 'device': self.device}), encoding='utf-8')

    def vault(self):
        return CredentialVault(self.base, self.device)

    def token(self):
        state = self.vault().read()
        if state.get('pending'):
            raise RuntimeError('设备授权请求尚未确认，请在连接设置中重试原请求')
        return state.get('current', {}).get('token', '')

    def synchronizer(self, db):
        return SnapshotSync(db, Transport(self.base, self.device, self.token), self.base+'/rebuild-v1')

    def session(self):
        connection = self
        class Adapter:
            token = ''
            def call(self, path, callback, method='GET', payload=None, request_id=None):
                from .transport import SyncError
                transport = Transport(connection.base, connection.device, lambda: self.token)
                try:
                    result = transport.call(path, method, payload, request_id)
                except SyncError as exc:
                    callback(exc.status, {'error': {'message': str(exc)}})
                    return
                callback(200, {'data': result})
        return DeviceSession(self.vault(), Adapter())
