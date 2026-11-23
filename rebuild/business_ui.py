import json
import tkinter as tk
from tkinter import ttk, messagebox
from .time_display import display_time
from .sync_ui import show_centered_modal
from .text_fields import single_line


class BusinessUI:
    def show_recent_shipments(self):
        window = tk.Toplevel(self)
        window.withdraw()
        window.title('最近发货')
        window.transient(self)
        window.geometry('940x620')
        window.minsize(720, 460)
        panel = ttk.Frame(window, style='Card.TFrame', padding=16)
        panel.pack(fill=tk.BOTH, expand=True)
        header = ttk.Frame(panel, style='Card.TFrame')
        header.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(header, text='最近发货 · 最近 50 个批次', style='Title.TLabel',
                  font=self.title_font).pack(side=tk.LEFT)

        def table(columns, height):
            frame = ttk.Frame(panel, style='Card.TFrame')
            frame.pack(fill=tk.BOTH, expand=True)
            view = ttk.Treeview(frame, columns=[key for key, _, _ in columns],
                                show='headings', height=height, selectmode='browse')
            scroll = ttk.Scrollbar(frame, command=view.yview)
            scroll.pack(side=tk.RIGHT, fill=tk.Y)
            view.configure(yscrollcommand=scroll.set)
            view.pack(fill=tk.BOTH, expand=True)
            for key, title, width in columns:
                view.heading(key, text=title)
                view.column(key, width=width, minwidth=55)
            self.show_clipped_table_values(view)
            return view

        batches = table((('customer', '客户', 230), ('count', '件数', 68),
                         ('amount', '商品总额', 120), ('time', '发货时间', 180),
                         ('batch', '批次', 80)), 7)
        detail_title = ttk.Label(panel, text='选择一条批次查看商品明细', padding=(0, 9))
        detail_title.pack(anchor='w')
        details = table((('buyer', '下单客户', 190), ('product', '商品名称', 280),
                         ('price', '成交单价', 100), ('order', '流水号', 70)), 7)
        batch_details = {}

        def select(event=None):
            details.delete(*details.get_children())
            chosen = batches.selection()
            if not chosen:
                detail_title.config(text='暂无可查看的发货明细')
                return
            customer, batch, lines = batch_details[chosen[0]]
            detail_title.config(text=f'{customer} · 批次 {batch} · 商品明细')
            for order, buyer, name, product, cents in lines:
                details.insert('', 'end', values=(f'[{buyer}] {single_line(name)}', single_line(product), f'¥{cents/100:,.2f}', order))

        def refresh():
            batches.delete(*batches.get_children())
            batch_details.clear()
            for master, customer, batch, stamp, lines in self.db.recent_shipments():
                label = f'[{master}] {single_line(customer)}'
                amount = sum(line[-1] for line in lines)
                item = batches.insert('', 'end', values=(
                    label, len(lines), f'¥{amount/100:,.2f}', display_time(stamp, '无历史记录'), batch))
                batch_details[item] = label, batch, lines
            if batch_details:
                batches.selection_set(next(iter(batch_details)))
            select()

        batches.bind('<<TreeviewSelect>>', select)
        ttk.Button(header, text='刷新', command=refresh).pack(side=tk.RIGHT)
        refresh()
        show_centered_modal(window, self, modal=False)

    def do_checkout_selected(self):
        ids=[self.tree_checkout.item(item,'values')[1] for item in self.tree_checkout.get_children() if self.tree_checkout.item(item,'values')[0]=='☑']
        try:
            self.db.resolve_group(self.search_entry.get())
            if not ids:raise ValueError('请先勾选需要发货的商品')
            if not messagebox.askyesno('部分发货',f'将勾选的 {len(ids)} 件商品发货？未勾选商品保留。',parent=self):return
            batch,count=self.db.ship(self.search_entry.get(),ids)
            self.load_checkout_data()
            messagebox.showinfo('发货成功',f'已发货 {count} 件，批次 {batch}',parent=self)
        except ValueError as exc:messagebox.showwarning('未发货',str(exc),parent=self)

    def do_checkout(self):
        try:
            master=self.db.resolve_group(self.search_entry.get())
            with self.db.get_conn() as conn:
                count=conn.execute('SELECT COUNT(*) FROM orders o JOIN buyers b ON b.buyer_id=o.buyer_id WHERE b.master_id=? AND o.batch_num=0',(master,)).fetchone()[0]
            if not count:raise ValueError('该客户没有未发货商品')
            if not messagebox.askyesno('全单发货',f'将该客户所有未发货的 {count} 件商品发货？\n包含关联账号，不受当前商品筛选或蓝色选中行影响。',parent=self):return
            batch,actual=self.db.ship(master)
            self.load_checkout_data()
            messagebox.showinfo('发货成功',f'已发货 {actual} 件，批次 {batch}',parent=self)
        except ValueError as exc:messagebox.showwarning('未发货',str(exc),parent=self)

    def undo_checkout_batch(self):
        try:
            status=self.batch_cbox.get()
            if not status.startswith('批次 '):raise ValueError('请先选择一个具体发货批次')
            batch=int(status.split()[-1])
            selected=self.db.batch_rows(self.search_entry.get(),batch)
            if not selected:raise ValueError('该批次没有商品')
            if not messagebox.askyesno('撤销完整批次',f'将批次 {batch} 的全部 {len(selected)} 件商品退回未发货？\n此操作不受当前商品筛选影响。',parent=self):return
            self.db.unship(self.search_entry.get(),batch)
            self.batch_cbox.set('未发货');self.load_checkout_data()
        except ValueError as exc:messagebox.showwarning('未撤销',str(exc),parent=self)

    def delete_selected_order(self):
        ids=[self.tree_checkout.item(item,'values')[1] for item in self.tree_checkout.selection()]
        if not ids:
            messagebox.showwarning('请选择明细','可按住Ctrl选择多条明细',parent=self);return
        if not messagebox.askyesno('移除选中明细',f'从当前账单移除 {len(ids)} 条未发货明细？\n保留移除记录，可以通过“恢复移除”找回。',parent=self):return
        try:self.db.remove_orders(ids)
        except ValueError as exc:
            messagebox.showwarning('未移除',str(exc),parent=self);return
        removed={int(value) for value in ids}
        self.undo_stack[:]=[value for value in self.undo_stack if value not in removed]
        self.pending_second=None
        self.last_entry_pair=None
        self.load_checkout_data()

    def restore_removed_dialog(self):
        dialog=tk.Toplevel(self);dialog.title('恢复移除的明细');dialog.transient(self);dialog.grab_set()
        dialog.geometry('820x430')
        tree=ttk.Treeview(dialog,columns=('event','buyer','product','price','time'),show='headings')
        for col,label in [('event','移除记录'),('buyer','客户编号'),('product','商品名称'),('price','成交价'),('time','移除时间')]:tree.heading(col,text=label)
        tree.pack(fill=tk.BOTH,expand=True,padx=15,pady=15)
        def refresh():
            tree.delete(*tree.get_children())
            for row in self.db.removed_orders():
                payload=json.loads(row['payload'])
                tree.insert('',tk.END,values=(row['id'],payload['buyer_id'],payload['prod_name'],f"{payload['price_cents']/100:.2f}",row['recorded_at']))
        def restore():
            selected=tree.selection()
            if not selected:return
            try:self.db.restore_removed(int(tree.item(selected[0],'values')[0]))
            except Exception as exc:
                messagebox.showerror('恢复失败',str(exc),parent=dialog);return
            refresh();self.load_checkout_data()
        ttk.Button(dialog,text='恢复选中明细',command=restore,style='Primary.TButton').pack(pady=10)
        refresh()
