import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox


LAN_READ_ONLY = '另一台电脑持有录单权 · 当前只读'


def show_centered_modal(dialog, parent, *, modal=True):
    parent.update_idletasks()
    dialog.update_idletasks()
    width = dialog.winfo_reqwidth()
    height = dialog.winfo_reqheight()
    x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
    dialog.geometry(f'{width}x{height}+{x}+{y}')
    dialog.deiconify()
    dialog.lift()
    if modal:
        dialog.grab_set()


class SyncUI:
    def __init__(self, app, connection):
        self.app, self.connection = app, connection
        from .lan_client import LanConnection
        self.lan = isinstance(connection, LanConnection)
        self.busy = False
        self.progress = None
        self.last_error = ''

    def start(self, context):
        if self.busy:
            return
        self.busy = True
        self.app.set_editing(False)
        self.progress = tk.Toplevel(self.app)
        self.progress.withdraw()
        self.progress.title(context+'同步中')
        self.progress.transient(self.app)
        self.progress.protocol('WM_DELETE_WINDOW', self.app.bell)
        progress_text = ttk.Label(self.progress, text='正在寻找主机…' if self.lan else '正在校验并同步数据…', padding=28)
        progress_text.pack()
        show_centered_modal(self.progress, self.app)
        result = queue.Queue()
        def worker():
            try:
                if context=='退出':
                    try:self.app.backup_service.create('退出')
                    except Exception as exc:raise RuntimeError('退出前本地备份失败：'+str(exc)) from None
                if self.lan:
                    state = self.connection.run(self.app.db, context)
                elif self.app.local_demo and context=='退出':state=self.app.db.sync_status()
                else:
                    if not self.connection:raise RuntimeError('尚未配置Cloudflare连接')
                    state = self.connection.synchronizer(self.app.db).run()
                result.put((True, state))
            except Exception as exc:
                result.put((False, str(exc)))
        threading.Thread(target=worker, daemon=True).start()
        def finished():
            if self.lan:
                progress_text.configure(text=self.connection.status)
            try:
                success, result_value = result.get_nowait()
            except queue.Empty:
                self.app.after(50, finished)
                return
            deliver(success, result_value)
        def deliver(success, result_value):
            result = result_value
            self.app.runtime_log.write(f'{context}同步', success,
                                       '离线预览，仅本地处理' if self.app.local_demo else '')
            self.busy = False
            self.progress.destroy()
            self.progress = None
            if success:
                writable = not self.lan or result is True
                self.app.sync_gate.ready = writable
                self.app.sync_gate.error = '' if writable else LAN_READ_ONLY
                self.app.load_products()
                self.app.load_buyers()
                self.app.load_checkout_data()
                # A context pair belongs to pre-download state and must not survive replacement.
                self.app.cancel_pair(announce=False)
                self.app.undo_stack.clear()
                self.app.last_entry_pair = None
                if context == '退出':
                    self.app.destroy()
                else:
                    self.app.set_editing(writable)
                    self.app.scan_entry.focus_set()
                    if not self.app.local_demo:self.app.backup_tick()
                    if context == "启动":
                        self.app.show_shipping_reminder()
            else:
                self.last_error = result
                self.app.sync_gate.ready = False
                self.app.sync_gate.error = result
                self.failure(context, result)
        self.app.after(50, finished)

    def failure(self, context, error):
        self.app.set_editing(False)
        alert = tk.Toplevel(self.app)
        alert.withdraw()
        alert.title('⚠ '+context+'同步异常 · 必须处理')
        alert.configure(bg='#FEE4E2')
        alert.transient(self.app)
        tk.Label(alert, text='数据同步未完成', bg='#FEE4E2', fg='#B42318', font=(self.app.font_family, 20, 'bold')).pack(pady=16)
        tk.Label(alert, text=str(error)+'\n\n本地数据已保留。另一台电脑可能没有这些修改。\n在确认同步成功前，请勿切换到另一台电脑编辑。', bg='#FEE4E2', fg='#7A271A', wraplength=570, justify='left').pack(padx=20)
        buttons = ttk.Frame(alert)
        buttons.pack(fill=tk.X, padx=20, pady=20)
        def retry():
            alert.destroy()
            self.start(context)
        ttk.Button(buttons, text='重试同步', command=retry).pack(side=tk.LEFT, padx=4)
        if self.connection and not self.lan:
            ttk.Button(buttons, text='设备授权', command=lambda: self.authorize(alert, retry)).pack(side=tk.LEFT, padx=4)
        if context == '启动':
            ttk.Button(buttons, text='退出系统', command=self.app.destroy).pack(side=tk.RIGHT)
            alert.protocol('WM_DELETE_WINDOW', self.app.destroy)
        else:
            def back():
                alert.destroy()
                # Explicit return permits same-machine work; red warning remains until success.
                if not self.lan:
                    self.app.set_editing(True)
            ttk.Button(buttons, text='返回只读查看' if self.lan else '返回本机继续处理',
                       command=back).pack(side=tk.LEFT, padx=4)
            alert.protocol('WM_DELETE_WINDOW', back)
            if context == '退出':
                def leave():
                    if messagebox.askyesno('确认保留未同步数据后退出', '尚未上传成功！\n本地修改保留，下一次启动会重试。\n请勿立即切换另一台电脑编辑。\n\n仍然退出？', default='no', parent=alert):
                        self.app.destroy()
                ttk.Button(buttons, text='保留未同步数据后退出', command=leave).pack(side=tk.RIGHT)
        show_centered_modal(alert, self.app)

    def authorize(self, parent, on_success):
        dialog = tk.Toplevel(parent)
        dialog.withdraw()
        dialog.title('设备授权')
        dialog.transient(parent)
        ttk.Label(dialog, text=self.connection.base, padding=8).pack()
        ttk.Label(dialog, text='设备编号（交给管理员生成授权码）').pack()
        device = ttk.Entry(dialog, width=58)
        device.insert(0, self.connection.device)
        device.config(state='readonly')
        device.pack(padx=15, pady=5)
        def copy():
            self.app.clipboard_clear(); self.app.clipboard_append(self.connection.device)
        ttk.Button(dialog, text='复制设备编号', command=copy).pack()
        code = ttk.Entry(dialog, show='*', width=58)
        code.pack(padx=15, pady=10)
        status = ttk.Label(dialog, text='输入十分钟授权码；凭据仅存系统凭据库', wraplength=460)
        status.pack(padx=15, pady=5)
        controls = ttk.Frame(dialog); controls.pack(pady=10)
        pending = False
        rejected = False
        def run(action):
            nonlocal pending
            if pending:
                return
            pending = True
            for child in controls.winfo_children(): child.config(state='disabled')
            result = queue.Queue()
            def work():
                try:
                    session = self.connection.session()
                    if action != 'retry': session.begin(action, entered)
                    session.retry(lambda status, response: result.put((status in (200, 201), response)))
                except Exception as exc:
                    result.put((False, {'error': {'message': str(exc)}, 'status': getattr(exc, 'status', 0)}))
            entered = code.get().strip()  # Never access Tk controls from worker thread.
            threading.Thread(target=work, daemon=True).start()
            def poll():
                nonlocal pending, rejected
                try: ok, response = result.get_nowait()
                except queue.Empty:
                    dialog.after(50, poll); return
                pending = False
                for child in controls.winfo_children(): child.config(state='normal')
                if ok:
                    dialog.destroy(); on_success()
                else:
                    status.config(text=response.get('error', {}).get('message', '授权失败'))
                    rejected = response.get('status') in (400, 401, 403, 409, 422)
                discard.config(state='normal' if rejected else 'disabled')
            dialog.after(50, poll)
        ttk.Button(controls, text='激活设备', command=lambda: run('activate')).pack(side=tk.LEFT, padx=5)
        ttk.Button(controls, text='重试未确认授权', command=lambda: run('retry')).pack(side=tk.LEFT, padx=5)
        ttk.Button(controls, text='续期授权', command=lambda: run('renew')).pack(side=tk.LEFT, padx=5)
        def discard_rejected():
            nonlocal rejected
            if pending or not rejected:
                return
            if messagebox.askyesno('清除已拒绝的授权请求', '仅清除这次被服务端拒绝的授权请求，保留原有效凭据。是否继续？', default='no', parent=dialog):
                self.connection.session().discard_rejected()
                rejected = False
                discard.config(state='disabled')
                status.config(text='已清除被拒绝的请求，可重新输入正确授权码')
        discard = ttk.Button(controls, text='清除被拒绝的请求', command=discard_rejected, state='disabled')
        discard.pack(side=tk.LEFT, padx=5)
        dialog.protocol('WM_DELETE_WINDOW', lambda: None if pending else (dialog.destroy(), parent.grab_set()))
        show_centered_modal(dialog, parent)
