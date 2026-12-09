"""高频录入交互：可见可改快捷键、折扣、独立重复确认、撤销。"""
import tkinter as tk
from tkinter import ttk, messagebox
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from .core import cents
from .preferences import LABELS, validate_keys


class ScanTools:
    def configure_actions(self):
        self._key_bindings = []
        actions = {'mode': self.toggle_mode, 'discount': self.discount_dialog, 'confirm': self.confirm_second,
                   'cancel': self.cancel_pair, 'undo': self.undo_recent, 'voice': self.toggle_voice}
        for action, key in self.preferences.value['keys'].items():
            sequence = '<'+key+'>'
            self.bind(sequence, lambda event, command=actions[action]: self.dispatch_action(command))
            self._key_bindings.append(sequence)
        self.refresh_shortcuts()

    def dispatch_action(self, command):
        # Shortcuts must not bypass a blocking sync/error/confirmation dialog.
        if self.grab_current() is not None or self.sync_ui.busy or (not self.local_demo and not self.sync_gate.ready and self._disabled_widgets):
            return 'break'
        if self.notebook.select() != str(self.tab_scan):
            return
        command()
        return 'break'

    def refresh_shortcuts(self):
        keys = self.preferences.value['keys']
        for action, control in self.shortcut_controls.items():
            key = keys[action].replace('Control-', 'Ctrl+').replace('Alt-', 'Alt+').replace('Shift-', 'Shift+')
            key = 'Esc' if key == 'Escape' else key
            control.config(text=f'{self.shortcut_labels[action]}（{key}）')

    def toggle_mode(self):
        self.keep_prod_var.set(not self.keep_prod_var.get())
        self.mode_changed()

    def mode_changed(self):
        self.cancel_pair(announce=False)
        label = '连续录入 · 锁定商品' if self.keep_prod_var.get() else '配对录入 · 先商品后客户'
        self.mode_var.set(label)
        self.mode_label.config(foreground='#885A17' if self.keep_prod_var.get() else '#405E57', background='#FFF0CF' if self.keep_prod_var.get() else '#EDF3EF')
        self.speak_text(label)
        self.scan_entry.focus_set()

    def toggle_voice(self):
        self.voice_enabled_var.set(not self.voice_enabled_var.get())
        self.voice_changed()

    def voice_changed(self):
        self.preferences.value['voice_enabled'] = bool(self.voice_enabled_var.get())
        self.preferences.save()
        if self.voice_enabled_var.get():
            self.speak_text('语音已开启')
        else:
            self.speech.stop()

    def cancel_pair(self, announce=True):
        self.current_buyer = None
        self.set_scan_product(None)
        self._logged_product = None
        self.pending_second = None
        self.discount = None
        self.discount_var.set('单品折扣未启用' if self.session_discount is not None else '标准价格')
        self.lbl_sys_msg.config(text='待配对内容已取消' if announce else '')
        if announce: self.speak_text('已取消')
        self.scan_entry.focus_set()

    def session_discount_dialog(self):
        dialog = tk.Toplevel(self)
        dialog.title('全场折扣')
        dialog.transient(self)
        dialog.grab_set()
        ttk.Label(dialog, text='输入折数，例如 8 表示按原价的 80% 成交。关机或退出程序后自动清除。', wraplength=370).pack(padx=18, pady=12)
        entry = ttk.Entry(dialog, width=14)
        entry.pack()
        if self.session_discount is not None:
            entry.insert(0, format(self.session_discount.normalize(), 'f'))
        error = ttk.Label(dialog, foreground='#B42318')
        error.pack(pady=6)

        def apply():
            try:
                self.set_session_discount(entry.get())
            except ValueError as exc:
                error.config(text=str(exc))
                return
            dialog.destroy()
            self.scan_entry.focus_set()

        def clear():
            self.set_session_discount(None)
            dialog.destroy()
            self.scan_entry.focus_set()

        buttons = ttk.Frame(dialog)
        buttons.pack(padx=18, pady=(0, 12))
        ttk.Button(buttons, text='启用全场折扣', command=apply).pack(side=tk.LEFT, padx=4)
        ttk.Button(buttons, text='清除全场折扣', command=clear).pack(side=tk.LEFT, padx=4)
        entry.bind('<Return>', lambda event: apply())
        entry.focus_set()

    def set_session_discount(self, value):
        if value is None:
            self.session_discount = None
            self.session_discount_banner.pack_forget()
        else:
            try:
                rate = Decimal(value.strip())
            except InvalidOperation:
                raise ValueError('请输入大于 0、低于 10 的折数') from None
            if not rate.is_finite() or not 0 < rate < 10 or rate.as_tuple().exponent < -2:
                raise ValueError('请输入大于 0、低于 10 的折数，最多两位小数')
            self.session_discount = rate
            self.discount = None
            self.discount_var.set('单品折扣未启用')
            self.session_discount_banner.config(text=f'全场折扣已开启 · {rate.normalize():f} 折 · 所有新录入按此折扣成交')
            self.session_discount_banner.pack(fill=tk.X, before=self.discount_label)
        if value is None:
            self.discount_var.set('单品折扣未启用' if self.session_discount is not None else '标准价格')
        self.pending_second = None

    def discount_dialog(self):
        if self.session_discount is not None:
            self.lbl_sys_msg.config(text='全场折扣已开启，关闭后可设置单品折扣')
            return
        if not self.current_product:
            self.lbl_sys_msg.config(text='请先扫描需要折扣的商品')
            self.speak_text('请先扫描商品')
            return
        product = self.db.get_product(self.current_product[0])
        self.pending_second = None
        dialog = tk.Toplevel(self)
        dialog.title('快速折扣')
        dialog.transient(self); dialog.grab_set()
        dialog.geometry('480x340')
        ttk.Label(dialog, text=product[1], wraplength=430, font=self.title_font).pack(padx=20, pady=15)
        ttk.Label(dialog, text=f'原价 ¥{product[2]:.2f} · 保留原商品编号 {product[0]}').pack()
        form = ttk.Frame(dialog); form.pack(padx=20, pady=12, fill=tk.X)
        ttk.Label(form, text='折扣价').grid(row=0, column=0, padx=5, pady=6)
        price = ttk.Entry(form); price.grid(row=0, column=1, padx=5)
        price.insert(0, str(self.discount['cents']/100) if self.discount else str(product[2]))
        ttk.Label(form, text='原因').grid(row=1, column=0, padx=5, pady=6)
        reason = ttk.Entry(form); reason.grid(row=1, column=1, padx=5)
        reason.insert(0, self.discount['reason'] if self.discount else '微瑕折扣')
        continuous = tk.BooleanVar(value=bool(self.discount and self.discount['continuous']))
        ttk.Checkbutton(dialog, text='持续用于此商品（不勾选则只用于下一件）', variable=continuous).pack(pady=8)
        error = ttk.Label(dialog, foreground='#B42318'); error.pack()
        def apply():
            try: self.set_discount(product[0], price.get(), reason.get(), continuous.get())
            except ValueError as exc:
                error.config(text=str(exc)); return
            dialog.destroy(); self.scan_entry.focus_set()
        ttk.Button(dialog, text='应用折扣，继续扫码', style='Primary.TButton', command=apply).pack(pady=12)
        price.bind('<Return>', lambda e: apply())
        reason.bind('<Return>', lambda e: apply())
        price.focus_set(); price.selection_range(0, tk.END)

    def set_discount(self, code, price, reason, continuous=False):
        product = self.db.get_product(code)
        value = cents(price)
        if not product or value > cents(product[2]) or not reason.strip() or len(reason.strip()) > 300:
            raise ValueError('折扣价不得高于原价，原因须为1至300字')
        self.discount = {'product': product[0], 'cents': value, 'reason': reason.strip(), 'continuous': bool(continuous)}
        self.pending_second = None
        self.discount_var.set(f'折扣 ¥{value/100:.2f} · '+('持续' if continuous else '仅下一件')+' · '+reason.strip())
        self.speak_text(f'折扣价 {value/100:.2f} 元，'+('持续使用' if continuous else '仅下一件'))

    def commit_entry(self, buyer, product, confirmed=False):
        try:
            pair = (buyer[0], product[0])
            if pair == self.last_entry_pair and not confirmed:
                self.pending_second = (buyer[0], product[0])
                key = self.preferences.value['keys']['confirm']
                self.lbl_sys_msg.config(text=f'疑似重复：尚未录入。确实再买一件请按 {key}')
                self.speak_text('疑似重复，请确认再录一件')
                return False
            self.pending_second = None
            product = self.db.get_product(product[0])
            deal = self.discount if self.discount and self.discount['product'] == product[0] else None
            price = deal['cents'] if deal else cents(product[2])
            reason = deal['reason'] if deal else ''
            if self.session_discount is not None:
                price = int((Decimal(cents(product[2])) * self.session_discount / 10).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
                reason = f'全场折扣 {self.session_discount.normalize():f} 折'
            order = self.db.add_order(buyer[0], product[0], price, reason)
            self.undo_stack.append(order)
            self.last_entry_pair = pair
            single_discount = bool(deal and not deal['continuous'] and self.session_discount is None)
            event_tag = 'confirmed' if confirmed else 'single_discount' if single_discount else None
            title = '确认再录一件' if confirmed else '成功'
            self.log_sys(
                [(title + '  客户 ', 'color_black'), (f'[{buyer[0]}] {buyer[1]}', 'color_blue'),
                 ('  ·  ', 'color_black'), (product[1], 'color_green'), (f'  ¥{price/100:.2f}', 'color_black')],
                details=(
                    [('👤 客户：', 'color_black'), (f'[{buyer[0]}] {buyer[1]}', 'color_blue')],
                    [('单次折扣商品：' if single_discount else '🏷️ 商品：', 'color_black'), (product[1], 'color_green')],
                ),
                completed_product=product[0], event_tag=event_tag, single_discount=single_discount,
            )
            self.lbl_sys_msg.config(text='已录入')
            if deal and not deal['continuous']:
                self.discount = None
                self.discount_var.set('单品折扣未启用' if self.session_discount is not None else '标准价格')
            if not self.keep_prod_var.get():
                self.set_scan_product(None)
                self.discount = None
                self.discount_var.set('单品折扣未启用' if self.session_discount is not None else '标准价格')
            return True
        except Exception as exc:
            self.lbl_sys_msg.config(text='录入失败：'+str(exc))
            self.speak_text('录入失败')
            return False

    def confirm_second(self):
        if not self.pending_second:
            self.lbl_sys_msg.config(text='没有等待确认的重复录入')
            return
        buyer, product = self.pending_second
        if self.commit_entry(self.db.get_buyer(buyer), self.db.get_product(product), confirmed=True):
            self.speak_text('已确认再录一件')

    def undo_recent(self):
        if not self.undo_stack:
            self.lbl_sys_msg.config(text='本次打开后没有可撤销的录入')
            return
        try:
            order = self.undo_stack[-1]
            buyer_id, buyer_name, product_name = self.db.undo_entry(order)
            self.undo_stack.pop()
            self.pending_second = None
            self.last_entry_pair = None
            summary = f'已撤销：[{buyer_id}] {buyer_name} · {product_name}'
            self.lbl_sys_msg.config(text=summary)
            self.log_sys(summary, event_tag="undo")
            self.speak_text('已撤销最近录入')
        except ValueError as exc:
            self.lbl_sys_msg.config(text=str(exc)); self.speak_text('无法撤销')

    def action_settings(self):
        dialog = tk.Toplevel(self)
        dialog.title('快捷键与语音')
        dialog.transient(self); dialog.grab_set()
        form = ttk.Frame(dialog, padding=20); form.pack(fill=tk.BOTH, expand=True)
        fields = {}
        for row, (action, key) in enumerate(self.preferences.value['keys'].items()):
            ttk.Label(form, text=LABELS[action]).grid(row=row, column=0, sticky='w', pady=4)
            field = ttk.Entry(form, width=24); field.grid(row=row, column=1, padx=12)
            field.insert(0, key); fields[action] = field
        ttk.Label(form, text='格式：F6、Escape、Control-z；不能重复').grid(row=6, column=0, columnspan=2, pady=8)
        rate = tk.IntVar(value=self.preferences.value['rate'])
        volume = tk.IntVar(value=self.preferences.value['volume'])
        ttk.Label(form, text='语速').grid(row=7, column=0)
        tk.Scale(form, from_=-5, to=8, variable=rate, orient='horizontal').grid(row=7, column=1)
        ttk.Label(form, text='音量').grid(row=8, column=0)
        tk.Scale(form, from_=0, to=100, variable=volume, orient='horizontal').grid(row=8, column=1)
        error = ttk.Label(form, foreground='#B42318'); error.grid(row=9, column=0, columnspan=2)
        def save():
            try:
                keys = validate_keys({a:f.get() for a,f in fields.items()})
                self.preferences.value.update(keys=keys, rate=rate.get(), volume=volume.get())
                self.preferences.save()
            except (ValueError, OSError) as exc:
                error.config(text=str(exc)); return
            for sequence in self._key_bindings: self.unbind(sequence)
            self.configure_actions()
            dialog.destroy(); self.scan_entry.focus_set()
        ttk.Button(form, text='试听', command=lambda: self.speech.say(self.db.shop_name + '，语音试听', rate.get(), volume.get())).grid(row=10, column=0, pady=12)
        ttk.Button(form, text='保存设置', style='Primary.TButton', command=save).grid(row=10, column=1, pady=12)
