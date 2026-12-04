from pathlib import Path
from rebuild.version import VERSION
from rebuild.windows.release import ROOT
import hashlib
import shutil
import subprocess
import sys


def main():
    work = ROOT / f'rebuild-build-v{VERSION}' / 'installer'
    work.mkdir(parents=True, exist_ok=True)
    release = ROOT / 'releases'
    shutil.copyfile(release / f'BreadSugarRebuild-LAN-Production-v{VERSION}-Windows-x64.zip', work / 'payload.zip')
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onefile', '--windowed',
                    '--name', '订单系统升级器', '--icon', str(ROOT/'rebuild/windows/bread.ico'),
                    '--paths', str(ROOT), '--distpath', str(release), '--workpath', str(work),
                    '--specpath', str(work), '--add-data', str(work/'payload.zip')+';.',
                    str(ROOT/'rebuild/windows/upgrader.py')], check=True)
    exe = release / '订单系统升级器.exe'
    exe.with_suffix('.exe.sha256').write_text(hashlib.sha256(exe.read_bytes()).hexdigest()+'  '+exe.name+'\n', encoding='utf8')


if __name__ == '__main__':
    main()
