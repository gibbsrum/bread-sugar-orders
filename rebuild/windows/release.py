import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from rebuild.version import VERSION

ROOT=Path(__file__).resolve().parents[2]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dist', type=Path, default=ROOT/'rebuild-dist')
    parser.add_argument('--report', type=Path, default=ROOT/'rebuild-build/self-test.json')
    args = parser.parse_args()
    if '-' in VERSION:
        parser.error(f'预览版 v{VERSION} 请使用离线测试入口，不生成正式发布包')
    folder = args.dist/'BreadSugarRebuild'
    with (folder/'BreadSugarRebuild.exe').open('rb') as executable:
        if executable.read(2) != b'MZ':
            raise ValueError('Invalid Windows executable')
    report = json.loads(args.report.read_text(encoding='utf-8-sig'))
    if report.get('ok') is not True:raise ValueError('安装包自检未通过')
    files=sorted(p for p in folder.rglob('*') if p.is_file())
    manifest={p.relative_to(folder).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (folder/'files-sha256.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    out=ROOT/'releases';out.mkdir(exist_ok=True)
    archive = out / f'BreadSugarRebuild-LAN-Production-v{VERSION}-Windows-x64.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(ROOT / 'docs' / '局域网版升级.md', '局域网版升级.md')
        z.writestr('VERSION.txt', f'{VERSION}\n')
        z.writestr('BreadSugarRebuild/lan-production.mode', 'production\n')
        for shop, argument in [('店铺一', ''), ('店铺二', ' --shop juanjuan')]:
            z.writestr('BreadSugarRebuild/' + shop + '.cmd',
                       '@echo off\r\nstart "" "%~dp0BreadSugarRebuild.exe"' + argument + '\r\n')
        for path in sorted(folder.rglob('*')):
            if path.is_file():
                z.write(path, Path(folder.name) / path.relative_to(folder))
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError(f'Invalid release ZIP: {archive.name}')
    archive.with_suffix('.zip.sha256').write_text(
        hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name + '\n',
        encoding='ascii',
    )
    print(archive)

if __name__=='__main__':main()
