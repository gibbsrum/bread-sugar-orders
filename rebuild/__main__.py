import argparse
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="旧版体验重构，本地预览阶段")
    parser.add_argument('--local-demo', action='store_true', help='明确进入无云同步的模拟测试模式')
    parser.add_argument('--db', type=Path)
    parser.add_argument('--api', help='Cloudflare测试API地址')
    parser.add_argument('--device', help='已有授权对应的本机设备编号；不传则自动生成并保存')
    args = parser.parse_args()
    appdata = Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'Library' / 'Application Support')))
    root = appdata / 'BreadSugar' / 'RebuildPreview'
    database = args.db or root / ('preview.db' if args.local_demo else 'orders.db')
    api = args.api
    if getattr(sys, 'frozen', False) and Path(sys.executable).with_name('production.mode').is_file() and not args.local_demo:
        production = appdata / 'BreadSugar' / 'RebuildProduction'
        root = production / 'AppProfile' / 'BreadSugar' / 'RebuildPreview'
        database = production / 'orders.db'
        api = 'https://orders.invalid'
    from .ui import OMSApp
    from .connection import Connection
    connection = None if args.local_demo else Connection(root / 'connection.json', api, args.device)
    app = OMSApp(database, local_demo=args.local_demo, connection=connection)
    app.mainloop()


if __name__ == '__main__':
    main()
