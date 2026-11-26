import sys
import os
from pathlib import Path


def launch():
    from rebuild.__main__ import main

    exe = Path(sys.executable)
    if not getattr(sys, 'frozen', False) or not exe.with_name('lan-production.mode').is_file() or len(sys.argv) != 1:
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


if len(sys.argv) > 1 and sys.argv[1] == '--lan-server':
    del sys.argv[1]
    from rebuild.lan_server import main
    main()
elif '--self-test' in sys.argv:
    from rebuild.windows.self_test import main
    main()
else:
    launch()
