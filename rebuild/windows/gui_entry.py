import sys
import os
from pathlib import Path


def launch():
    from rebuild.__main__ import main

    exe = Path(sys.executable)
    if getattr(sys, 'frozen', False) and exe.with_name('dual-shop-test.mode').is_file():
        from rebuild.shops import NAMES
        from rebuild.ui import OMSApp
        from tkinter import messagebox
        shop = 'bread' if len(sys.argv) == 1 else (
            sys.argv[2] if len(sys.argv) == 3 and sys.argv[1] == '--shop' else None)
        if shop not in NAMES:
            messagebox.showerror('双店测试版', '测试启动参数无效')
            return
        database = exe.parent / 'test-data' / shop / 'orders.db'
        if not database.is_file():
            messagebox.showerror('双店测试版', '找不到该店的测试数据库副本')
            return
        app = OMSApp(database, local_only=True, shop=shop)
        app.title(f'【离线测试】{app.title()}')
        app.mainloop()
        return
    if not getattr(sys, 'frozen', False) or not exe.with_name('lan-production.mode').is_file() or sys.argv[1:] not in ([], ['--shop', 'juanjuan']):
        main()
        return
    try:
        appdata = Path(os.environ['LOCALAPPDATA']) / 'BreadSugar'
        secondary = exe.with_name('secondary.json')
        if secondary.is_file():
            config = secondary
            data = appdata / 'LanSecondaryClient'
        else:
            config = appdata / 'LanProduction' / 'primary.json'
            data = appdata / 'LanPrimaryClient'
        if sys.argv[1:]:
            data = data / 'juanjuan'
        if not config.is_file():
            raise ValueError('找不到局域网配置。主机需要已配置的局域网服务，副机需将 secondary.json 和 certificate.pem 放在 EXE 旁边。')
        data.mkdir(parents=True, exist_ok=True)
        sys.argv.extend(['--lan-config', str(config), '--db', str(data / 'orders.db')])
        main()
    except (OSError, ValueError, KeyError) as exc:
        from tkinter import Tk, messagebox
        root = Tk()
        root.withdraw()
        try:
            messagebox.showerror('局域网启动失败', str(exc), parent=root)
        finally:
            root.destroy()
        raise SystemExit(1)


if Path(sys.executable).stem == '店铺二' and sys.argv[1:] != ['--self-test']:
    if len(sys.argv) == 1:
        sys.argv.extend(['--shop', 'juanjuan'])
    elif '--self-test' not in sys.argv:
        raise SystemExit('请直接双击店铺入口')
if len(sys.argv) > 1 and sys.argv[1] == '--lan-server':
    del sys.argv[1]
    from rebuild.lan_server import main
    main()
elif '--self-test' in sys.argv:
    from rebuild.windows.self_test import main
    main()
else:
    launch()
