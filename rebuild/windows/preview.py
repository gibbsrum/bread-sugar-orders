"""在局域网测试基线的独立副本上离线运行当前源码。"""
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from contextlib import closing

ROOT = Path(__file__).resolve().parents[2]
SEED = ROOT / 'data/rebuild-local-test/production-snapshot.db'


def copy_database(origin, destination):
    with closing(sqlite3.connect(origin.resolve().as_uri() + '?mode=ro', uri=True)) as source, closing(sqlite3.connect(destination)) as target:
        source.backup(target)
        if target.execute('PRAGMA integrity_check').fetchone() != ('ok',) or target.execute('PRAGMA foreign_key_check').fetchone():
            raise RuntimeError('测试副本未通过 SQLite 完整性检查')


def main():
    if not SEED.is_file():
        raise FileNotFoundError(f'缺少局域网离线测试基线：{SEED}')
    folder = Path(tempfile.mkdtemp(prefix='BreadSugar-Rebuild-Preview-'))
    database = folder / 'preview.db'
    copy_database(SEED, database)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute('INSERT OR REPLACE INTO sync_binding VALUES(1, ?)', ('local-test-only',))
    print('本地离线测试，运行当前源码。数据目录：', folder, flush=True)
    subprocess.run([sys.executable, '-m', 'rebuild', '--local-demo', '--db', str(database)], cwd=ROOT, check=True)

if __name__=='__main__':main()
