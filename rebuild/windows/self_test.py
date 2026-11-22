"""安装包自检只使用临时人工资料，不访问云端、不调用凭据库。"""
import argparse
import json
import sys
import tempfile
from pathlib import Path


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    report={'ok':False,'checks':[]}
    try:
        import tkinter as tk
        app=tk.Tk()
        try:
            app.withdraw()
            app.iconbitmap(default=str(Path(__file__).with_name('bread.ico')))
            app.update()
        finally:
            app.destroy()
        report['checks'].append('Tk window and bread icon')
        import certifi
        assert Path(certifi.where()).is_file()
        import keyring.backends.Windows
        from rebuild.speech import Speech
        assert Path(sys.modules[Speech.__module__].__file__).with_name('voice.ps1').is_file()
        report['checks'].append('TLS, credential backend, speech resource')
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            from rebuild.core import DatabaseManager
            from rebuild.backup import create_bundle,verify_bundle
            db=DatabaseManager(folder/'orders.db')
            db.save_product('TESTA1','人工测试商品','12.35');db.save_buyer('001','人工测试客户')
            db.add_order('001','TESTA1',820,'测试折扣')
            verify_bundle(create_bundle(db,folder/'backups'))
            report['checks'].append('database and readable backup')
        report['ok']=True
    except Exception as exc:
        report['error']=str(exc)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    raise SystemExit(0 if report['ok'] else 1)

if __name__=='__main__':main()
