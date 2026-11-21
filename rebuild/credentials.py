"""设备凭据只保存在操作系统凭据库；网络结果不确定时保留原请求。"""
import hashlib
import json
import secrets
import uuid


class CredentialVault:
    def __init__(self, base, device, backend=None):
        if backend is None:
            import keyring
            backend = keyring.get_keyring()
            module = type(backend).__module__
            if module not in ("keyring.backends.macOS", "keyring.backends.Windows"):
                raise RuntimeError("系统凭据库不可用，请启用 Mac 钥匙串或 Windows 凭据管理器")
        self.backend = backend
        self.service = "BreadSugar.LiveOrders." + hashlib.sha256(base.rstrip('/').encode()).hexdigest()
        self.account = device

    def read(self):
        raw = self.backend.get_password(self.service, self.account)
        if not raw:
            return {}
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise RuntimeError("设备凭据损坏，请联系管理员重新授权")
        return value

    def write(self, value):
        self.backend.set_password(self.service, self.account, json.dumps(value))


class DeviceSession:
    def __init__(self, vault, api):
        self.vault, self.api = vault, api

    def begin(self, action, code=None):
        state = self.vault.read()
        if state.get("pending"):
            raise RuntimeError("上次授权结果尚未确认，请先重试原请求")
        if action not in ("activate", "renew", "logout"):
            raise ValueError("未知授权操作")
        current = state.get("current", {})
        if action != "activate" and not current.get("token"):
            raise RuntimeError("此设备尚未激活")
        token = secrets.token_hex(32) if action != "logout" else None
        body = {"code": code} if action == "activate" else {"expected_credential_id": current["identity"]["id"]}
        if token:
            body["token_hash"] = hashlib.sha256(token.encode()).hexdigest()
        state["pending"] = {"action": action, "body": body, "request_id": str(uuid.uuid4()), "new_token": token, "old_token": current.get("token", "")}
        self.vault.write(state)

    def retry(self, callback):
        state = self.vault.read()
        pending = state.get("pending")
        if not pending:
            raise RuntimeError("没有等待确认的授权请求")
        self.api.token = pending["old_token"]

        def done(status, response):
            latest = self.vault.read()
            if latest.get("pending") != pending:
                callback(409, {"error": {"message": "本机授权状态已变化"}})
                return
            if status in (200, 201):
                latest = {} if pending["action"] == "logout" else {"current": {"token": pending["new_token"], "identity": response["data"]}}
                self.vault.write(latest)
                self.api.token = latest.get("current", {}).get("token", "")
            # Keep the exact body and credentials even after a definitive rejection.
            # The user must explicitly discard an unsuccessful operation before replacing it.
            callback(status, response)

        self.api.call("/auth/" + pending["action"], done, "POST", pending["body"], pending["request_id"])

    def discard_rejected(self):
        state = self.vault.read()
        state.pop("pending", None)
        self.vault.write(state)
