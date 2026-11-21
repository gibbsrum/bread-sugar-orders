"""安装包自检只使用临时人工资料，不访问云端、不调用凭据库。"""
import argparse
import json
import subprocess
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
            bill={'state':'issued','created_at':'2026-11-20T00:00:00+08:00','snapshot':{'label':'人工测试客户','items':[{'product_code':'TESTA1','product_name':'完整名称测试','unit_price_cents':820,'quantity':1}],'total_cents':820,'starting_cents':0}}
            request=folder/'request.json';request.write_text(json.dumps(bill,ensure_ascii=False),encoding='utf-8')
            command=[str(Path(sys.executable).with_name('BreadSugarReceipt.exe'))] if getattr(sys,'frozen',False) else [sys.executable,'-m','rebuild.receipt_worker']
            options={'creationflags':0x08000000} if sys.platform=='win32' else {}
            subprocess.run(command+['--request',str(request),'--out',str(folder)],check=True,timeout=60,**options)
            assert (folder/'page-1.png').stat().st_size>1000
            assert (folder/'page-1.bmp').stat().st_size>1000
            report['checks'].append('separate receipt executable PNG and BMP')
        report['ok']=True
    except Exception as exc:
        report['error']=str(exc)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    raise SystemExit(0 if report['ok'] else 1)

if __name__=='__main__':main()
