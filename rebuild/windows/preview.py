"""每次复制只读种子，Windows 源码/EXE 预览都不接触正式档案。"""
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from contextlib import closing

ROOT=Path(__file__).resolve().parents[2]

def main():
    seed=ROOT/'data/rebuild-simulation-20261120/simulation.db'
    folder=Path(tempfile.mkdtemp(prefix='BreadSugar-Rebuild-Preview-'))
    with closing(sqlite3.connect(seed.resolve().as_uri()+'?mode=ro',uri=True)) as source,closing(sqlite3.connect(folder/'preview.db')) as target:
        source.backup(target)
    exe=ROOT/'rebuild-dist/BreadSugarRebuild/BreadSugarRebuild.exe'
    command=[str(exe)] if exe.exists() else [sys.executable,'-m','rebuild']
    print('本地模拟预览，不连接云端。数据目录：',folder)
    subprocess.run(command+['--local-demo','--db',str(folder/'preview.db')],cwd=ROOT,check=True)

if __name__=='__main__':main()
