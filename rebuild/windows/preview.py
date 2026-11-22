"""从正式库创建离线测试基线，并在独立副本上运行当前源码。"""
import argparse
import os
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


def refresh_snapshot():
    production = Path(os.environ['LOCALAPPDATA']) / 'BreadSugar/RebuildProduction/orders.db'
    if not production.is_file():
        raise FileNotFoundError(f'找不到正式数据库：{production}')
    SEED.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SEED.parent) as folder:
        staging = Path(folder) / SEED.name
        copy_database(production, staging)
        staging.replace(SEED)
    print('已更新本地测试基线：', SEED)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh-snapshot', action='store_true', help='只刷新测试基线，不启动界面')
    args = parser.parse_args()
    if args.refresh_snapshot:
        refresh_snapshot()
        return
    if not SEED.is_file():
        parser.error('缺少测试基线，请先用 preview.cmd --refresh-snapshot 创建')
    folder = Path(tempfile.mkdtemp(prefix='BreadSugar-Rebuild-Preview-'))
    database = folder / 'preview.db'
    copy_database(SEED, database)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute('INSERT OR REPLACE INTO sync_binding VALUES(1, ?)', ('local-test-only',))
    print('本地离线测试，运行当前源码。数据目录：', folder, flush=True)
    subprocess.run([sys.executable, '-m', 'rebuild', '--local-demo', '--db', str(database)], cwd=ROOT, check=True)

if __name__=='__main__':main()
