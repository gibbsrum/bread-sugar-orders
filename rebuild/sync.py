"""启动、退出和手动触发的Cloudflare快照同步。"""
from dataclasses import dataclass
from datetime import datetime


@dataclass
class SyncGate:
    ready: bool = False
    busy: bool = False
    error: str = "尚未同步"

    def run(self, operation):
        if self.busy:
            raise RuntimeError("同步正在进行")
        self.busy = True
        self.ready = False
        try:
            operation()
        except Exception as exc:
            self.error = str(exc)
            return False
        else:
            self.ready = True
            self.error = ""
            return True
        finally:
            self.busy = False

    def can_close(self, explicitly_keep_unsynced=False):
        return not self.busy and (self.ready or explicitly_keep_unsynced)


class SnapshotSync:
    """单写者顺序接力：不可见暂存块 + 云版本CAS + 持久原请求重试。"""
    def __init__(self, db, transport, scope):
        self.db, self.transport, self.scope = db, transport, scope

    def run(self):
        import base64
        import json
        import uuid
        from pathlib import Path
        from .core import now
        from .snapshot import export, encode, validate, sha, replace, MAX_BYTES
        # Verifies authority even if we have no local change; no cached expiry assumptions.
        identity = self.transport.call('/auth/whoami')
        if identity.get('role') not in ('admin', 'scanner'):
            raise RuntimeError('此设备没有编辑同步权限，请由管理员授权扫码员或管理员角色')
        with self.db.get_conn() as conn:
            binding = conn.execute('SELECT scope FROM sync_binding WHERE id=1').fetchone()
            if binding and binding[0] != self.scope:
                raise RuntimeError('本地数据库属于另一云端连接，已停止同步；请使用对应的数据文件')
            conn.execute('INSERT OR IGNORE INTO sync_binding VALUES(1,?)', (self.scope,))
            state = dict(zip([c[0] for c in conn.execute('SELECT * FROM sync_state').description], conn.execute('SELECT * FROM sync_state').fetchone()))
            pending = conn.execute('SELECT id,content,sha256,base_revision,local_revision FROM sync_pending').fetchone()
            if not pending and state['local_revision'] != state['uploaded_revision']:
                doc = validate(export(conn))
                raw = encode(doc)
                id_ = str(uuid.uuid4())
                conn.execute('INSERT INTO sync_pending VALUES(?,?,?,?,?)', (id_, raw.decode(), sha(raw), state['cloud_revision'], state['local_revision']))
                pending = (id_, raw.decode(), sha(raw), state['cloud_revision'], state['local_revision'])
        if pending:
            id_, content, digest, base, revision = pending
            raw = content.encode('utf-8')
            if len(raw) > MAX_BYTES or sha(raw) != digest:
                raise RuntimeError('本机待上传数据损坏，已停止同步，请从本地备份核查')
            # Reuse exact part/commit id after timeout. Never mint a replacement request automatically.
            pieces = [raw[i:i+131072] for i in range(0, len(raw), 131072)]
            for index, part in enumerate(pieces):
                ack = self.transport.call('/rebuild/chunks', 'POST', {'snapshot_id': id_, 'part': index,
                    'total': len(pieces), 'sha256': sha(part), 'content': base64.b64encode(part).decode()}, f'{id_}_part_{index}')
                if ack.get('sha256') != sha(part) or ack.get('part') != index:
                    raise RuntimeError('上传分块确认错误，未标记成功')
            ack = self.transport.call('/rebuild/commit', 'POST', {'snapshot_id': id_, 'sha256': digest,
                                       'expected_revision': base}, id_+'_commit')
            if ack.get('snapshot_id') != id_ or ack.get('sha256') != digest or ack.get('revision') != base+1:
                raise RuntimeError('云端提交确认错误，未标记成功')
            with self.db.get_conn() as conn:
                conn.execute('''UPDATE sync_state SET uploaded_revision=?,cloud_revision=?,last_upload=?,
                    cloud_version_time=NULL WHERE id=1''', (revision, base+1, now()))
                conn.execute('DELETE FROM sync_pending WHERE id=?', (id_,))
            # Direct users of this class may have changed data during upload; UI locks editing.
            if self.db.sync_status()['local_revision'] != revision:
                raise RuntimeError('同步过程中本地又有修改，请再次点击同步；本次未下载覆盖')
        head = self.transport.call('/rebuild/head')
        state = self.db.sync_status()
        if type(head.get('revision')) is not int or head['revision'] < state['cloud_revision']:
            raise RuntimeError('云端版本异常，已停止下载')
        doc = None
        if head.get('snapshot_id'):
            if type(head.get('total')) is not int or not 1 <= head['total'] <= 128:
                raise RuntimeError('下载快照分块数错误')
            pieces = []
            for index in range(head['total']):
                piece = self.transport.call(f"/rebuild/snapshots/{head['snapshot_id']}/chunks/{index}")
                raw = base64.b64decode(piece['content'], validate=True)
                if piece.get('part') != index or piece.get('total') != head['total'] or sha(raw) != piece.get('sha256'):
                    raise RuntimeError('下载分块校验失败，本地数据未替换')
                pieces.append(raw)
            raw = b''.join(pieces)
            if len(raw) > MAX_BYTES or sha(raw) != head.get('sha256'):
                raise RuntimeError('下载快照完整性校验失败，本地数据未替换')
            doc = validate(json.loads(raw))
        elif head['revision'] != 0 or state['cloud_revision'] != 0:
            raise RuntimeError('云端快照缺失，本地数据未替换')
        latest = self.transport.call('/rebuild/head')
        if latest.get('revision') != head['revision'] or latest.get('snapshot_id') != head.get('snapshot_id'):
            raise RuntimeError('云端在下载期间更新，请重试；本地数据尚未替换')
        cloud_time = latest.get('created_at') if head.get('snapshot_id') else None
        try:
            if not isinstance(cloud_time, str) or datetime.fromisoformat(cloud_time).utcoffset() is None:
                cloud_time = None
        except ValueError:
            cloud_time = None
        if cloud_time is None and head.get('snapshot_id') and head['revision'] == state['cloud_revision']:
            cloud_time = state['cloud_version_time']
        # Keep an independent verified local backup BEFORE any replacement.
        backup = Path(self.db.db_name).parent / 'sync-backups' / (str(uuid.uuid4())+'.db')
        self.db.backup(backup)
        with self.db.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current = conn.execute('SELECT local_revision,uploaded_revision FROM sync_state WHERE id=1').fetchone()
            if current[0] != current[1] or current[0] != state['local_revision']:
                raise RuntimeError('本地仍有未上传修改，已取消下载覆盖')
            if doc is not None:
                replace(conn, doc)
            revision = conn.execute('SELECT local_revision FROM sync_state WHERE id=1').fetchone()[0]
            downloaded_at = now()
            version_time = downloaded_at if head['revision'] != state['cloud_revision'] else state['data_version_time']
            conn.execute('''UPDATE sync_state SET uploaded_revision=?,cloud_revision=?,last_download=?,
                data_version_time=?,cloud_version_time=? WHERE id=1''',
                (revision, head['revision'], downloaded_at, version_time, cloud_time))
        return self.db.sync_status()
