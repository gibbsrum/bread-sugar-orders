"""Persistent single-writer coordination for the LAN host."""
import json
import secrets
import sqlite3
from contextlib import contextmanager

from .snapshot import MAX_BYTES, encode, sha, validate


class HandoffConflict(RuntimeError):
    """The client does not own the current editing session or revision."""


class HandoffStore:
    def __init__(self, path, initial_snapshot):
        self.path = path
        content = self._encode(initial_snapshot)
        with self._transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS head (
                id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
                content BLOB NOT NULL, owner TEXT, ticket TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS receipts (
                ticket TEXT PRIMARY KEY, owner TEXT NOT NULL, base INTEGER NOT NULL,
                digest TEXT, revision INTEGER NOT NULL)""")
            db.execute('INSERT OR IGNORE INTO head VALUES(1, 0, ?, NULL, NULL)', (content,))

    @staticmethod
    def _encode(snapshot):
        content = encode(validate(snapshot))
        if len(content) > MAX_BYTES:
            raise ValueError('局域网快照超过大小限制')
        return content

    @contextmanager
    def _transaction(self):
        db = sqlite3.connect(self.path)
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                yield db
        finally:
            db.close()

    def acquire(self, owner, ticket):
        """Acquire or resume the same client-persisted random ticket."""
        if not owner or len(ticket) != 64 or any(c not in '0123456789abcdef' for c in ticket):
            raise ValueError('设备标识或接力凭据无效')
        with self._transaction() as db:
            revision, content, holder, active = db.execute(
                'SELECT revision, content, owner, ticket FROM head WHERE id=1'
            ).fetchone()
            used = db.execute('SELECT 1 FROM receipts WHERE ticket=?', (ticket,)).fetchone()
            if used:
                raise HandoffConflict('接力凭据已完成，请开启新会话')
            if holder is not None and (holder != owner or not secrets.compare_digest(active, ticket)):
                return {'writable': False, 'owner': holder, 'revision': revision, 'snapshot': json.loads(content)}
            db.execute('UPDATE head SET owner=?, ticket=? WHERE id=1', (owner, ticket))
            return {'writable': True, 'owner': owner, 'revision': revision, 'snapshot': json.loads(content)}

    def finish(self, owner, ticket, base_revision, snapshot=None):
        """Commit a complete snapshot and release the writer atomically."""
        content = None if snapshot is None else self._encode(snapshot)
        digest = None if content is None else sha(content)
        with self._transaction() as db:
            receipt = db.execute(
                'SELECT owner, base, digest, revision FROM receipts WHERE ticket=?', (ticket,)
            ).fetchone()
            if receipt:
                if receipt[:3] != (owner, base_revision, digest):
                    raise HandoffConflict('重试内容与已确认的交接不一致')
                return receipt[3]
            revision, holder, active, previous = db.execute(
                'SELECT revision, owner, ticket, content FROM head WHERE id=1'
            ).fetchone()
            if holder != owner or active != ticket or revision != base_revision:
                raise HandoffConflict('录单权或基础版本已变化，已拒绝覆盖')
            if content is not None:
                incoming = json.loads(content)
                previous_history = json.loads(previous)['tables'].get('product_import_history')
                if previous_history and 'product_import_history' not in incoming['tables']:
                    incoming['tables']['product_import_history'] = previous_history
                    content = self._encode(incoming)
            next_revision = revision + (content is not None)
            db.execute('UPDATE head SET revision=?, content=COALESCE(?,content), owner=NULL, ticket=NULL WHERE id=1',
                       (next_revision, content))
            db.execute('INSERT INTO receipts VALUES(?,?,?,?,?)', (ticket, owner, base_revision, digest, next_revision))
            return next_revision
