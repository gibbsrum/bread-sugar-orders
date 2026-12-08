"""Interactive, per-user upgrade of the LAN production clients and host task."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import shutil
import queue
import threading
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from zipfile import ZipFile
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from rebuild.lan_client import LanConnection
from rebuild.version import VERSION


def powershell(script, **variables):
    prefix = "$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    modules = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/Modules'
    variables['PSModulePath'] = str(modules) + os.pathsep + os.environ.get('PSModulePath', '')
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', prefix + script],
                            env=os.environ | {k: str(v) for k, v in variables.items()},
                            capture_output=True, encoding='utf-8', errors='replace',
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Windows 操作失败')
    return result.stdout.strip()


def document(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def read_row(path, sql):
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        return conn.execute(sql).fetchone()


class ActiveSession(ValueError):
    pass


def allow_lan(port):
    # Permit only the configured service port from directly connected subnets.
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('局域网端口无效')
    script = """
    $ErrorActionPreference='Stop'
    foreach($protocol in @('TCP','UDP')){
        $name="BreadSugar-LAN-$protocol-PORTNUM"
        if(!(Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue)){
            New-NetFirewallRule -Name $name -DisplayName $name -Direction Inbound -Action Allow -Protocol $protocol -LocalPort PORTNUM -RemoteAddress LocalSubnet | Out-Null
        }
    }
    """.replace('PORTNUM', str(port))
    import base64
    encoded = base64.b64encode(script.encode('utf-16le')).decode('ascii')
    powershell("$p=Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -Wait -PassThru "
               "-ArgumentList @('-NoProfile','-EncodedCommand',$env:RULE_SCRIPT);"
               "if($p.ExitCode){throw '未能配置局域网发现防火墙规则'}", RULE_SCRIPT=encoded)


def check_idle(client, host=None):
    for db in (client / 'orders.db', client / 'juanjuan/orders.db'):
        if db.exists() and read_row(db, "SELECT 1 FROM sqlite_master WHERE name='lan_session'"):
            if read_row(db, 'SELECT 1 FROM lan_session WHERE base IS NOT NULL OR pending IS NOT NULL'):
                raise ActiveSession('本机仍有录单权或待上传数据，请回到原客户端完成交接。')
    if host:
        main = host.parent / document(host)['database']
        for db in (main, host.parent / 'juanjuan/handoff.sqlite3'):
            if db == main or db.exists():
                if read_row(db, 'SELECT 1 FROM head WHERE owner IS NOT NULL'):
                    raise ActiveSession('仍有电脑持有录单权，请先从该电脑正常退出。')


def extract(package, destination, report=lambda text: None):
    with ZipFile(package) as archive:
        manifest = json.loads(archive.read('BreadSugarRebuild/files-sha256.json'))
        if archive.read('VERSION.txt').decode().strip() != VERSION:
            raise ValueError('升级包版本错误')
        for index, (name, digest) in enumerate(manifest.items(), 1):
            if index == 1 or index % 25 == 0 or index == len(manifest):
                report(f"解包并校验文件 {index}/{len(manifest)}")
            path = destination / name
            if not path.resolve().is_relative_to(destination.resolve()):
                raise ValueError('无效的升级包目录')
            data = archive.read('BreadSugarRebuild/' + name)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('升级包校验失败')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (destination / 'lan-production.mode').write_bytes(archive.read('BreadSugarRebuild/lan-production.mode'))


def verify(config):
    for shop in ('bread', 'juanjuan'):
        connection = LanConnection(config, shop)
        try:
            result = connection.call('/health', {})
        except OSError as exc:
            name = '原店' if shop == 'bread' else '第二家店'
            raise ConnectionError(f'{name}连接验证失败（{connection.host}:{connection.port}）：{exc}') from exc
        if result != {'version': VERSION, 'shop': shop}:
            raise ValueError('主机版本或店铺入口校验失败')


TASK = "$t=Get-ScheduledTask -TaskName 'BreadSugar LAN Host' -TaskPath '\\';"
STOP = "Stop-ScheduledTask -InputObject $t;"
START = "Start-ScheduledTask -InputObject $t;"
SWITCH = """
$a=New-ScheduledTaskAction -Execute $env:APP_EXE -Argument ('--lan-server "'+$env:HOST_CONFIG+'"') -WorkingDirectory (Split-Path $env:APP_EXE)
Set-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath -Action $a | Out-Null;
"""
RESTORE = """
$a=Get-Content -LiteralPath $env:OLD_ACTION -Raw -Encoding UTF8 | ConvertFrom-Json
$params=@{Execute=$a.Execute}
if($a.Arguments){$params.Argument=$a.Arguments}
if($a.WorkingDirectory){$params.WorkingDirectory=$a.WorkingDirectory}
Set-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath -Action (New-ScheduledTaskAction @params) | Out-Null;
"""
LINKS = """
$w=New-Object -ComObject WScript.Shell
$source=Join-Path $env:APP_DIR '_internal/rebuild/windows/maltese.ico'
$hash=(Get-FileHash -LiteralPath $source).Hash.Substring(0,16)
$icon=Join-Path $env:APP_DIR ("juanjuan-"+$hash+".ico")
Copy-Item -LiteralPath $source -Destination $icon -Force
Add-Type -Name Shell -Namespace IconFix -MemberDefinition '[System.Runtime.InteropServices.DllImport("shell32.dll",CharSet=System.Runtime.InteropServices.CharSet.Unicode)] public static extern void SHChangeNotify(int e,uint f,string path,System.IntPtr p);'
function Save-Link($shortcut,$exe){
 if($exe -eq '店铺二.exe'){$shortcut.IconLocation=$icon+',0'}
 else{$shortcut.IconLocation=$shortcut.TargetPath+',0'}
 $shortcut.Save()
 [IconFix.Shell]::SHChangeNotify(0x2000,5,$shortcut.FullName,[IntPtr]::Zero)
}
$d=[Environment]::GetFolderPath('DesktopDirectory')
Get-ChildItem -LiteralPath $d -Filter *.lnk | ForEach-Object {
 $old=$w.CreateShortcut($_.FullName)
 if($old.TargetPath -and (Test-Path -LiteralPath $old.TargetPath)){
  $dir=Split-Path $old.TargetPath
  $name=[IO.Path]::GetFileName($old.TargetPath)
  if((Test-Path -LiteralPath (Join-Path $dir 'lan-production.mode')) -and $old.Arguments -in @('','--shop juanjuan') -and $name -in @('BreadSugarRebuild.exe','店铺二.exe','店铺一.cmd','店铺二.cmd')){
   $new='BreadSugarRebuild.exe'
   if($name.StartsWith('店铺二') -or $old.Arguments -eq '--shop juanjuan'){$new='店铺二.exe'}
   $old.TargetPath=Join-Path $env:APP_DIR $new
   $old.Arguments=''
   $old.WorkingDirectory=$env:APP_DIR
   Save-Link $old $new
  }
 }
}
foreach($pair in @(@('店铺一','BreadSugarRebuild.exe'),@('店铺二','店铺二.exe'))){
 $link=$w.CreateShortcut((Join-Path $d ($pair[0]+'.lnk')))
 $target=Join-Path $env:APP_DIR $pair[1]
 $link.TargetPath=$target
 $link.Arguments=''
 $link.WorkingDirectory=$env:APP_DIR
 Save-Link $link $pair[1]
}
"""


def secondary_config(install):
    # Resolve the actual old launcher, including desktops redirected to OneDrive.
    paths = powershell("""
    $w=New-Object -ComObject WScript.Shell
    Get-ChildItem -LiteralPath ([Environment]::GetFolderPath('DesktopDirectory')) -Filter *.lnk | ForEach-Object {
      $p=$w.CreateShortcut($_.FullName).TargetPath
      if($p -and ([IO.Path]::GetFileName($p) -in @('BreadSugarRebuild.exe','店铺二.exe','店铺一.cmd','店铺二.cmd'))){Split-Path $p}
    }""").splitlines()
    candidates = {Path(p).resolve() / 'secondary.json' for p in paths}
    candidates.add(install / 'secondary.json')
    existing = [p for p in candidates if p.is_file()]
    if len(existing) == 1:
        return existing[0]
    selected = filedialog.askopenfilename(title='请选择原副机正式程序旁的 secondary.json',
                                           filetypes=[('副机配置', 'secondary.json')])
    if not selected:
        raise ValueError('已取消升级')
    return Path(selected)


WAIT_STOP = """
$deadline=(Get-Date).AddSeconds(30)
while ((Get-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath).State -in @('Running','Queued')) {
 if ((Get-Date) -ge $deadline) {throw '主机服务仍在退出，请稍后重新运行升级器。'}
 Start-Sleep -Milliseconds 300
}
"""


def move_directory(source, destination, timeout=20):
    deadline = time.monotonic() + timeout
    while True:
        try:
            source.rename(destination)
            return
        except OSError as exc:
            if getattr(exc, 'winerror', None) not in (5, 32, 33):
                raise
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f'Windows 未允许移动目录：{source}。\n'
                    '请关闭正在使用该目录的订单程序、终端和文件窗口，'
                    '将升级器复制到桌面后重试。若仍失败，请检查目录写入权限。'
                ) from exc
            time.sleep(0.25)


def upgrade(package, root, install, host, config, report=lambda text: None, preserve_session=False, address_hint=None):
    report("检查录单权和订单窗口")
    if getattr(sys, 'frozen', False) and Path(sys.executable).resolve().is_relative_to(install.resolve()):
        raise ValueError('升级器位于待更新目录内。请先将升级器复制到桌面，再从桌面运行。')
    client = root / ('LanPrimaryClient' if host else 'LanSecondaryClient')
    if not preserve_session:
        check_idle(client, host)
    if powershell("Get-Process BreadSugarRebuild,店铺二 -ErrorAction SilentlyContinue | Where-Object MainWindowHandle -ne 0 | Select-Object -Expand Id;exit 0"):
        raise ValueError('请先正常关闭本机订单窗口')
    backup_root = root / 'UpgradeBackups'
    backup_root.mkdir(exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix=VERSION+'-', dir=backup_root))
    install.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='stage-', dir=install.parent))
    extract(package, stage, report)
    old_action = backup / 'task-action.json'
    if host:
        previous = json.loads(powershell(TASK + """
        if($t.Actions.Count -ne 1 -or !$t.Actions[0].Execute){throw '任务操作无法自动升级'}
        $t.Actions[0] | Select-Object Execute,Arguments,WorkingDirectory | ConvertTo-Json -Compress"""))
        old_action.write_text(json.dumps(previous), encoding='utf-8')
    else:
        cert = config.parent / document(config)['certificate']
        settings = document(config)
        settings['certificate'] = 'certificate.pem'
        shutil.copy2(cert, stage / 'certificate.pem')
        (stage / 'secondary.json').write_text(json.dumps(settings), encoding='utf-8')
        report('验证副机到主机的双店连接')
        if address_hint:
            cache = LanConnection(stage/'secondary.json').cache
            cache.write_text(str(ipaddress.IPv4Address(address_hint)), encoding='ascii')
        verify(stage / 'secondary.json')
    previous_install = backup / 'previous-install'
    stopped = changed = installed = False
    try:
        if host:
            report("停止旧主机服务")
            powershell(TASK + STOP)
            stopped = True
            powershell(TASK + WAIT_STOP)
        if not preserve_session:
            check_idle(client, host)
        def copy_file(source, target):
            report(f'备份数据 · {Path(source).name}')
            return shutil.copy2(source, target)
        if host:
            shutil.copytree(host.parent, backup / 'LanProduction', copy_function=copy_file)
        if client.exists():
            shutil.copytree(client, backup / client.name, copy_function=copy_file)
        report("安装新版程序")
        if install.exists():
            move_directory(install, previous_install)
        move_directory(stage, install)
        installed = True
        if host:
            report("启动新版主机服务")
            powershell(TASK + SWITCH, APP_EXE=install/'BreadSugarRebuild.exe', HOST_CONFIG=host)
            changed = True
            powershell(TASK + START)
            for attempt in range(12):
                report(f"验证两家店铺的连接 · 第 {attempt + 1}/12 次")
                try:
                    verify(config)
                    break
                except Exception:
                    if attempt == 11:
                        raise
                    time.sleep(1)
    except Exception:
        report("升级未完成，正在恢复原配置")
        if changed:
            powershell(TASK + STOP)
            powershell(TASK + WAIT_STOP)
        if installed:
            move_directory(install, backup / 'failed-install')
        if previous_install.exists():
            move_directory(previous_install, install)
        if changed:
            powershell(TASK + RESTORE, OLD_ACTION=old_action)
        if stopped:
            powershell(TASK + START)
        raise
    try:
        report("更新桌面快捷方式")
        powershell(LINKS, APP_DIR=install)
    except Exception as exc:
        raise RuntimeError(f'程序已升级，创建桌面快捷方式失败。请从 {install} 中打开店铺 EXE。') from exc
    return backup


def run_with_progress(window, role, operation):
    events = queue.Queue()
    window.title(f'{role}升级 · v{VERSION}')
    window.geometry('480x170')
    window.protocol('WM_DELETE_WINDOW', window.bell)
    panel = ttk.Frame(window, padding=20)
    panel.pack(fill='both', expand=True)
    status = ttk.Label(panel, text='准备升级', wraplength=435)
    status.pack(anchor='w')
    bar = ttk.Progressbar(panel, mode='indeterminate')
    bar.pack(fill='x', pady=14)
    elapsed = ttk.Label(panel)
    elapsed.pack(anchor='w')
    window.deiconify()
    bar.start(60)
    start = time.perf_counter()
    outcome = []

    def worker():
        try:
            value = operation(lambda text: events.put(('status', text)))
            events.put(('done', value))
        except Exception as exc:
            events.put(('error', exc))

    def poll():
        while not events.empty():
            kind, value = events.get_nowait()
            if kind != 'status':
                outcome.append(value)
                bar.stop()
                window.withdraw()
                panel.destroy()
                window.quit()
                return
            status.configure(text=value)
        elapsed.configure(text=f'已用时 {int(time.perf_counter()-start)} 秒')
        window.after(100, poll)

    threading.Thread(target=worker, daemon=True).start()
    window.after(0, poll)
    window.mainloop()
    if isinstance(outcome[0], Exception):
        raise outcome[0]
    return outcome[0]


def main():
    # Explorer or a terminal can pass the old install folder as our working directory.
    os.chdir(tempfile.gettempdir())
    window = tk.Tk()
    window.withdraw()
    root = Path(os.environ['LOCALAPPDATA']) / 'BreadSugar'
    install = Path(os.environ['LOCALAPPDATA']) / 'Programs/BreadSugarLAN'
    host = root / 'LanProduction/host.json'
    try:
        primary = host.with_name('primary.json')
        if host.exists() != primary.exists():
            raise ValueError('主机配置不完整，请核对 LanProduction 目录')
        if not host.exists():
            host = None
        elif (root / 'LanSecondaryClient/orders.db').exists():
            role = messagebox.askyesnocancel('发现两种角色配置','此电脑按主机升级吗？选择“否”按副机升级。')
            if role is None:
                return
            if not role:
                host = None
        role = '主机' if host else '副机'
        if not messagebox.askokcancel('订单系统升级器', f'检测为{role}，目标版本 v{VERSION}。\n请先退出两台电脑的订单程序。\n点击确定开始备份并升级。'):
            return
        config = primary if host else secondary_config(install)
        client = root / ('LanPrimaryClient' if host else 'LanSecondaryClient')
        preserve_session = False
        try:
            check_idle(client, host)
        except ActiveSession as exc:
            preserve_session = messagebox.askyesno('保留原录单会话升级',
                f'{exc}\n如因旧地址失效而无法交接，请先关闭两台订单窗口。是否保留现有录单权及未上传数据升级？完成后须先打开原持权电脑。', default='no')
            if not preserve_session:
                return
        if host:
            allow_lan(document(host)['port'])
        root.mkdir(parents=True, exist_ok=True)
        import msvcrt
        with (root/'upgrade.lock').open('a+b') as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            hint = None
            while True:
                try:
                    backup = run_with_progress(window, role, lambda report: upgrade(
                        Path(sys._MEIPASS)/'payload.zip', root, install, host, config, report, preserve_session, hint))
                    break
                except ConnectionError as exc:
                    if host:
                        raise
                    hint = simpledialog.askstring('副机连接主机', f'{exc}\n\n跨路由器时，广播可能无法到达主机。请输入主机当前 IPv4 地址以直接验证连接。', parent=window)
                    if not hint:
                        return
                    hint = str(ipaddress.IPv4Address(hint.strip()))
        messagebox.showinfo('升级完成', f'{role} v{VERSION} 已就绪，桌面已建立两个店铺入口。\n备份目录：{backup}')
    except Exception as exc:
        messagebox.showerror('升级未完成', str(exc))
        sys.exit(1)


if __name__ == '__main__':
    main()
