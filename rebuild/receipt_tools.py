import json
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from .core import cents


class ReceiptTools:
    def receipt_bill(self):
        data = self._aggregate_receipt_data()
        if not data:
            raise ValueError('当前没有可导出的商品')
        if not self.search_entry.get().strip():
            raise ValueError('请先选择具体客户，再生成对账单')
        codes = {str(self.tree_checkout.item(i, 'values')[2]) for i in self.tree_checkout.get_children()}
        masters = {self.db.get_buyer(code)[2] for code in codes}
        if len(masters) != 1:
            raise ValueError('列表包含不同客户，不能合并发送对账单')
        name, prepay, total, due, stamp, items = data
        name=self.db.get_buyer(next(iter(masters)))[1]
        rows = [{'product_code': str(index), 'product_name': product, 'unit_price_cents': cents(str(details['price'])), 'quantity': details['qty']}
                for index, ((product, _), details) in enumerate(items.items())]
        total_cents = sum(row['unit_price_cents']*row['quantity'] for row in rows)
        return {'state': 'issued', 'created_at': stamp, 'snapshot': {'label': name, 'items': rows, 'total_cents': total_cents, 'starting_cents': cents(str(prepay))}}

    def preview_receipt_images(self):
        try: bill = self.receipt_bill()
        except ValueError as exc:
            messagebox.showwarning('无法生成对账单', str(exc), parent=self); return
        temporary = tempfile.TemporaryDirectory(prefix='bread-sugar-receipt-')
        folder = Path(temporary.name)
        (folder/'request.json').write_text(json.dumps(bill, ensure_ascii=False), encoding='utf-8')
        progress = tk.Toplevel(self); progress.title('生成图片')
        progress.transient(self); progress.grab_set()
        progress.protocol('WM_DELETE_WINDOW', self.bell)
        ttk.Label(progress, text='正在排版完整商品名称…', padding=25).pack()
        result = queue.Queue()
        def render():
            try:
                options = {'creationflags': 0x08000000} if sys.platform == 'win32' else {}
                command = [str(Path(sys.executable).with_name('BreadSugarReceipt.exe'))] if getattr(sys, 'frozen', False) else [sys.executable, '-m', 'rebuild.receipt_worker']
                subprocess.run(command+['--request', str(folder/'request.json'), '--out', str(folder)],
                    check=True, capture_output=True, timeout=45, **options)
                result.put((True, None))
            except Exception:
                result.put((False, '图片生成失败，请检查绘图依赖；当前订单未修改'))
        threading.Thread(target=render, daemon=True).start()
        def poll():
            try: success, value = result.get_nowait()
            except queue.Empty:
                self.after(50, poll); return
            progress.destroy()
            if not success:
                temporary.cleanup(); messagebox.showerror('生成失败', value, parent=self); return
            self.show_receipt_images(folder, temporary)
        self.after(50, poll)

    def show_receipt_images(self, folder, temporary):
        preview = tk.Toplevel(self); preview.title('图片对账单')
        preview.geometry('720x780'); preview.transient(self); preview.grab_set()
        bar = ttk.Frame(preview, padding=10); bar.pack(fill=tk.X)
        status = ttk.Label(bar); status.pack(side=tk.LEFT)
        frame = ttk.Frame(preview); frame.pack(fill=tk.BOTH, expand=True)
        canvas = tk.Canvas(frame, bg='#F3F0EA', highlightthickness=0)
        scroll = ttk.Scrollbar(frame, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y); canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        png = folder/'page-1.png'
        bmp = folder/'page-1.bmp'
        photo = tk.PhotoImage(file=str(png)).subsample(2, 2)
        canvas.photo = photo
        canvas.create_image(24, 12, anchor='nw', image=photo)
        canvas.configure(scrollregion=(0, 0, photo.width()+48, photo.height()+24))
        status.config(text='完整长图 · 可滚动查看')

        def copy():
            from .image_clipboard import copy_image
            try:
                copy_image(png, bmp)
                status.config(text='长图已复制，可直接粘贴发送')
            except Exception as exc:
                messagebox.showerror('复制失败', str(exc), parent=preview)
        def save():
            destination = filedialog.asksaveasfilename(title='保存对账单长图', initialfile='购物对账单.png', defaultextension='.png', filetypes=[('PNG', '*.png')], parent=preview)
            if not destination: return
            try:
                shutil.copy2(png, destination)
                status.config(text='长图已保存')
            except OSError as exc:
                messagebox.showerror('保存失败', str(exc), parent=preview)
        bottom = ttk.Frame(preview, padding=12); bottom.pack(fill=tk.X)
        ttk.Button(bottom, text='复制长图', command=copy, style='Primary.TButton').pack(side=tk.LEFT, padx=5)
        ttk.Button(bottom, text='保存长图', command=save).pack(side=tk.LEFT, padx=5)
        ttk.Button(bottom, text='网页预览', command=self.preview_receipt_html).pack(side=tk.LEFT, padx=5)
        def close(): preview.destroy(); temporary.cleanup()
        ttk.Button(bottom, text='关闭', command=close).pack(side=tk.RIGHT)
        preview.protocol('WM_DELETE_WINDOW', close)
