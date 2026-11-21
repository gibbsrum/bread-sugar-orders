import json
import tkinter as tk
from tkinter import ttk, messagebox


class BusinessUI:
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
