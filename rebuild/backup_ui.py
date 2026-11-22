import queue
import threading
from .time_display import display_time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
import webbrowser
from .backup import verify_bundle
from .sync_ui import show_centered_modal


class BackupUI:
    def backup_tick(self):
        if self._backup_job:
            try:self.after_cancel(self._backup_job)
            except tk.TclError:pass
        if not self.sync_ui.busy and self.backup_service.due():
            def worker():
                try:self.backup_service.create('自动')
                except Exception:pass  # Error remains visible in the persistent header.
            threading.Thread(target=worker,daemon=True).start()
        self._backup_job=self.after(60000,self.backup_tick)

    def backup_panel(self):
        dialog=tk.Toplevel(self);dialog.withdraw();dialog.title('本地备份')
        dialog.transient(self)
        body=ttk.Frame(dialog,padding=20);body.pack(fill=tk.BOTH,expand=True)
        ttk.Label(body,text='自动保存，每份均可离线打开查看',font=self.title_font).pack(anchor='w')
        ttk.Label(body,text='打开系统时补做过期备份；运行中每6小时备份；正常退出前备份。\n不依赖云端，不会触发运行期间的云同步。',wraplength=600).pack(anchor='w',pady=12)
        summary=ttk.Label(body,wraplength=600);summary.pack(anchor='w',pady=8)
        def refresh():
            state=self.backup_service.state
            summary.config(text=f"目录：{state['directory']}\n最近成功：{display_time(state['last_success'], '尚未备份')}\n{('异常：'+state['error']) if state['error'] else '旧备份不会自动清理'}")
        def choose():
            if self.backup_service.busy:
                messagebox.showwarning('正在备份','请等待本次备份完成后再更换目录',parent=dialog);return
            target=filedialog.askdirectory(title='选择本地备份目录（可选外置硬盘）',parent=dialog)
            if target:
                old=dict(self.backup_service.state)
                try:
                    self.backup_service.state.update(directory=str(Path(target).resolve()),last_success=None)
                    self.backup_service.save()
                except OSError as exc:
                    self.backup_service.state=old;messagebox.showerror('设置失败',str(exc),parent=dialog)
                refresh()
        def work(operation):
            if self.backup_service.busy:
                messagebox.showwarning('正在备份','请等待当前备份完成',parent=dialog);return
            progress=tk.Toplevel(dialog);progress.withdraw();progress.title('备份校验中');progress.transient(dialog)
            progress.protocol('WM_DELETE_WINDOW',self.bell)
            ttk.Label(progress,text='正在生成或校验备份，请等待…',padding=25).pack()
            show_centered_modal(progress, dialog)
            result=queue.Queue()
            def worker():
                try:
                    if operation=='create':
                        self.backup_service.create('手动')
                        result.put((True, None))
                    else:
                        path=self.backup_service.state['last_bundle']
                        if not path:raise ValueError('尚无成功备份')
                        verify_bundle(path)
                        result.put((True, Path(path) / '打开查看.html'))
                except Exception as exc:result.put((False,str(exc)))
            threading.Thread(target=worker,daemon=True).start()
            def poll():
                try:ok,value=result.get_nowait()
                except queue.Empty:dialog.after(50,poll);return
                progress.destroy();dialog.grab_set();refresh()
                if not ok:
                    messagebox.showerror('备份异常',value+'\n已有备份未覆盖。',parent=dialog)
                elif operation == 'open':
                    try:
                        if not webbrowser.open(value.resolve().as_uri()):
                            raise RuntimeError('无法启动默认浏览器')
                    except (OSError, RuntimeError, webbrowser.Error) as exc:
                        messagebox.showerror('无法打开备份', str(exc), parent=dialog)
                else:
                    messagebox.showinfo('完成','备份已生成并验证，可打开离线查看。' if operation=='create' else '文件校验、数据库完整性、数量和金额一致。',parent=dialog)
            dialog.after(50,poll)
        def open_latest():
            if not self.backup_service.state['last_bundle']:
                messagebox.showwarning('尚无备份','请先完成一次备份',parent=dialog);return
            work('open')
        actions=ttk.Frame(body);actions.pack(fill=tk.X,pady=16)
        ttk.Button(actions,text='立即备份',command=lambda:work('create'),style='Primary.TButton').pack(side=tk.LEFT,padx=4)
        ttk.Button(actions,text='打开最近备份',command=open_latest).pack(side=tk.LEFT,padx=4)
        ttk.Button(actions,text='验证最近备份',command=lambda:work('verify')).pack(side=tk.LEFT,padx=4)
        ttk.Button(actions,text='更换目录',command=choose).pack(side=tk.LEFT,padx=4)
        ttk.Button(body,text='关闭',command=dialog.destroy).pack(anchor='e')
        refresh()
        show_centered_modal(dialog, self)
