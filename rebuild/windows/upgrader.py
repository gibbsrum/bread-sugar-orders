"""Interactive, per-user upgrade of the LAN production clients and host task."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from zipfile import ZipFile
import tkinter as tk
from tkinter import filedialog, messagebox

from rebuild.lan_client import LanConnection
from rebuild.version import VERSION


def powershell(script, **variables):
    prefix = "$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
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


def check_idle(client, host=None):
    for db in (client / 'orders.db', client / 'juanjuan/orders.db'):
        if db.exists() and read_row(db, "SELECT 1 FROM sqlite_master WHERE name='lan_session'"):
            if read_row(db, 'SELECT 1 FROM lan_session WHERE base IS NOT NULL OR pending IS NOT NULL'):
                raise ValueError('本机仍有录单权或待上传数据，请回到原客户端完成交接。')
    if host:
        main = host.parent / document(host)['database']
        for db in (main, host.parent / 'juanjuan/handoff.sqlite3'):
            if db == main or db.exists():
                if read_row(db, 'SELECT 1 FROM head WHERE owner IS NOT NULL'):
                    raise ValueError('仍有电脑持有录单权，请先从该电脑正常退出。')


def extract(package, destination):
    with ZipFile(package) as archive:
        manifest = json.loads(archive.read('BreadSugarRebuild/files-sha256.json'))
        if archive.read('VERSION.txt').decode().strip() != VERSION:
            raise ValueError('升级包版本错误')
        for name, digest in manifest.items():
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
        if LanConnection(config, shop).call('/health', {}) != {'version': VERSION, 'shop': shop}:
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
   $old.IconLocation=$old.TargetPath+',0'
   $old.Save()
  }
 }
}
foreach($pair in @(@('店铺一','BreadSugarRebuild.exe'),@('店铺二','店铺二.exe'))){
 $link=$w.CreateShortcut((Join-Path $d ($pair[0]+'.lnk')))
 $target=Join-Path $env:APP_DIR $pair[1]
 $link.TargetPath=$target
 $link.Arguments=''
 $link.WorkingDirectory=$env:APP_DIR
 $link.IconLocation=$target+',0'
 $link.Save()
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


def upgrade(package, root, install, host, config):
    client = root / ('LanPrimaryClient' if host else 'LanSecondaryClient')
    check_idle(client, host)
    if powershell("Get-Process BreadSugarRebuild,店铺二 -ErrorAction SilentlyContinue | Where-Object MainWindowHandle -ne 0 | Select-Object -Expand Id;exit 0"):
        raise ValueError('请先正常关闭本机订单窗口')
    backup_root = root / 'UpgradeBackups'
    backup_root.mkdir(exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix=VERSION+'-', dir=backup_root))
    install.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='stage-', dir=install.parent))
    extract(package, stage)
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
        verify(stage / 'secondary.json')
    previous_install = backup / 'previous-install'
    stopped = changed = installed = False
    try:
        if host:
            powershell(TASK + STOP)
            stopped = True
        check_idle(client, host)
        if host:
            shutil.copytree(host.parent, backup / 'LanProduction')
        if client.exists():
            shutil.copytree(client, backup / client.name)
        if install.exists():
            install.rename(previous_install)
        stage.rename(install)
        installed = True
        if host:
            powershell(TASK + SWITCH, APP_EXE=install/'BreadSugarRebuild.exe', HOST_CONFIG=host)
            changed = True
            powershell(TASK + START)
            for attempt in range(12):
                try:
                    verify(config)
                    break
                except Exception:
                    if attempt == 11:
                        raise
                    time.sleep(1)
    except Exception:
        if changed:
            powershell(TASK + STOP)
        if installed:
            install.rename(backup / 'failed-install')
        if previous_install.exists():
            previous_install.rename(install)
        if changed:
            powershell(TASK + RESTORE, OLD_ACTION=old_action)
        if stopped:
            powershell(TASK + START)
        raise
    try:
        powershell(LINKS, APP_DIR=install)
    except Exception as exc:
        raise RuntimeError(f'程序已升级，创建桌面快捷方式失败。请从 {install} 中打开店铺 EXE。') from exc
    return backup


def main():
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
        root.mkdir(parents=True, exist_ok=True)
        import msvcrt
        with (root/'upgrade.lock').open('a+b') as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            backup = upgrade(Path(sys._MEIPASS)/'payload.zip', root, install, host, config)
        messagebox.showinfo('升级完成', f'{role} v{VERSION} 已就绪，桌面已建立两个店铺入口。\n备份目录：{backup}')
    except Exception as exc:
        messagebox.showerror('升级未完成', str(exc))
        sys.exit(1)


if __name__ == '__main__':
    main()
