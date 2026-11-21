"""有界HTTPS传输，无自动重定向，无后台重试；凭据仅来自系统凭据库。"""
import json
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlparse


class SyncError(RuntimeError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Transport:
    def __init__(self, base, device, credential, timeout=15):
        parsed = urlparse(base)
        if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost')):
            raise ValueError('远程连接必须使用HTTPS')
        if parsed.query or parsed.fragment or parsed.username or parsed.password:
            raise ValueError('API地址格式错误')
        self.base, self.device, self.credential = base.rstrip('/'), device, credential
        self.timeout = timeout
        try:
            import certifi
            context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            context = ssl.create_default_context()
        self.opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=context), urllib.request.ProxyHandler())

    def call(self, path, method='GET', body=None, request_id=None):
        token = self.credential()
        if not token and path != '/auth/activate':
            raise SyncError('此设备尚未授权，请在连接设置中激活')
        headers = {'Authorization': 'Bearer '+token, 'X-Device-ID': self.device,
                   'X-Operator': 'rebuild', 'User-Agent': 'BreadSugarRebuild/0.2', 'Content-Type': 'application/json'}
        if request_id:
            headers['Idempotency-Key'] = request_id
        raw = None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        request = urllib.request.Request(self.base+'/api/v1'+path, data=raw, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(1_000_001)
                if len(raw) > 1_000_000:
                    raise SyncError('响应数据过大，已停止同步')
                data = json.loads(raw)
                return data['data']
        except urllib.error.HTTPError as exc:
            status = exc.code
            messages = {401: '设备授权无效或已过期，请重新授权', 403: '当前账号没有同步权限',
                        409: '云端版本已变化，已保留本地修改并停止覆盖，请核对另一台电脑',
                        429: '云端请求频率受限，请稍后重试'}
            raise SyncError(messages.get(status, f'云端拒绝同步（HTTP {status}），数据仍保留本机'), status) from None
        except SyncError:
            raise
        except Exception:
            raise SyncError('网络、超时或响应异常，同步未确认。数据仍保留本机，请重试') from None
