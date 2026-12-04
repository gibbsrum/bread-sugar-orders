import sqlite3
from contextlib import closing
from pathlib import Path

from .version import VERSION

NAMES = {'bread': '店铺一', 'juanjuan': '店铺二'}
ROUTES = {'bread': '', 'juanjuan': '/juanjuan'}


def before_upgrade(database, shop):
    database = Path(database)
    if not database.is_file():
        return
    directory = database.parent / '升级前备份'
    destination = directory / f'{NAMES[shop]}-{VERSION}.sqlite3'
    if destination.exists():
        return
    directory.mkdir(exist_ok=True)
    pending = destination.with_suffix('.tmp')
    with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(pending)) as target:
        source.backup(target)
        if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('升级前备份校验失败')
    pending.replace(destination)
