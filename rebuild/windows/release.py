import hashlib
import json
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]

def main():
    folder=ROOT/'rebuild-dist/BreadSugarRebuild'
    for name in ('BreadSugarRebuild.exe','BreadSugarReceipt.exe'):
        path=folder/name
        if path.read_bytes()[:2]!=b'MZ':raise ValueError('缺少 Windows EXE: '+name)
    report=json.loads((ROOT/'rebuild-build/self-test.json').read_text(encoding='utf-8-sig'))
    if report.get('ok') is not True:raise ValueError('安装包自检未通过')
    files=sorted(p for p in folder.rglob('*') if p.is_file())
    manifest={p.relative_to(folder).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (folder/'files-sha256.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    out=ROOT/'releases';out.mkdir(exist_ok=True)
    archive=out/'BreadSugarRebuild-1.5-test-windows-x64.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob('*')):
            if p.is_file():z.write(p,Path(folder.name)/p.relative_to(folder))
    archive.with_suffix('.zip.sha256').write_text(hashlib.sha256(archive.read_bytes()).hexdigest()+'  '+archive.name+'\n')
    print(archive)

if __name__=='__main__':main()
