"""本机运行日志，只保存操作类别、结果与汇总数字。"""
import sqlite3
import tkinter as tk
from contextlib import closing
from datetime import datetime, timedelta
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

from .time_display import BEIJING


class RuntimeLog:
    def __init__(self, path):
        self.path = path
        self.error = ''

    def write(self, action, success=True, summary=''):
        now = datetime.now(BEIJING)
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS events (time TEXT, action TEXT, success INTEGER, summary TEXT)')
                db.execute('CREATE INDEX IF NOT EXISTS events_time ON events(time)')
                db.execute('DELETE FROM events WHERE time < ?', ((now - timedelta(days=30)).isoformat(),))
                db.execute('INSERT INTO events VALUES (?,?,?,?)', (now.isoformat(timespec='seconds'), action, success, summary))
            self.error = ''
        except (OSError, sqlite3.Error):
            self.error = '运行日志写入失败'

    def entries(self, day='', failed=False):
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute('''SELECT time,action,success,summary FROM events
                WHERE time>=? AND (?='' OR substr(time,1,10)=?) AND (?=0 OR success=0)
                ORDER BY time DESC,rowid DESC''',
                ((datetime.now(BEIJING)-timedelta(days=30)).isoformat(), day, day, failed)).fetchall()


def show_runtime_log(app):
    window = tk.Toplevel(app)
    window.title('运行日志')
    window.geometry('720x480')
    window.transient(app)
    bar = ttk.Frame(window, padding=10)
    bar.pack(fill=tk.X)
    ttk.Label(bar, text='日期（YYYY-MM-DD，可留空）').pack(side=tk.LEFT)
    date = ttk.Entry(bar, width=12)
    date.pack(side=tk.LEFT, padx=5)
    failures = tk.BooleanVar()
    panel = ttk.Frame(window, padding=(10, 0, 10, 10))
    panel.pack(fill=tk.BOTH, expand=True)
    scroll = ttk.Scrollbar(panel)
    scroll.pack(side=tk.RIGHT, fill=tk.Y)
    output = tk.Text(panel, wrap=tk.WORD, yscrollcommand=scroll.set, state=tk.DISABLED)
    output.pack(fill=tk.BOTH, expand=True)
    scroll.config(command=output.yview)

    def refresh():
        try:
            day = date.get().strip()
            if day:
                day = datetime.strptime(day, '%Y-%m-%d').date().isoformat()
            rows = app.runtime_log.entries(day, failures.get())
        except (ValueError, sqlite3.Error) as exc:
            messagebox.showerror('无法读取日志', str(exc), parent=window)
            return
        output.config(state=tk.NORMAL)
        output.delete('1.0', tk.END)
        output.insert('1.0', '\n'.join(
            f'{stamp[:19].replace("T", " ")}  {action}  {"成功" if ok else "失败"}  {summary}'
            for stamp, action, ok, summary in rows
        ) or (app.runtime_log.error or '没有符合条件的日志'))
        output.config(state=tk.DISABLED)

    def export():
        path = filedialog.asksaveasfilename(parent=window, defaultextension='.txt', initialfile='运行日志.txt')
        if path:
            try:
                Path(path).write_text(output.get('1.0', 'end-1c'), encoding='utf-8')
            except OSError as exc:
                messagebox.showerror('导出失败', str(exc), parent=window)

    ttk.Checkbutton(bar, text='只看失败', variable=failures, command=refresh).pack(side=tk.LEFT, padx=5)
    ttk.Button(bar, text='筛选', command=refresh).pack(side=tk.LEFT)
    ttk.Button(bar, text='导出当前日志', command=export).pack(side=tk.RIGHT)
    date.bind('<Return>', lambda event: refresh())
    refresh()
