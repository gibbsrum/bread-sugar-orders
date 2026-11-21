"""只打包重构源码、必要文档与用户授权的本地模拟库；不包含凭据。"""
import hashlib
import json
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DOCS=['旧系统体验清单与重构基线.md','重构第一阶段验收.md','重构第二阶段验收.md','重构第三阶段验收.md','重构第四阶段验收.md','重构第五阶段验收.md','重构Windows接续操作.md']

def main():
    output=ROOT/'releases';output.mkdir(exist_ok=True)
    target=output/'BreadSugar-Rebuild-Windows-BuildKit-1.5-test.zip'
    sources=[p for p in (ROOT/'rebuild').rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.py','.ps1','.cmd','.spec','.txt','.md') and 'tools' not in p.relative_to(ROOT/'rebuild').parts]
    sources += [ROOT/'docs'/name for name in DOCS]
    sources += [Path(__file__).resolve()]
    with tempfile.TemporaryDirectory() as temp:
        snapshot=Path(temp)/'simulation.db'
        original=ROOT/'data/rebuild-simulation-20261120/simulation.db'
        with closing(sqlite3.connect(original.as_uri()+'?mode=ro',uri=True)) as source,closing(sqlite3.connect(snapshot)) as dest:source.backup(dest)
        entries={p.relative_to(ROOT).as_posix():p.read_bytes() for p in sources}
        entries['data/rebuild-simulation-20261120/simulation.db']=snapshot.read_bytes()
        manifest={name:hashlib.sha256(content).hexdigest() for name,content in sorted(entries.items())}
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as archive:
            for name,content in entries.items():archive.writestr(name,content)
            archive.writestr('kit-sha256.json',json.dumps(manifest,indent=2))
        with zipfile.ZipFile(target) as archive:
            assert archive.testzip() is None
            for name,digest in manifest.items():assert hashlib.sha256(archive.read(name)).hexdigest()==digest
    target.with_suffix('.zip.sha256').write_text(hashlib.sha256(target.read_bytes()).hexdigest()+'  '+target.name+'\n')
    print(target)
    print('Verified files:',len(manifest))

if __name__=='__main__':main()
