import argparse
from contextlib import ExitStack
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="旧版体验重构，本地预览阶段")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--local-demo', action='store_true', help='明确进入无云同步的模拟测试模式')
    mode.add_argument('--local-only', action='store_true', help='本机录单和自动备份，停用云同步')
    mode.add_argument('--lan-config', type=Path, help='局域网双机接力测试配置')
    parser.add_argument('--shop', choices=('bread','juanjuan'), default='bread')
    parser.add_argument('--db', type=Path)
    parser.add_argument('--api', help='Cloudflare测试API地址')
    parser.add_argument('--device', help='已有授权对应的本机设备编号；不传则自动生成并保存')
    args = parser.parse_args()
    if args.lan_config and not args.db:
        parser.error('--lan-config 必须通过 --db 指定独立试验数据库')
    if args.shop == 'juanjuan' and not args.lan_config:
        parser.error('店铺二需要局域网启动配置')
    appdata = Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'Library' / 'Application Support')))
    root = appdata / 'BreadSugar' / 'RebuildPreview'
    production = getattr(sys, 'frozen', False) and Path(sys.executable).with_name('production.mode').is_file()
    if args.local_only and not (args.db or production):
        parser.error('--local-only 需要通过 --db 指定订单数据库')
    database = args.db or root / ('preview.db' if args.local_demo else 'orders.db')
    api = args.api
    if production and not (args.local_demo or args.lan_config):
        production = appdata / 'BreadSugar' / 'RebuildProduction'
        root = production / 'AppProfile' / 'BreadSugar' / 'RebuildPreview'
        database = args.db if args.local_only and args.db else production / 'orders.db'
        api = 'https://orders.invalid'
    from .ui import OMSApp
    from .connection import Connection
    if args.lan_config:
        from .lan_client import LanConnection
        connection = LanConnection(args.lan_config, args.shop)
    else:
        connection = None if args.local_demo or args.local_only else Connection(root / 'connection.json', api, args.device)
    if args.local_only and not database.is_file():
        parser.error(f'找不到指定的订单数据库：{database}')
    with ExitStack() as session:
        if args.lan_config and os.name == 'nt':
            import msvcrt
            lock = session.enter_context(database.resolve().with_suffix(database.suffix + '.lan.lock').open('a+b'))
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                parser.error('这份局域网数据库已由另一个订单窗口开启')
        if args.lan_config:
            from .shops import before_upgrade
            before_upgrade(database, args.shop)
        app = OMSApp(database, local_demo=args.local_demo, connection=connection, local_only=args.local_only, shop=args.shop)
        app.mainloop()


if __name__ == '__main__':
    main()
