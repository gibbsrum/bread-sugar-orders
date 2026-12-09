"""保留旧5.4版交互的本地预览；Cloudflare接入前默认禁止正式运行。"""
import random
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, font as tkfont
import sqlite3, datetime, os, csv, re, webbrowser, tempfile, platform, subprocess, html
from collections import Counter
from pathlib import Path
from decimal import Decimal
from .core import DatabaseManager, cents
from .text_fields import single_line
from .time_display import BEIJING, beijing_time, display_time
from .import_xlsx import normalize
from .sync import SyncGate
from .scan_tools import ScanTools
from .receipt_tools import ReceiptTools
from .runtime_log import RuntimeLog, show_runtime_log
from .help_ui import build_help_page
from .preferences import Preferences
from .speech import Speech
from .business_ui import BusinessUI
from .backup_ui import BackupUI
from .backup_service import BackupService
from .import_xlsx import parse_paste

from .sync_ui import LAN_READ_ONLY
from .version import VERSION


class OMSApp(BusinessUI, BackupUI, ScanTools, ReceiptTools, tk.Tk):
    def __init__(self, db_path, local_demo=False, connection=None, local_only=False, shop="bread"):
        super().__init__()
        self.sync_gate = SyncGate()
        self.local_demo = local_demo
        self.local_only = local_only
        self.shipping_reminder_shown = False
        self.db = DatabaseManager(db_path, shop)
        self.preferences = Preferences(Path(db_path).parent / 'preferences.json')
        self.speech = Speech()
        self.runtime_log = RuntimeLog(Path(db_path).parent / 'runtime-log.sqlite3')
        self.runtime_log.write('启动程序')
        self.backup_service = BackupService(self.db, Path(db_path).parent/'backup-state.json', self.runtime_log)
        self._backup_job = None
        self.discount = None
        self.session_discount = None
        self.pending_second = None
        self.last_entry_pair = None
        self.undo_stack = []
        self.entry_palette = []
        self.last_entry_color = None
        from .sync_ui import SyncUI
        self.sync_ui = SyncUI(self, connection)
        self._disabled_widgets = {}
        self.title(f"{self.db.shop_name} · 订单管理 v{VERSION}")
        if platform.system() == "Windows":
            self.iconbitmap(default=str(Path(__file__).with_name("windows") / ("maltese.ico" if shop == "juanjuan" else "bread.ico")))
        self.geometry("1240x840")
        self.minsize(1060, 740)
        
        sys_plat = platform.system()
        self.font_family = "Microsoft YaHei" if sys_plat == "Windows" else "Helvetica"
        
        self.custom_font = (self.font_family, 10)
        self.title_font = (self.font_family, 18, "bold")
        
        self.option_add("*Font", self.custom_font)
        self.option_add("*TCombobox*Listbox*Font", self.custom_font)
        
        self.setup_styles()
        self.build_global_header()
        
        self.voice_enabled_var = tk.BooleanVar(value=self.preferences.value['voice_enabled'])
        self.tts_process = None # 用于死死锁住当前正在播放的底层语音进程
        
        self.build_ui()
        
        self.current_product = None
        self.current_buyer = None
        self.configure_actions()
        self.poll_db_timestamp()
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        if not (self.local_demo or self.local_only):
            self.set_editing(False)
        self._startup_job = self.after(100, self.startup_gate)
        if not self.local_demo:
            self._initial_backup_job = self.after(500, self.backup_tick)



    def speak_text(self, text):
        if not self.voice_enabled_var.get():
            return
        try:
            self.speech.say(text, self.preferences.value['rate'], self.preferences.value['volume'])
        except Exception:
            if hasattr(self, 'lbl_sys_msg'):
                self.lbl_sys_msg.config(text='语音不可用，请检查系统语音；文字提示继续保留')

    
    def build_global_header(self):
        toolbar = ttk.Frame(self, style='Card.TFrame', padding=(22, 6))
        toolbar.pack(fill=tk.X)
        ttk.Label(toolbar, text=self.db.shop_name, style='Brand.TLabel', font=(self.font_family, 14, 'bold')).pack(side=tk.LEFT)
        ttk.Label(toolbar, text='订单管理', style='Muted.Card.TLabel').pack(side=tk.LEFT, padx=(12, 0))
        ttk.Button(toolbar, text='本地备份', command=self.backup_panel).pack(side=tk.RIGHT, padx=(0, 8))
        ttk.Button(toolbar, text='运行日志', command=lambda: show_runtime_log(self)).pack(side=tk.RIGHT, padx=(0, 8))
        if not self.local_only:
            ttk.Button(toolbar, text='同步数据', style='Primary.TButton',
                       command=lambda: self.sync_alert('手动')).pack(side=tk.RIGHT, padx=(0, 8))

        self.header_frame = ttk.Frame(toolbar, style='Card.TFrame')
        self.header_frame.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(16, 12))
        self.lbl_sync_time = tk.Label(self.header_frame, justify=tk.LEFT, anchor='w',
                                      padx=8, pady=1, font=self.custom_font)
        self.lbl_sync_time.pack(fill=tk.X)
        local_version_row = ttk.Frame(self.header_frame, style='Card.TFrame', padding=(8, 0))
        local_version_row.pack(fill=tk.X)
        self.lbl_data_version = ttk.Label(local_version_row, style='Muted.Card.TLabel')
        self.lbl_data_version.pack(side=tk.LEFT)
        self.lbl_backup_status = ttk.Label(local_version_row, style='Muted.Card.TLabel')
        self.lbl_backup_status.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(12, 0))
        self.lbl_cloud_version = ttk.Label(self.header_frame, style='Muted.Card.TLabel', padding=(8, 0))
        self.lbl_cloud_version.pack(fill=tk.X)

        def resize_status(event):
            for label in (self.lbl_sync_time, self.lbl_cloud_version):
                label.configure(wraplength=max(80, event.width - 16))

        self.header_frame.bind('<Configure>', resize_status)

    def poll_db_timestamp(self):
        state = self.db.sync_status()
        pending = state['local_revision'] - state['uploaded_revision']
        if self.local_demo:
            label, color, background = "本地模拟测试 · 不连接云端", "#B42318", "#FEE4E2"
        elif self.local_only:
            label, color, background = "本机录单 · 云同步已停用", "#405E57", "#EDF3EF"
        elif self.sync_ui.busy:
            label, color, background = "正在同步 · 请等待", "#175CD3", "#EFF8FF"
        elif self.sync_ui.lan and not self.sync_gate.ready and self.sync_gate.error == LAN_READ_ONLY:
            label, color, background = LAN_READ_ONLY, "#934000", "#FFF0D5"
        elif not self.sync_gate.ready:
            label, color, background = "同步异常 · " + self.sync_gate.error, "#B42318", "#FEE4E2"
        elif self.sync_ui.lan:
            label, color, background = "局域网接力 · 本机持有录单权", "#067647", "#ECFDF3"
        elif pending:
            label, color, background = "本地有待上传修改", "#9A6700", "#FFF4CC"
        else:
            label, color, background = "数据已同步", "#067647", "#ECFDF3"
        backup=self.backup_service.state
        backup_text='本地备份异常，请点本地备份核查' if backup['error'] else ('本地备份中' if self.backup_service.busy else '本地备份：'+display_time(backup['last_success'], '尚未备份'))
        if not backup['error'] and backup['retention_error']:
            backup_text = '备份清理异常，请点本地备份核查'
        self.lbl_backup_status.config(text=backup_text, foreground='#B42318' if backup['error'] or backup['retention_error'] else '#5E6077')
        version_time = display_time(state['data_version_time'], '暂无记录')
        cloud_time = display_time(state['cloud_version_time'], '暂无已确认时间')
        self.lbl_data_version.config(text=f'本机数据库版本时间：{version_time}')
        lan = self.sync_ui.lan
        if lan and not self.sync_ui.busy and not self.sync_gate.ready:
            label = self.sync_gate.error
        self.lbl_cloud_version.config(text='' if self.local_only or lan else f'云端数据库版本时间：{cloud_time}')
        sync_text = label if self.local_only or lan else f"{label} · 待上传变更 {pending}\n下载成功：{display_time(state['last_download'], '从未')} | 上传成功：{display_time(state['last_upload'], '从未')}"
        self.lbl_sync_time.config(text=sync_text,
                                  fg=color, bg=background)
        self._status_job = self.after(1000, self.poll_db_timestamp)

    def setup_styles(self):
        style = ttk.Style(self)
        if 'clam' in style.theme_names():
            style.theme_use('clam')

        canvas, surface = '#F3F3F8', '#FFFFFF'
        ink, muted = '#202134', '#5E6077'
        accent, selection, border = '#5142A5', '#ECE9FC', '#DCDDEC'
        self.configure(bg=canvas)
        style.configure('TFrame', background=canvas)
        style.configure('Card.TFrame', background=surface)
        style.configure('TLabel', background=surface, foreground=ink, font=self.custom_font)
        style.configure('Title.TLabel', background=surface, foreground=ink, font=self.title_font)
        style.configure('Brand.TLabel', background=surface, foreground=ink, font=(self.font_family, 14, 'bold'))
        style.configure('Muted.Card.TLabel', background=surface, foreground=muted)
        style.configure('Alert.TLabel', background=surface, foreground='#B42318', font=self.custom_font)

        style.configure('TNotebook', background=surface, borderwidth=0, tabmargins=(12, 5, 0, 0))
        style.configure('TNotebook.Tab', padding=(16, 8), font=self.custom_font,
                        background=surface, foreground=muted, borderwidth=0)
        style.map('TNotebook.Tab', background=[('selected', selection), ('active', '#F4F1FF')],
                  foreground=[('selected', accent), ('active', ink)])
        style.configure('Data.TNotebook.Tab', padding=(14, 6))
        style.map('Data.TNotebook.Tab', expand=[('selected', (0, 4, 0, 0))],
                  padding=[('selected', (19, 8))],
                  font=[('selected', (self.font_family, 10, 'bold'))],
                  background=[('selected', selection), ('active', '#F4F1FF')],
                  foreground=[('selected', accent), ('active', ink)])
        style.layout('Workspace.TNotebook', [('Notebook.padding', {'sticky': 'nsew'})])
        style.layout('Workspace.TNotebook.Tab', [])
        style.configure('Workspace.TNotebook', background=surface)
        style.configure('Nav.TButton', background=canvas, foreground=muted, padding=(16, 8), borderwidth=0)
        style.map('Nav.TButton', background=[('selected', selection), ('active', '#E9E7F2')],
                  foreground=[('selected', accent), ('active', ink)])

        style.configure('TButton', font=self.custom_font, background='#F1F1F7', foreground=ink,
                        bordercolor=border, padding=(10, 6), borderwidth=1, relief='flat')
        style.map('TButton', background=[('pressed', selection), ('active', '#E8E8F4')],
                  foreground=[('disabled', '#77788B')])
        style.configure('Primary.TButton', background=accent, foreground=surface, bordercolor=accent)
        style.map('Primary.TButton', background=[('disabled', '#E9E8F0'), ('pressed', '#382B83'), ('active', '#433591')],
                  foreground=[('disabled', '#77788B')])
        style.configure('Secondary.TButton', background=surface)
        style.configure('TCheckbutton', background=surface, foreground=ink, padding=4)
        for control in ('TEntry', 'TCombobox'):
            style.configure(control, fieldbackground=surface, foreground=ink,
                            bordercolor=border, lightcolor=surface, darkcolor=surface, padding=4)
            style.map(control, bordercolor=[('focus', accent)],
                      fieldbackground=[('disabled', '#F1F1F7'), ('readonly', surface)])
        style.configure('Scan.TEntry', padding=(10, 7))
        style.configure('Treeview', background=surface, fieldbackground=surface,
                        foreground=ink, font=self.custom_font, rowheight=30, borderwidth=0)
        style.configure('Treeview.Heading', font=(self.font_family, 10, 'bold'),
                        padding=(6, 8), background='#F1F1F7', foreground=muted, borderwidth=0)
        style.map('Treeview', background=[('selected', selection)], foreground=[('selected', '#382B83')])

    def build_ui(self):
        """构建主窗口的三大 Tab"""
        navigation = ttk.Frame(self, padding=(20, 7, 20, 2))
        navigation.pack(fill=tk.X)
        self.notebook = ttk.Notebook(self, style="Workspace.TNotebook")
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=20, pady=(3, 14))
        
        self.tab_scan = ttk.Frame(self.notebook, style="Card.TFrame")
        self.build_scan_tab(self.tab_scan)
        self.notebook.add(self.tab_scan, text="扫码录入")
        
        self.tab_checkout = ttk.Frame(self.notebook, style="Card.TFrame")
        self.build_checkout_tab(self.tab_checkout)
        self.notebook.add(self.tab_checkout, text="结算与发货")
        
        self.tab_data = ttk.Frame(self.notebook, style="Card.TFrame")
        self.build_data_tab(self.tab_data)
        self.notebook.add(self.tab_data, text="基础数据")
        
        self.tab_stats = ttk.Frame(self.notebook, style="Card.TFrame")
        self.build_stats_tab(self.tab_stats)
        self.notebook.add(self.tab_stats, text="统计看板")
        
        help_tab = ttk.Frame(self.notebook, style='Card.TFrame')
        build_help_page(help_tab, self.font_family, self.custom_font)
        self.notebook.add(help_tab, text='使用说明')

        self.navigation_buttons = []
        for index in range(self.notebook.index('end')):
            button = ttk.Button(navigation, text=self.notebook.tab(index, 'text'), style='Nav.TButton',
                                command=lambda tab=index: self.notebook.select(tab),
                                width=12, takefocus=True)
            button.pack(side=tk.LEFT, padx=(0, 5))
            self.navigation_buttons.append(button)
        self.navigation_buttons[0].state(['selected'])
        self.notebook.enable_traversal()
        self.notebook.bind("<<NotebookTabChanged>>", self.on_tab_changed)

    def build_scan_tab(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(4, weight=1)
        
        ttk.Label(parent, text="扫码工作台", style="Title.TLabel", font=self.title_font).grid(row=0, column=0, pady=(20,10), padx=20, sticky="w")
        
        entry_area = ttk.Frame(parent, style='Card.TFrame')
        entry_area.grid(row=1, column=0, padx=20, pady=5, sticky='ew')
        entry_area.columnconfigure(0, weight=1)
        input_frame = ttk.Frame(entry_area, style="Card.TFrame")
        input_frame.grid(row=0, column=0, sticky='nw')
        ttk.Label(input_frame, text="先扫描商品编号，再扫描客户编号 · 更换商品请先取消待配对", background="#FFFFFF").pack(anchor="w")
        scan_row = ttk.Frame(input_frame, style='Card.TFrame')
        scan_row.pack(fill=tk.X, pady=(5, 0))
        self.scan_entry = ttk.Entry(scan_row, style="Scan.TEntry", font=(self.font_family, 21), width=24)
        self.scan_entry.pack(side=tk.LEFT)
        self.scan_step_label = ttk.Label(scan_row, text='下一步：扫商品', padding=(10, 6),
                                         background='#ECE9FC', foreground='#403195',
                                         font=(self.font_family, 11, 'bold'))
        self.scan_step_label.pack(side=tk.LEFT, padx=(12, 0))
        self.scan_entry.bind("<Return>", self.process_scan_input)
        self.scan_entry.focus()
        
        self.status_frame = ttk.Frame(parent, style="Card.TFrame")
        self.status_frame.grid(row=2, column=0, padx=20, pady=5, sticky="ew")
        
        self.lbl_ctx_product = ttk.Label(self.status_frame, text="当前锁定商品：[无]", font=(self.font_family, 14, "bold"), background="#FFFFFF", foreground="#403195")
        self.status_frame.columnconfigure(0, weight=3, uniform='scan_status')
        self.status_frame.columnconfigure(1, weight=2, uniform='scan_status')
        self.lbl_ctx_product.grid(row=0, column=0, sticky='nw', padx=(4, 10))
        
        self.lbl_sys_msg = ttk.Label(self.status_frame, text="", style="Alert.TLabel")
        self.lbl_sys_msg.grid(row=0, column=1, sticky='nw')

        def resize_scan_status(event):
            self.lbl_ctx_product.configure(wraplength=max(100, event.width * 3 // 5 - 18))
            self.lbl_sys_msg.configure(wraplength=max(100, event.width * 2 // 5 - 4))

        self.status_frame.bind('<Configure>', resize_scan_status)
        tools = ttk.Frame(parent, style='Card.TFrame')
        tools.grid(row=3, column=0, padx=20, pady=8, sticky='ew')
        mode_row = ttk.Frame(tools, style='Card.TFrame')
        mode_row.pack(fill=tk.X)
        self.mode_var = tk.StringVar(value='配对录入 · 先商品后客户')
        self.mode_label = ttk.Label(mode_row, textvariable=self.mode_var, font=(self.font_family, 12, 'bold'), foreground='#405E57', background='#EDF3EF', padding=6)
        self.mode_label.pack(side=tk.LEFT)
        self.chk_voice = ttk.Checkbutton(mode_row, text="语音播报", variable=self.voice_enabled_var, command=self.voice_changed)
        self.chk_voice.pack(side=tk.RIGHT)
        actions = ttk.Frame(tools, style='Card.TFrame'); actions.pack(fill=tk.X, pady=5)
        self.keep_prod_var = tk.BooleanVar(value=False)
        self.chk_keep_prod = ttk.Checkbutton(actions, text="连续录入", variable=self.keep_prod_var, command=self.mode_changed)
        self.chk_keep_prod.pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(actions, text='全场折扣', command=self.session_discount_dialog).pack(side=tk.LEFT, padx=(0,6))
        quick_discount_button = ttk.Button(actions, text='快速折扣', command=self.discount_dialog)
        quick_discount_button.pack(side=tk.LEFT, padx=(0,6))
        confirm_button = ttk.Button(actions, text='确认再录一件', command=self.confirm_second)
        confirm_button.pack(side=tk.LEFT, padx=6)
        undo_button = ttk.Button(actions, text='撤销最近录入', command=self.undo_recent)
        undo_button.pack(side=tk.LEFT, padx=6)
        cancel_button = ttk.Button(actions, text='取消待配对', command=self.cancel_pair)
        cancel_button.pack(side=tk.LEFT, padx=6)
        ttk.Button(actions, text='快捷键与语音', command=self.action_settings).pack(side=tk.RIGHT)
        self.session_discount_banner = tk.Label(tools, bg='#FEE4E2', fg='#B42318',
                                                font=(self.font_family, 12, 'bold'), padx=8, pady=5)
        self.discount_var = tk.StringVar(value='标准价格')
        self.discount_label = ttk.Label(tools, textvariable=self.discount_var, foreground='#9A6700', background='white')
        self.discount_label.pack(anchor='w')
        self.shortcut_controls = {
            'mode': self.chk_keep_prod, 'voice': self.chk_voice,
            'discount': quick_discount_button, 'confirm': confirm_button,
            'undo': undo_button, 'cancel': cancel_button,
        }
        self.shortcut_labels = {action: control.cget('text') for action, control in self.shortcut_controls.items()}

        ttk.Separator(entry_area, orient='vertical').grid(row=0, column=1, sticky='ns', padx=14)
        manual_frame = ttk.Frame(entry_area, style="Card.TFrame")
        manual_frame.grid(row=0, column=2, sticky='ne')
        ttk.Label(manual_frame, text="手动补录", background="#FFFFFF", font=(self.font_family, 10, "bold")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 3))
        
        ttk.Label(manual_frame, text="搜索商品:", background="#FFFFFF").grid(row=1, column=0, sticky="w")
        self.manual_prod_entry = ttk.Combobox(manual_frame, width=21, font=self.custom_font)
        self.manual_prod_entry.grid(row=1, column=1, padx=(6, 8), pady=(0, 3))
        self.manual_prod_entry.bind("<KeyRelease>", self.fuzzy_search_product)
        
        ttk.Label(manual_frame, text="搜索买家:", background="#FFFFFF").grid(row=2, column=0, sticky="w")
        self.manual_buyer_entry = ttk.Combobox(manual_frame, width=21, font=self.custom_font)
        self.manual_buyer_entry.grid(row=2, column=1, padx=(6, 8))
        self.manual_buyer_entry.bind("<KeyRelease>", self.fuzzy_search_buyer)
        
        ttk.Button(manual_frame, text="确认补录", style="Primary.TButton", command=self.submit_manual_entry).grid(row=1, column=2, rowspan=2)
        
        log_frame = ttk.Frame(parent, style="Card.TFrame")
        log_frame.grid(row=4, column=0, padx=20, pady=10, sticky="nsew")
        ttk.Label(log_frame, text="最近录入流水", background="#FFFFFF", font=(self.font_family, 11, "bold")).pack(anchor="w", pady=(0, 10))
        
        self.log_text = tk.Text(log_frame, font=self.custom_font, bg="#F7F7FA", relief="flat", padx=12, pady=8, highlightthickness=1, highlightbackground="#E0E0EC", height=10)
        self.log_text.pack(fill=tk.BOTH, expand=True)
        self.log_text.config(state=tk.DISABLED) # 默认设为只读模式
        
        large_font = (self.font_family, 15, "bold") # 放大字号用于突出最新一条
        self.log_text.tag_configure("highlight", font=large_font)
        for tag, background in (('undo', '#FFCACA'), ('confirmed', '#DAC4FF'), ('single_discount', '#FFDA89')):
            self.log_text.tag_configure(tag, background=background)
        self.log_text.tag_configure("color_red", foreground="#D9001B")   # 首次录入新买家：红色
        self.log_text.tag_configure("color_blue", foreground="#405E57")  # 老买家：蓝色
        self.log_text.tag_configure("color_green", foreground="#008A00") # 商品及成功订单：绿色
        self.log_text.tag_configure("color_black", foreground="#333333") # 默认黑色兜底

    def update_combobox_autocomplete(self, widget, results):
        values = [f'{code} | {single_line(name)}' for code, name in results]
        widget['values'] = values
        widget.tk.call('ttk::combobox::Unpost', widget._w)
        if not hasattr(widget, 'custom_popdown'):
            widget.custom_popdown = None
            self.bind_autocomplete(widget)
        if not values:
            self.close_autocomplete(widget)
            return

        if widget.custom_popdown is None:
            popup = tk.Toplevel(widget)
            # Tk/Windows can place a mapped borderless transient at (0, 0).
            popup.withdraw()
            popup.wm_overrideredirect(True)
            popup.transient(self)
            popup.grid_rowconfigure(0, weight=1)
            popup.grid_columnconfigure(0, weight=1)
            listing = tk.Listbox(popup, font=self.custom_font, exportselection=False,
                                 selectbackground='#5142A5', selectforeground='white', relief='solid', borderwidth=1)
            listing.grid(row=0, column=0, sticky='nsew')
            vertical = ttk.Scrollbar(popup, command=listing.yview)
            horizontal = ttk.Scrollbar(popup, orient='horizontal', command=listing.xview)
            listing.config(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
            listing.bind('<ButtonRelease-1>', lambda event: self.choose_autocomplete(widget))
            widget.custom_popdown = popup
            widget.custom_listbox = listing
            widget.autocomplete_scrollbars = vertical, horizontal

        popup, listing = widget.custom_popdown, widget.custom_listbox
        vertical, horizontal = widget.autocomplete_scrollbars
        listing.delete(0, tk.END)
        listing.insert(tk.END, *values)
        listing.xview_moveto(0)
        vertical.grid_remove()
        horizontal.grid_remove()
        self.update_idletasks()

        font = tkfont.Font(root=self, font=listing.cget('font'))
        left = self.winfo_rootx()
        right = left + self.winfo_width()
        top = self.winfo_rooty()
        bottom = top + self.winfo_height()
        anchor_x, anchor_y = widget.winfo_rootx(), widget.winfo_rooty()
        below = anchor_y + widget.winfo_height()
        row_height = font.metrics('linespace') + 3
        rows = min(10, len(values))
        text_width = max(font.measure(value) for value in values) + 16
        width = min(right - left, max(widget.winfo_width(), text_width + vertical.winfo_reqwidth()))
        if text_width + vertical.winfo_reqwidth() > width:
            horizontal.grid(row=1, column=0, sticky='ew')
        extra = horizontal.winfo_reqheight() if horizontal.winfo_manager() else 0
        open_above = rows * row_height + extra > bottom - below and anchor_y - top > bottom - below
        available = anchor_y - top if open_above else bottom - below
        rows = max(1, min(rows, (available - extra - 4) // row_height))
        if len(values) > rows:
            vertical.grid(row=0, column=1, sticky='ns')
        listing.config(height=rows)
        popup.update_idletasks()
        height = popup.winfo_reqheight()
        x = max(left, min(anchor_x, right - width))
        y = anchor_y - height if open_above else below
        popup.geometry(f'{width}x{height}+{x}+{y}')
        popup.deiconify()
        popup.lift()

    def close_autocomplete(self, widget):
        popup = widget.custom_popdown
        if popup is not None:
            widget.custom_popdown = None
            popup.destroy()

    def choose_autocomplete(self, widget):
        listing = widget.custom_listbox
        selected = listing.curselection()
        if selected:
            widget.set(listing.get(selected[0]))
            self.close_autocomplete(widget)
            widget.event_generate('<<ComboboxSelected>>')
            widget.focus_force()
            widget.selection_range(0, tk.END)
            widget.icursor(tk.END)

    def bind_autocomplete(self, widget):
        def keypress(event):
            if widget.custom_popdown is None:
                return
            listing = widget.custom_listbox
            selected = listing.curselection()
            if event.keysym == 'Escape':
                self.close_autocomplete(widget)
            elif event.keysym == 'Return':
                if not selected:
                    self.close_autocomplete(widget)
                    return
                self.choose_autocomplete(widget)
            else:
                step = 1 if event.keysym == 'Down' else -1
                index = max(0, min(listing.size()-1, selected[0]+step)) if selected else (0 if step == 1 else listing.size()-1)
                listing.selection_clear(0, tk.END)
                listing.selection_set(index)
                listing.see(index)
            return 'break'

        def focus_out(event):
            def dismiss():
                popup = widget.custom_popdown
                focus = self.focus_get()
                if popup is not None and focus is not widget and (focus is None or focus.winfo_toplevel() is not popup):
                    self.close_autocomplete(widget)
            widget.after_idle(dismiss)

        def mousepress(event):
            if 'downarrow' in widget.identify(event.x, event.y) and widget['values'] and not widget.instate(['disabled']):
                if widget.custom_popdown is not None:
                    self.close_autocomplete(widget)
                else:
                    results = [value.split(' | ', 1) for value in widget['values']]
                    self.update_combobox_autocomplete(widget, results)
                    widget.focus_set()
                return 'break'

        # Handle selection before the entry's existing Return action.
        bindtag = f'Autocomplete{widget}'
        widget.bindtags((bindtag, *widget.bindtags()))
        for key in ('Up', 'Down', 'Return', 'Escape'):
            widget.bind_class(bindtag, f'<{key}>', keypress)
        widget.bind_class(bindtag, '<ButtonPress-1>', mousepress)
        widget.bind('<FocusOut>', focus_out, add='+')
        widget.bind('<Unmap>', lambda event: self.close_autocomplete(widget), add='+')

    def show_clipped_table_values(self, tree):
        font = tkfont.Font(root=self, font=self.custom_font)
        pending = tooltip = cell = None

        def dismiss(event=None):
            nonlocal pending, tooltip, cell
            if pending is not None:
                tree.after_cancel(pending)
                pending = None
            if tooltip is not None:
                tooltip.destroy()
                tooltip = None
            cell = None

        def hover(event):
            nonlocal cell, pending
            row = tree.identify_row(event.y)
            column = tree.identify_column(event.x)
            if (row, column) == cell:
                return
            dismiss()
            if not row or not column or tree.identify_region(event.x, event.y) != 'cell':
                return
            bounds = tree.bbox(row, column)
            if not bounds:
                return
            value = str(tree.set(row, column))
            x, y, width, height = bounds
            visible_width = min(x + width, tree.winfo_width()) - max(0, x)
            if visible_width >= font.measure(value) + 10:
                return
            cell = row, column

            def reveal():
                nonlocal pending, tooltip
                pending = None
                if not tree.winfo_ismapped() or not tree.exists(row):
                    return
                owner = tree.winfo_toplevel()
                tooltip = tk.Toplevel(tree)
                tooltip.withdraw()
                tooltip.wm_overrideredirect(True)
                tooltip.transient(owner)
                tk.Label(tooltip, text=value, font=self.custom_font, justify='left',
                         wraplength=min(620, owner.winfo_width()-32), padx=10, pady=7,
                         bg='#FFF8E7', fg='#202134', relief='solid', borderwidth=1).pack()
                tooltip.update_idletasks()
                tip_width, tip_height = tooltip.winfo_reqwidth(), tooltip.winfo_reqheight()
                left, top = owner.winfo_rootx(), owner.winfo_rooty()
                x_root = max(left, min(tree.winfo_rootx()+x, left+owner.winfo_width()-tip_width))
                y_root = tree.winfo_rooty()+y+height
                if y_root+tip_height > top+owner.winfo_height():
                    y_root = tree.winfo_rooty()+y-tip_height
                tooltip.geometry(f'+{x_root}+{max(top, y_root)}')
                tooltip.deiconify()

            pending = tree.after(350, reveal)

        tree.bind('<Motion>', hover, add='+')
        for sequence in ('<Leave>', '<Unmap>', '<MouseWheel>', '<ButtonPress>', '<Destroy>'):
            tree.bind(sequence, dismiss, add='+')

    def fuzzy_search_product(self, event):
        if event.keysym in ('Up', 'Down', 'Left', 'Right', 'Return', 'Escape'): return
        entry = self.manual_prod_entry
        self.update_combobox_autocomplete(entry, self.db.search_products(entry.get()))


    def fuzzy_search_buyer(self, event):
        if event.keysym in ('Up','Down','Left','Right','Return','Escape'):return
        term=self.manual_buyer_entry.get().strip()
        self.update_combobox_autocomplete(self.manual_buyer_entry,self.db.search_buyers(term) if term else [])


    def submit_manual_entry(self):
        prod_id = self.manual_prod_entry.get().split('|')[0].strip()
        buyer_id = self.manual_buyer_entry.get().split('|')[0].strip()
        product, buyer = self.db.get_product(prod_id), self.db.get_buyer(buyer_id)
        if not product or not buyer:
            messagebox.showerror("无法录入", "请选择已建档的商品和客户", parent=self)
            return
        self.create_order_record(buyer, product)
        self.manual_prod_entry.set('')
        self.manual_buyer_entry.set('')
        self.scan_entry.focus_set()


    def process_scan_input(self, event=None):
        raw = self.scan_entry.get().strip()
        self.scan_entry.delete(0, tk.END)
        self.lbl_sys_msg.config(text="")
        if not raw:
            return
        if self.current_product is None:
            self.handle_product_scan(raw)
        else:
            self.handle_buyer_scan(raw)

    def handle_product_scan(self, prod_id):
        """处理商品条码扫码"""
        product = self.db.get_product(prod_id)
        self.pending_second = None
        if not product:
            self.lbl_sys_msg.config(text=f"请先扫描已建档的商品编号：{prod_id}")
            self.speak_text("请先扫描商品")
            return
        if self.discount and self.discount['product'] != product[0]:
            self.discount = None
            self.discount_var.set('标准价格')
        self.set_scan_product(product)
        
        self.log_sys([('🏷️ 锁定商品：', 'color_black'), (product[1], 'color_green')],
                     pending_product=product[0])

        self.speak_text(f"商品 {product[1]}")
        
    def handle_buyer_scan(self, buyer_id):
        if self.current_product is None:
            self.lbl_sys_msg.config(text="请先扫描商品编号")
            return
        buyer = self.db.get_buyer(buyer_id)
        if not buyer:
            self.pending_second = None
            self.current_buyer = None
            self.lbl_sys_msg.config(text=f"客户 {buyer_id} 未建档，请先在基础资料中导入")
            self.log_sys(f"⚠️ 未录入：客户 {buyer_id} 未建档")
            self.speak_text("客户未建档")
            return
        if self.pending_second and self.pending_second != (buyer_id, self.current_product[0] if self.current_product else None):
            self.pending_second = None
        self.speak_text(f"买家 {' '.join(buyer[0])} {buyer[1]}")
        if not self.create_order_record(buyer, self.current_product):
            self.log_sys([('👤 客户：', 'color_black'), (f'[{buyer[0]}] {buyer[1]}', 'color_blue')])

    def set_scan_product(self, product):
        self.current_product = product
        if product is None:
            self.lbl_ctx_product.config(text='当前商品：未选择')
            self.scan_step_label.config(text='下一步：扫商品')
        else:
            self.lbl_ctx_product.config(text=f'当前锁定商品：{single_line(product[1])} (¥{product[2]:.2f})')
            self.scan_step_label.config(text='下一步：扫客户')

    def create_order_record(self, buyer, product):
        return self.commit_entry(buyer, product)

    def log_sys(self, content, *, details=(), pending_product=None, completed_product=None, event_tag=None, single_discount=False):
        stamp = datetime.datetime.now(BEIJING).strftime('%H:%M:%S')
        log = self.log_text
        log.config(state=tk.NORMAL)
        try:
            log.tag_remove('highlight', '1.0', tk.END)
            if completed_product is not None:
                if getattr(self, '_logged_product', None) == completed_product:
                    pending = log.tag_ranges('pending_product')
                    if pending:
                        log.delete(*pending)
                log.tag_remove('pending_product', '1.0', tk.END)
                if event_tag is None:
                    if not self.entry_palette:
                        self.entry_palette = ['#D9EBFF', '#DCF4DC', '#F6EACF', '#D7F3F1',
                                              '#E7E4F5', '#E3EDCB', '#DAE5ED', '#F4E4E8']
                        random.shuffle(self.entry_palette)
                        if self.entry_palette[-1] == self.last_entry_color:
                            self.entry_palette.reverse()
                    background = self.entry_palette.pop()
                    self.last_entry_color = background
                    event_tag = 'entry_' + background[1:]
                    log.tag_configure(event_tag, background=background)

            if pending_product is not None:
                self._logged_product = pending_product
                log.tag_remove('pending_product', '1.0', tk.END)

            lines = (content, *details)
            log.insert('1.0', '\n' * len(lines))
            for number, line in enumerate(lines, 1):
                tags = ('highlight',) if number == 1 else ()
                segments = [(line, 'color_black')] if isinstance(line, str) else line
                log.insert(f'{number}.end', f'[{stamp}] ', ('color_black', *tags))
                for text, color in segments:
                    log.insert(f'{number}.end', ' '.join(text.splitlines()), (color, *tags))
            index = f'{len(lines)+1}.0'
            if event_tag:
                log.tag_add(event_tag, '1.0', index)
            if single_discount and event_tag == 'confirmed':
                log.tag_remove('confirmed', '3.0', index)
                log.tag_add('single_discount', '3.0', index)
            if pending_product is not None:
                log.tag_add('pending_product', '1.0', index)
        finally:
            log.config(state=tk.DISABLED)

    def build_checkout_tab(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(2, weight=1)
        
        ttk.Label(parent, text="财务对账与发货", style="Title.TLabel", font=self.title_font).grid(row=0, column=0, pady=(20,10), padx=20, sticky="w")
        
        ctrl_frame = ttk.Frame(parent, style="Card.TFrame")
        ctrl_frame.grid(row=1, column=0, padx=20, sticky="ew")
        
        ttk.Label(ctrl_frame, text="买家:", background="#FFFFFF").pack(side=tk.LEFT, padx=(0, 2))
        self.search_entry = ttk.Combobox(ctrl_frame, width=14, font=self.custom_font)
        self.search_entry.pack(side=tk.LEFT, padx=(0, 10))
        self.search_entry.bind("<KeyRelease>", self.fuzzy_search_checkout)
        self.search_entry.bind("<<ComboboxSelected>>", lambda e: self.load_checkout_data())
        self.search_entry.bind("<Return>", lambda e: self.load_checkout_data())
        
        ttk.Label(ctrl_frame, text="商品:", background="#FFFFFF").pack(side=tk.LEFT, padx=(0, 2))
        self.search_prod_entry = ttk.Combobox(ctrl_frame, width=14, font=self.custom_font)
        self.search_prod_entry.pack(side=tk.LEFT, padx=(0, 10))
        self.search_prod_entry.bind("<KeyRelease>", self.fuzzy_search_prod_checkout)
        self.search_prod_entry.bind("<<ComboboxSelected>>", lambda e: self.load_checkout_data())
        self.search_prod_entry.bind("<Return>", lambda e: self.load_checkout_data())
        
        ttk.Label(ctrl_frame, text="筛选:", background="#FFFFFF").pack(side=tk.LEFT, padx=(0, 2))
        self.batch_cbox = ttk.Combobox(ctrl_frame, width=10, state="readonly", font=self.custom_font)
        self.batch_cbox.pack(side=tk.LEFT, padx=(0, 5))
        self.batch_cbox.set("未发货")
        self.batch_cbox.bind("<<ComboboxSelected>>", lambda e: self.load_checkout_data())
        
        refresh_border = tk.Frame(ctrl_frame, background="#817A95", padx=1, pady=1)
        refresh_border.pack(side=tk.LEFT, padx=5)
        ttk.Button(refresh_border, text="刷新", style="Secondary.TButton", command=self.load_checkout_data).pack()
        ttk.Button(ctrl_frame, text="最近发货", command=self.show_recent_shipments).pack(side=tk.RIGHT)
        
        ttk.Label(ctrl_frame, text="筐底¥:", background="#FFFFFF").pack(side=tk.LEFT, padx=(10, 2))
        self.prepay_var = tk.StringVar(value="0")
        prepay_entry = ttk.Entry(ctrl_frame, textvariable=self.prepay_var, width=8, justify="right")
        prepay_entry.pack(side=tk.LEFT)
        self.prepay_var.trace_add("write", lambda *args: self.calculate_total())
        prepay_entry.bind("<Return>", lambda e: self.preview_receipt_html())
        
        action_frame = ttk.Frame(parent, style="Card.TFrame")
        action_frame.grid(row=4, column=0, padx=20, pady=(0, 15), sticky="ew")
        ttk.Button(action_frame, text="移除选中明细", style="Secondary.TButton", command=self.delete_selected_order).pack(side=tk.RIGHT, padx=(5, 0))
        ttk.Button(action_frame, text="撤销当前批次", style="Secondary.TButton", command=self.undo_checkout_batch).pack(side=tk.RIGHT, padx=5)
        
        grid_frame = ttk.Frame(parent, style="Card.TFrame")
        grid_frame.grid(row=2, column=0, padx=20, pady=10, sticky="nsew")
        
        columns = ("check", "order_id", "buyer_id", "buyer", "product", "price", "time", "batch")
        self.tree_checkout = ttk.Treeview(grid_frame, columns=columns, show="headings", selectmode="extended")
        self.checkout_check_anchor = None
        
        self.tree_checkout.heading("check", text="☐ 全选", command=self.toggle_all_checks)
        self.tree_checkout.heading("order_id", text="系统流水号")
        self.tree_checkout.heading("buyer_id", text="子买家编号")
        self.tree_checkout.heading("buyer", text="买家昵称")
        self.tree_checkout.heading("product", text="购买明细")
        self.tree_checkout.heading("price", text="单价 (¥)")
        self.tree_checkout.heading("time", text="扫码时间")
        self.tree_checkout.heading("batch", text="发货批次")
        
        self.tree_checkout.column("check", width=65, anchor="center") # 勾选框列居中
        self.tree_checkout.column("order_id", width=70, anchor="center")
        self.tree_checkout.column("buyer_id", width=80, anchor="center")
        self.tree_checkout.column("buyer", width=140, anchor="center")
        self.tree_checkout.column("product", anchor="w")
        self.tree_checkout.column("price", width=70, anchor="center")
        self.tree_checkout.column("time", width=145, anchor="center")
        self.tree_checkout.column("batch", width=80, anchor="center")
        
        self.tree_checkout.bind("<ButtonRelease-1>", self.on_tree_click)
        self.tree_checkout.bind("<Shift-Button-1>", self.checkbox_shift_press)
        self.tree_checkout.bind("<Double-1>", self.show_order_detail)
        
        self.show_clipped_table_values(self.tree_checkout)
        vsb_checkout = ttk.Scrollbar(grid_frame, orient="vertical", command=self.tree_checkout.yview)
        self.tree_checkout.configure(yscrollcommand=vsb_checkout.set)
        vsb_checkout.pack(side=tk.RIGHT, fill=tk.Y, pady=10)
        self.tree_checkout.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=10)
        
        bottom_frame = ttk.Frame(parent, style="Card.TFrame")
        bottom_frame.grid(row=3, column=0, padx=20, pady=(0,12), sticky="ew")
        
        self.lbl_order_stats = ttk.Label(bottom_frame, text="📦 统计中...", font=(self.font_family, 13, "bold"), foreground="#405E57", background="#FFFFFF")
        self.lbl_selected = ttk.Label(bottom_frame, text="已勾选 0 件 · 合计 ¥0.00", foreground="#5142A5", background="#FFFFFF", font=(self.font_family, 13, "bold"))
        self.lbl_selected.pack(side=tk.RIGHT, padx=8)
        self.lbl_order_stats.pack(anchor=tk.W)
        
        self.lbl_total = ttk.Label(bottom_frame, text="应付总计：¥ 0.00", font=(self.font_family, 15, "bold"), foreground="#9F483D", background="#FFFFFF")
        self.lbl_total.pack(anchor=tk.W)
        def resize_totals(event):
            for label in (self.lbl_order_stats, self.lbl_total):
                label.configure(wraplength=max(100, event.width-8))

        bottom_frame.bind('<Configure>', resize_totals)
        
        ttk.Button(action_frame, text="发货选中商品", style="Primary.TButton", command=self.do_checkout_selected).pack(side=tk.RIGHT, padx=(10, 0))
        ttk.Button(action_frame, text="全单发货", style="Primary.TButton", command=self.do_checkout).pack(side=tk.RIGHT, padx=10)
        
        ttk.Button(action_frame, text="图文对账单（网页）", style="Primary.TButton", command=self.preview_receipt_html).pack(side=tk.RIGHT)
        ttk.Button(action_frame, text="恢复移除", command=self.restore_removed_dialog).pack(side=tk.LEFT)
        ttk.Button(action_frame, text="文字对账单", style="Secondary.TButton", command=self.preview_receipt_text).pack(side=tk.RIGHT, padx=10)

    def checkout_checkbox_at(self, event):
        tree = self.tree_checkout
        if tree.identify_region(event.x, event.y) == 'cell' and tree.identify_column(event.x) == '#1':
            return tree.identify_row(event.y)
        return ''

    def checkbox_shift_press(self, event):
        if self.checkout_checkbox_at(event):
            return 'break'

    def on_tree_click(self, event):
        item = self.checkout_checkbox_at(event)
        if not item:
            return
        tree = self.tree_checkout
        values = list(tree.item(item, 'values'))
        anchor = self.checkout_check_anchor
        shift = bool(event.state & 0x0001)
        if shift and anchor and tree.exists(anchor):
            rows = tree.get_children()
            start, end = sorted((rows.index(anchor), rows.index(item)))
            target = '☐' if values[0] == '☑' else '☑'
            for row in rows[start:end + 1]:
                current = list(tree.item(row, 'values'))
                if current[7] == '未发货' and current[0] != target:
                    current[0] = target
                    tree.item(row, values=current)
        elif values[7] == '未发货':
            values[0] = '☑' if shift or values[0] == '☐' else '☐'
            tree.item(item, values=values)
            self.checkout_check_anchor = item
        else:
            return
        self.check_header_status()

    def check_header_status(self):
        """联动网关：动态更新表头全选UI状态"""
        count = amount = 0
        all_checked = True
        has_unshipped = False
        for item in self.tree_checkout.get_children():
            vals = self.tree_checkout.item(item, "values")
            if vals[7] == "未发货":
                has_unshipped = True
                if vals[0] == "☐":
                    all_checked = False
                else:
                    count += 1
                    amount += cents(vals[5])
        self.lbl_selected.configure(text=f"已勾选 {count} 件 · 合计 ¥{amount/100:.2f}")
        self.tree_checkout.heading("check", text="☑ 全选" if (has_unshipped and all_checked) else "☐ 全选")

    def toggle_all_checks(self):
        """全选/全不选宏指令"""
        self.checkout_check_anchor = None
        current_text = self.tree_checkout.heading("check")["text"]
        target_status = "☑" if "☐" in current_text else "☐"
        
        for item in self.tree_checkout.get_children():
            vals = list(self.tree_checkout.item(item, "values"))
            if vals[7] == "未发货":
                vals[0] = target_status
                self.tree_checkout.item(item, values=vals)
        self.check_header_status()





    def fuzzy_search_checkout(self, event):
        if event.keysym in ('Up','Down','Left','Right','Return','Escape'):return
        term=self.search_entry.get().strip()
        self.update_combobox_autocomplete(self.search_entry,self.db.search_buyers(term) if term else [])


    def fuzzy_search_prod_checkout(self, event):
        """结算台：商品检索引擎的实时联想"""
        if event.keysym in ('Up', 'Down', 'Left', 'Right', 'Return', 'Escape'): return
        entry = self.search_prod_entry
        self.update_combobox_autocomplete(entry, self.db.search_products(entry.get(), numeric_sort=False))


    def load_checkout_data(self):
        """核心大脑：支持买家、商品双向交叉检索与智能状态感知"""
        buyer_term = self.search_entry.get().split('|')[0].strip()
        prod_term = self.search_prod_entry.get().split('|')[0].strip()
        status = self.batch_cbox.get()
        
        with self.db.get_conn() as conn:
            cursor = conn.cursor()
            
            master_id = None
            if buyer_term:
                try:master_id=self.db.resolve_group(buyer_term,conn)
                except ValueError:pass
            group_context=master_id or ('search:'+buyer_term if buyer_term else None)
            if getattr(self,'_checkout_group',None)!=group_context:
                self.prepay_var.set('0')
                self._checkout_group=group_context
            if master_id:
                batches = cursor.execute('''
                    SELECT DISTINCT o.batch_num FROM orders o
                    JOIN buyers b ON o.buyer_id = b.buyer_id
                    WHERE b.master_id = ? AND o.batch_num > 0
                    ORDER BY o.batch_num DESC
                ''', (master_id,)).fetchall()
                batch_list = ["未发货", "已发货", "全部"] + [f"批次 {b[0]}" for b in batches]
            else:
                batch_list = ["未发货", "已发货", "全部"]
                
            if status not in batch_list:
                status = "未发货"
                self.batch_cbox.set("未发货")
            self.batch_cbox['values'] = batch_list

            conditions = []
            params = []
            if master_id:
                conditions.append('b.master_id = ?')
                params.append(master_id)
            elif buyer_term:
                conditions.append('(b.buyer_id = ? OR b.buyer_name LIKE ? COLLATE NOCASE)')
                params.extend((buyer_term, f'%{buyer_term}%'))
            if prod_term:
                if conn.execute('SELECT 1 FROM products WHERE prod_id=? COLLATE NOCASE', (prod_term,)).fetchone():
                    conditions.append('o.prod_id = ? COLLATE NOCASE')
                    params.append(prod_term)
                else:
                    conditions.append('(p.prod_name LIKE ? COLLATE NOCASE OR o.prod_name LIKE ? COLLATE NOCASE)')
                    params.extend((f'%{prod_term}%', f'%{prod_term}%'))

            source = """FROM orders o
                JOIN buyers b ON o.buyer_id = b.buyer_id
                JOIN products p ON o.prod_id = p.prod_id"""
            context_filter = ' AND '.join(conditions) or '1=1'
            unshipped, shipped = conn.execute(
                f'SELECT COUNT(*) FILTER (WHERE o.batch_num=0), COUNT(*) FILTER (WHERE o.batch_num>0) '
                f'{source} WHERE {context_filter}', params
            ).fetchone()
            row_filter = context_filter
            if status == '未发货':
                row_filter += ' AND o.batch_num=0'
            elif status == '已发货':
                row_filter += ' AND o.batch_num>0'
            elif status.startswith('批次 '):
                row_filter += ' AND o.batch_num=?'
                params.append(int(status.removeprefix('批次 ')))

            res = conn.execute(
                f"""SELECT o.order_id, o.buyer_id, b.buyer_name, o.prod_name,
                           o.price_cents / 100.0, o.create_time, o.batch_num,
                           o.price_cents < o.original_price_cents
                    {source} WHERE {row_filter} ORDER BY o.order_id DESC""", params
            ).fetchall()
            self.tree_checkout.delete(*self.tree_checkout.get_children())
            self.checkout_check_anchor = None
            self.lbl_selected.configure(text="已勾选 0 件 · 合计 ¥0.00")
            self.tree_checkout.heading("check", text="☐ 全选") # 数据刷新时重置表头状态
                
            for r in res:
                b_id = r[1] if r[1] else "-"
                b_name = r[2] if r[2] else "未知"
                price = f"{r[4]:.2f}" if r[4] is not None else "0.00"
                batch_str = "未发货" if (r[6] == 0 or r[6] is None) else f"批次 {r[6]}"
                
                self.tree_checkout.insert("", "end", values=("☐", r[0], b_id, b_name, single_line(r[3]), price, display_time(r[5]), batch_str),
                                          tags=('discounted',) if r[7] else ())
                
        self.calculate_total()
        self.update_order_stats(buyer_term, prod_term, status, unshipped, shipped)

    def update_order_stats(self, buyer_term, prod_term, status, unshipped, shipped):
        context = '当前指定交集' if buyer_term and prod_term else '当前买家' if buyer_term else '当前商品' if prod_term else '全局'
        if status == '未发货':
            summary = f'{context}未发货: {unshipped} 件'
        elif status == '全部':
            summary = f'{context}总计 ➔ 未发货: {unshipped} 件 | 累计已发货: {shipped} 件'
        else:
            summary = f'{context}累计已发货: {shipped} 件'
        self.lbl_order_stats.config(text=f'📦 {summary}')

    def calculate_total(self):
        try:
            prepay = cents(self.prepay_var.get() or '0')
            total = sum(cents(self.tree_checkout.item(item, 'values')[5]) for item in self.tree_checkout.get_children())
        except ValueError:
            self.lbl_total.config(text='筐底金额无效，请填写非负金额，最多两位小数')
            return
        self.lbl_total.config(text=f'商品总额 ¥{total/100:.2f} − 预付 ¥{prepay/100:.2f} = 应付 ¥{(total-prepay)/100:.2f}')



    def _aggregate_receipt_data(self, *, mark_discounts=False, require_customer=False):
        """公共核心：提取并合并同类项，计算总账单 (服务于图文与文本双模)"""
        items = self.tree_checkout.get_children()
        if not items:
            if require_customer:
                raise ValueError('当前没有可导出的商品')
            return None

        rows = [self.tree_checkout.item(item, 'values') for item in items]
        buyer_name_display = '散客/全部订单'
        term = self.search_entry.get().strip()
        if term or require_customer:
            with self.db.get_conn() as conn:
                master = self.db.resolve_group(term, conn)
                members = dict(conn.execute('SELECT buyer_id, buyer_name FROM buyers WHERE master_id=?', (master,)))
                if require_customer and any(str(row[2]) not in members for row in rows):
                    raise ValueError('列表包含其他客户，请重新筛选后生成对账单')
                buyer_name_display = members[master]

        prepay_cents = cents(self.prepay_var.get() or '0')
        receipt_data = {}
        total_cents = 0
        for item, values in zip(items, rows):
            product = values[4]
            if mark_discounts and 'discounted' in self.tree_checkout.item(item, 'tags'):
                product += '（折）'
            price_cents = cents(values[5])
            key = product, price_cents / 100
            entry = receipt_data.setdefault(key, {'qty': 0, 'price': key[1], 'subtotal': 0})
            entry['qty'] += 1
            total_cents += price_cents

        for (_, price), entry in receipt_data.items():
            entry['subtotal'] = cents(price) * entry['qty'] / 100
        prepay, total_price = prepay_cents / 100, total_cents / 100
        final_pay = (total_cents - prepay_cents) / 100
        now_str = datetime.datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M")
        
        return buyer_name_display, prepay, total_price, final_pay, now_str, receipt_data

    def preview_receipt_text(self):
        """模式 A：生成可直接复制的纯文本小票"""
        try:
            data = self._aggregate_receipt_data(require_customer=True)
        except ValueError as exc:
            messagebox.showwarning('无法生成对账单', str(exc), parent=self)
            return
        if not data:
            messagebox.showwarning("提示", "当前没有可结算的订单明细！")
            return
        buyer_name, prepay, total_price, final_pay, now_str, receipt_data = data
        
        receipt_text = f"========================\n"
        receipt_text += f"       购物对账单       \n"
        receipt_text += f"========================\n"
        receipt_text += f"时间: {now_str}\n"
        receipt_text += f"买家: {buyer_name}\n"
        receipt_text += f"------------------------\n"
        
        for idx, ((p_name, _price), d) in enumerate(receipt_data.items(), 1):
            receipt_text += f"{idx}. {p_name}\n"
            receipt_text += f"   ¥{d['price']:.2f} x {d['qty']} = ¥{d['subtotal']:.2f}\n"
            
        receipt_text += f"------------------------\n"
        receipt_text += f"商品总额: ¥{total_price:.2f}\n"
        if prepay > 0:
            receipt_text += f"预付筐底: -¥{prepay:.2f}\n"
        receipt_text += f"========================\n"
        receipt_text += f"【应付总计】: ¥{final_pay:.2f}\n"
        receipt_text += f"========================"

        preview_win = tk.Toplevel(self)
        preview_win.title("🧾 纯文本小票预览")
        preview_win.withdraw()
        preview_win.configure(bg="#F4F5F4")
        preview_win.transient(self)


        txt = tk.Text(preview_win, font=("Courier", 13), bg="#FFFFFF", relief="flat", padx=15, pady=15)
        txt.insert("1.0", receipt_text)
        txt.config(state="disabled")
        txt.pack(fill=tk.BOTH, expand=True, padx=15, pady=15)

        def copy_to_clipboard():
            self.clipboard_clear()
            self.clipboard_append(receipt_text)
            messagebox.showinfo("成功", "✅ 文本已复制到剪贴板！", parent=preview_win)
            preview_win.destroy()

        ttk.Button(preview_win, text="📋 一键复制纯文本并关闭", style="Primary.TButton", command=copy_to_clipboard).pack(pady=(0, 20), padx=20, fill=tk.X)

        self.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - 380) // 2
        y = self.winfo_rooty() + (self.winfo_height() - 550) // 2
        preview_win.geometry(f"380x550+{x}+{y}")
        preview_win.deiconify()
        preview_win.grab_set()

    def preview_receipt_html(self):
        """模式 B：生成高级视觉网页小票 (保持上一版的最优排版)"""
        try:
            data = self._aggregate_receipt_data(mark_discounts=True, require_customer=True)
        except ValueError as exc:
            messagebox.showwarning('无法生成对账单', str(exc), parent=self)
            return
        if not data:
            messagebox.showwarning("提示", "当前没有可结算的订单明细！")
            return
        buyer_name, prepay, total_price, final_pay, now_str, receipt_data = data
        buyer_name = html.escape(buyer_name)
        receipt_data = {(html.escape(name), price): item for (name, price), item in receipt_data.items()}
        items_html = ""
        for idx, ((p_name, _price), d) in enumerate(receipt_data.items(), 1):
            items_html += f"""
            <div class="item">
                <div class="item-title">🥖 {idx}. {p_name}</div>
                <div class="item-detail">
                    <span class="col-price">¥{d['price']:.2f}</span>
                    <span class="col-qty">x {d['qty']}</span>
                    <span class="col-sub">¥{d['subtotal']:.2f}</span>
                </div>
            </div>
            """

        html_content = f"""
        <!DOCTYPE html>
        <html>
        <head>
        <meta charset="utf-8">
        <style>
            * {{ box-sizing: border-box; }}
            body {{ background-color: #f2f2f2; display: flex; justify-content: center; padding: 40px; font-family: -apple-system, 'Segoe UI Emoji', 'Apple Color Emoji', 'Noto Color Emoji', 'Microsoft YaHei', sans-serif; color: #333; }}
            .receipt-container {{ background-color: #fff4f5; border-radius: 20px; padding: 18px 18px 25px 18px; min-width: 450px; width: max-content; box-shadow: 0 10px 20px rgba(0,0,0,0.1); position: relative; overflow: hidden; margin: 0 auto; }}
            .receipt-inner {{ background-color: #ffffff; border-radius: 12px; padding: 20px; border: 2px dashed #ffaeb9; }}
            .header {{ text-align: center; margin-bottom: 15px; }}
            .shop-name {{ font-size: 26px; font-weight: 900; color: #6fa8dc; text-shadow: 1px 1px 0 #fff, -1px -1px 0 #fff, 1px -1px 0 #fff, -1px 1px 0 #fff, 2px 2px 0 #ffaeb9; letter-spacing: 2px; margin-bottom: 10px; }}
            .sub-title {{ font-size: 16px; font-weight: bold; color: #333; margin-bottom: 15px; }}
            .buyer-info {{ text-align: center; font-size: 22px; font-weight: bold; margin-bottom: 5px; }}
            .date-info {{ text-align: center; font-size: 14px; color: #666; margin-bottom: 15px; }}
            .divider {{ border-top: 2px dotted #ffaeb9; margin: 15px 0; position: relative; }}
            .divider::before, .divider::after {{ content: '❤'; position: absolute; top: -11px; font-size: 12px; color: #ffaeb9; }}
            .divider::before {{ left: 20%; }} .divider::after {{ right: 20%; }}
            .item {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 12px; font-size: 14.5px; gap: 15px; }}
            .item-title {{ flex: 1; text-align: left; font-weight: 500; overflow-wrap: anywhere; }}
            .item-detail {{ flex-shrink: 0; display: flex; align-items: baseline; color: #444; font-size: 14px; }}
            .col-price {{ width: 55px; text-align: right; }}
            .col-qty {{ width: 35px; text-align: center; color: #888; font-size: 13px; }}
            .col-sub {{ width: 65px; text-align: right; font-weight: bold; color: #222; }}
            .summary {{ margin-top: 20px; text-align: right; font-size: 15px; line-height: 1.6; padding-right: 5px; }}
            .total-box {{ border: 2px solid #333; border-radius: 8px; padding: 10px; text-align: center; font-size: 20px; font-weight: bold; margin-top: 15px; background-color: #fff; }}
            .decor {{ position: absolute; font-size: 20px; }}
            .decor-1 {{ top: 10px; left: 10px; }} .decor-2 {{ top: 10px; right: 10px; }}
            .decor-3 {{ bottom: 10px; left: 10px; }} .decor-4 {{ bottom: 10px; right: 10px; }}
        </style>
        </head>
        <body>
            <div class="receipt-container">
                <div class="decor decor-1">🥖</div><div class="decor decor-2">🎀</div>
                <div class="decor decor-3">✨</div><div class="decor decor-4">🎉</div>
                <div class="receipt-inner">
                    <div class="header">
                        <div class="shop-name">{self.db.shop_name if self.db.shop == "juanjuan" else "店铺一"}</div>
                        <div class="sub-title">✨ 购物对账单 ✨</div>
                        <div class="date-info">{now_str}</div>
                    </div>
                    <div class="divider"></div>
                    <div class="buyer-info">{buyer_name}</div>
                    <div class="divider" style="border-top: 2px solid #333;"></div>
                    <div class="items-list">
                        {items_html}
                    </div>
                    <div class="divider" style="border-top: 2px solid #333;"></div>
                    <div class="summary">
                        <div>商品总额: ¥{total_price:.2f}</div>
                        <div>预付筐底: -¥{prepay:.2f}</div>
                    <div class="total-box" style="margin-top: 20px;">
                        应付总计：【{buyer_name}】{final_pay:.2f}
                    </div>
                </div>
            </div>
        </body>
        </html>
        """

        try:
            fd, path = tempfile.mkstemp(suffix='.html', text=True)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(html_content)
            if not webbrowser.open(Path(path).as_uri()):
                raise RuntimeError("无法打开默认浏览器")
        except Exception as e:
            messagebox.showerror("生成错误", f"无法生成小票文件: {str(e)}")

    def export_csv(self):
        filename = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")], parent=self)
        if not filename:
            return
        def safe(value):
            value = str(value)
            return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value
        with open(filename, 'w', newline='', encoding='utf-8-sig') as stream:
            writer = csv.writer(stream)
            writer.writerow(["流水号", "客户编号", "客户名称", "商品名称", "单价", "录入时间", "发货批次"])
            for item in self.tree_checkout.get_children():
                writer.writerow([safe(x) for x in self.tree_checkout.item(item, 'values')[1:]])
        messagebox.showinfo("完成", "已导出当前查询结果", parent=self)


    def build_data_tab(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.columnconfigure(1, weight=1)
        parent.rowconfigure(1, weight=0)
        
        data_tabs = ttk.Notebook(parent, style='Data.TNotebook')
        data_tabs.grid(row=0, column=0, columnspan=2, sticky='nsew', padx=6, pady=6)
        parent.rowconfigure(0, weight=1)
        products_page = ttk.Frame(data_tabs, style='Card.TFrame')
        buyers_page = ttk.Frame(data_tabs, style='Card.TFrame')
        data_tabs.add(products_page, text='商品资料')
        data_tabs.add(buyers_page, text='客户与关联账号')
        for page in (products_page, buyers_page):
            page.rowconfigure(0, weight=1); page.columnconfigure(0, weight=1)
        frame_prod = ttk.Frame(products_page, style="Card.TFrame")
        frame_prod.grid(row=0, column=0, rowspan=2, padx=10, pady=10, sticky="nsew")
        ttk.Label(frame_prod, text="商品字库", style="Title.TLabel").pack(anchor="w", pady=10, padx=10)
        
        def update_delete_state(tree, button):
            editing_allowed = not self.sync_ui.busy and (self.local_only or self.local_demo or self.sync_gate.ready)
            button.configure(state='normal' if editing_allowed and tree.selection() else 'disabled')

        search_p_frame = tk.Frame(frame_prod, background="#FFFFFF")
        search_p_frame.pack(fill=tk.X, padx=10, pady=(0, 10))
        ttk.Label(search_p_frame, text="定位商品", background="#FFFFFF").pack(side=tk.LEFT)
        self.search_prod_data_entry = ttk.Combobox(search_p_frame, width=36, font=self.custom_font)
        self.search_prod_data_entry.pack(side=tk.LEFT, padx=(8, 12))
        self.search_prod_data_entry.bind("<KeyRelease>", self.fuzzy_search_data_product)
        self.search_prod_data_entry.bind("<<ComboboxSelected>>", self.locate_data_product)
        self.search_prod_data_entry.bind("<Return>", self.locate_data_product)

        input_p = tk.Frame(frame_prod, background="#FFFFFF")
        input_p.pack(fill=tk.X, padx=10)
        ttk.Label(input_p, text="商品编号", background="#FFFFFF").grid(row=0, column=0, sticky="w")
        ent_p_id = ttk.Entry(input_p, width=14)
        ent_p_id.grid(row=0, column=1, padx=(5, 20), pady=5, sticky="w")
        ttk.Label(input_p, text="商品名称", background="#FFFFFF").grid(row=0, column=2, sticky="w")
        ent_p_name = ttk.Entry(input_p, width=35)
        ent_p_name.grid(row=0, column=3, padx=(6, 14), sticky="w")
        ttk.Label(input_p, text="单价 ¥", background="#FFFFFF").grid(row=0, column=4, sticky="w")
        ent_p_price = ttk.Entry(input_p, width=9)
        ent_p_price.grid(row=0, column=5, padx=(6, 12), pady=5, sticky="w")

        def save_product():
            try:
                self.db.save_product(ent_p_id.get().strip().upper(), ent_p_name.get().strip(), ent_p_price.get().strip())
            except ValueError as exc:
                messagebox.showerror('未保存', str(exc), parent=self); return
            for field in (ent_p_id, ent_p_name, ent_p_price): field.delete(0, tk.END)
            self.load_products()


        def paste_from_excel():
            try: records=parse_paste(self.clipboard_get(), 'products')
            except Exception as exc:
                messagebox.showerror('未导入', str(exc), parent=self); return
            self.apply_import(records,'products')

            
        def delete_product():
            selected=self.tree_prod.selection()
            if not selected:
                messagebox.showwarning('请选择商品','先选中要删除的商品',parent=self); return
            code=self.tree_prod.item(selected[0],'values')[1]
            if not messagebox.askyesno('删除商品',f'删除未使用商品 {code}？有购买或历史操作的商品不能删除。',parent=self):return
            try:self.db.delete_product(code)
            except ValueError as exc:messagebox.showwarning('未删除',str(exc),parent=self);return
            self.load_products()


        ttk.Button(input_p, text='保存商品', style='Primary.TButton', command=save_product).grid(row=0, column=6)
        ttk.Label(input_p, text='双击列表中的商品可带入编辑', style='Muted.Card.TLabel').grid(
            row=1, column=0, columnspan=7, sticky='w', pady=(1, 4)
        )
        product_actions = ttk.Frame(frame_prod, padding=(8, 3))
        product_actions.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=(0, 8))
        ttk.Button(product_actions, text='粘贴导入商品', command=paste_from_excel).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(product_actions, text='导入商品Excel', command=lambda: self.import_excel('products')).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(product_actions, text='变更记录', command=self.show_product_import_history).pack(side=tk.LEFT)
        delete_product_button = ttk.Button(product_actions, text='删除选中商品', command=delete_product, state='disabled')
        delete_product_button.pack(side=tk.RIGHT)

        tree_p_frame = tk.Frame(frame_prod, background="#FFFFFF")
        tree_p_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        self.tree_prod = ttk.Treeview(tree_p_frame, columns=("time", "id", "name", "price"), show="headings", height=12)
        
        self.tree_prod.heading("time", text="录入时间", command=self.sort_prod_by_time)
        self.tree_prod.column("time", width=145, anchor="center")
        
        self.tree_prod.heading("id", text="商品编号", command=self.sort_prod_by_id)
        self.tree_prod.column("id", width=80, anchor="center")
        
        self.tree_prod.heading("name", text="商品名称")
        self.tree_prod.column("name", anchor="w")
        
        self.product_context_menu = tk.Menu(self.tree_prod, tearoff=False)
        self.product_context_menu.add_command(label='复制')
        self.tree_prod.bind('<Button-3>', self.product_copy_menu)
        def edit_selected_product(event):
            row = self.tree_prod.identify_row(event.y)
            if not row or self.tree_prod.identify_region(event.x, event.y) != 'cell':
                return
            _, code, name, price = self.tree_prod.item(row, 'values')
            for entry, value in zip((ent_p_id, ent_p_name, ent_p_price), (code, name, price)):
                if entry.instate(['disabled']):
                    return
                entry.delete(0, tk.END)
                entry.insert(0, value)
            ent_p_name.focus_set()

        self.tree_prod.bind('<Double-1>', edit_selected_product)
        self.tree_prod.bind('<<TreeviewSelect>>', lambda event: update_delete_state(self.tree_prod, delete_product_button))
        self.tree_prod.heading("price", text="单价")
        self.tree_prod.column("price", width=60, anchor="center")
        
        self.show_clipped_table_values(self.tree_prod)
        vsb_p = ttk.Scrollbar(tree_p_frame, orient="vertical", command=self.tree_prod.yview)
        self.tree_prod.configure(yscrollcommand=vsb_p.set)
        vsb_p.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree_prod.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        frame_buyer = ttk.Frame(buyers_page, style="Card.TFrame")
        frame_buyer.grid(row=0, column=0, rowspan=2, padx=10, pady=10, sticky="nsew")
        account_tools = ttk.Frame(frame_buyer, style='Card.TFrame')
        account_tools.pack(fill=tk.X, padx=10, pady=(10, 4))
        account_tools.columnconfigure(1, weight=1)
        account_forms = ttk.Frame(account_tools, style='Card.TFrame')
        account_forms.grid(row=0, column=0, sticky='nw')
        ttk.Label(account_forms, text="买家档案库 (主子账号管理)", style="Title.TLabel").pack(anchor="w", pady=(0, 10))
        search_b_frame = tk.Frame(account_forms, background="#FFFFFF")
        search_b_frame.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(search_b_frame, text="定位客户", background="#FFFFFF").pack(side=tk.LEFT)
        self.search_buyer_data_entry = ttk.Combobox(search_b_frame, width=36, font=self.custom_font)
        self.search_buyer_data_entry.pack(side=tk.LEFT, padx=(8, 12))
        self.search_buyer_data_entry.bind("<KeyRelease>", self.fuzzy_search_data_buyer)
        self.search_buyer_data_entry.bind("<<ComboboxSelected>>", self.locate_data_buyer)
        self.search_buyer_data_entry.bind("<Return>", self.locate_data_buyer)

        bind_frame = ttk.Frame(account_forms, style='Card.TFrame')
        bind_frame.pack(fill=tk.X, pady=(0, 4))
        linked_frame = ttk.Frame(account_tools, style='Card.TFrame')
        linked_frame.grid(row=0, column=1, sticky='new', padx=(16, 0))
        ttk.Label(linked_frame, text='已绑定账号', style='Muted.Card.TLabel').pack(anchor='w')
        self.linked_accounts = ttk.Treeview(linked_frame, columns=('master', 'child'), show='headings', height=4)
        for column, label in (('master', '主账号'), ('child', '关联账号')):
            self.linked_accounts.heading(column, text=label)
            self.linked_accounts.column(column, width=130, minwidth=60)
        linked_scroll = ttk.Scrollbar(linked_frame, orient='vertical', command=self.linked_accounts.yview)
        self.linked_accounts.configure(yscrollcommand=linked_scroll.set)
        linked_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.linked_accounts.pack(fill=tk.X, expand=True)
        self.linked_accounts_empty = ttk.Label(linked_frame, text='暂无已绑定账号', style='Muted.Card.TLabel')
        ttk.Label(bind_frame, text='账号关联', font=(self.font_family, 10, 'bold')).grid(row=0, column=0, sticky='w', padx=(0, 15))
        ttk.Label(bind_frame, text='要关联的客户编号').grid(row=0, column=1, sticky='w')
        ent_child_id = ttk.Entry(bind_frame, width=10)
        ent_child_id.grid(row=0, column=2, padx=(5, 14))
        ttk.Label(bind_frame, text='并入的主客户编号').grid(row=0, column=3, sticky='w')
        ent_master_id = ttk.Entry(bind_frame, width=10)
        ent_master_id.grid(row=0, column=4, padx=(5, 10))

        rename_frame = ttk.Frame(account_forms, style='Card.TFrame')
        rename_frame.pack(fill=tk.X)
        ttk.Label(rename_frame, text='客户改名', font=(self.font_family, 10, 'bold')).grid(row=0, column=0, sticky='w', padx=(0, 15))
        ttk.Label(rename_frame, text='客户编号').grid(row=0, column=1, sticky='w')
        ent_rename_id = ttk.Entry(rename_frame, width=10)
        ent_rename_id.grid(row=0, column=2, padx=(5, 14))
        ttk.Label(rename_frame, text='新名称').grid(row=0, column=3, sticky='w')
        ent_new_name = ttk.Entry(rename_frame, width=24)
        ent_new_name.grid(row=0, column=4, padx=(5, 10))
        ttk.Label(rename_frame, text='可点列表选客户或直接输入编号', style='Muted.Card.TLabel').grid(
            row=1, column=1, columnspan=6, sticky='w', pady=(2, 0)
        )

        def rename_and_lock_buyer():
            try:self.db.rename_buyer(ent_rename_id.get().strip(),ent_new_name.get().strip())
            except ValueError as exc:messagebox.showwarning('未更名',str(exc),parent=self);return
            ent_new_name.delete(0,tk.END);self.load_buyers()
            messagebox.showinfo('更名成功','已保留名称历史并锁定人工名称',parent=self)


        def rollback_buyer_name():
            if not messagebox.askyesno('恢复名称','恢复最近一次人工更名前的名称并解除锁定？',parent=self):return
            try:name=self.db.restore_buyer_name(ent_rename_id.get().strip())
            except ValueError as exc:messagebox.showwarning('未恢复',str(exc),parent=self);return
            self.load_buyers();messagebox.showinfo('已恢复',name,parent=self)


        def bind_account():
            try:self.db.bind_buyer(ent_child_id.get().strip(),ent_master_id.get().strip())
            except ValueError as exc:messagebox.showwarning('未关联',str(exc),parent=self);return
            ent_child_id.delete(0,tk.END);ent_master_id.delete(0,tk.END);self.load_buyers()
            messagebox.showinfo('关联成功','可通过任一关联账号查询。原有不同包裹的批次已保持区分。',parent=self)


        def unbind_account():
            try:self.db.unbind_buyer(ent_child_id.get().strip())
            except ValueError as exc:messagebox.showwarning('未解绑',str(exc),parent=self);return
            ent_child_id.delete(0,tk.END);self.load_buyers()

        
        def delete_buyer():
            selected=self.tree_buyer.selection()
            if not selected:messagebox.showwarning('请选择客户','先选中要删除的客户',parent=self);return
            code=self.tree_buyer.item(selected[0],'values')[0]
            if not messagebox.askyesno('删除客户',f'删除未使用客户 {code}？已有购买、关联或名称历史的客户会保留。',parent=self):return
            try:self.db.delete_buyer(code)
            except ValueError as exc:messagebox.showwarning('未删除',str(exc),parent=self);return
            self.load_buyers()

        
        ttk.Button(bind_frame, text='绑定账号', style='Primary.TButton', command=bind_account).grid(row=0, column=5, padx=(0, 5))
        ttk.Button(bind_frame, text='解绑为独立账号', command=unbind_account).grid(row=0, column=6)
        ttk.Button(rename_frame, text='修改并锁定', command=rename_and_lock_buyer).grid(row=0, column=5, padx=(0, 5))
        ttk.Button(rename_frame, text='恢复上次名称', command=rollback_buyer_name).grid(row=0, column=6)

        buyer_actions = self.build_buyer_import(frame_buyer)
        delete_buyer_button = ttk.Button(buyer_actions, text='删除选中客户', command=delete_buyer, state='disabled')
        delete_buyer_button.pack(side=tk.RIGHT)
        tree_b_frame = tk.Frame(frame_buyer, background="#FFFFFF")
        tree_b_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        self.tree_buyer = ttk.Treeview(tree_b_frame, columns=("id", "name", "master"), show="headings", height=12)
        
        self.tree_buyer.heading("id", text="买家编号", command=self.sort_buyer_by_id)
        self.tree_buyer.column("id", width=80, anchor="center")
        
        self.tree_buyer.heading("name", text="最新名称")
        self.tree_buyer.column("name", anchor="center")
        
        self.tree_buyer.heading("master", text="所属主编号")
        self.tree_buyer.column("master", width=80, anchor="center")
        
        def select_customer(event):
            update_delete_state(self.tree_buyer, delete_buyer_button)
            selection = self.tree_buyer.selection()
            if selection and not ent_rename_id.instate(['disabled']):
                code = self.tree_buyer.item(selection[0], 'values')[0]
                if ent_rename_id.get() != code:
                    ent_new_name.delete(0, tk.END)
                    ent_rename_id.delete(0, tk.END)
                    ent_rename_id.insert(0, code)

        self.tree_buyer.bind('<<TreeviewSelect>>', select_customer)
        self.show_clipped_table_values(self.tree_buyer)
        vsb_b = ttk.Scrollbar(tree_b_frame, orient="vertical", command=self.tree_buyer.yview)
        self.tree_buyer.configure(yscrollcommand=vsb_b.set)
        vsb_b.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree_buyer.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    def show_product_import_history(self):
        entries = (
            f'{display_time(stamp)} · 商品 {code} · 更新 {count} 件未发货商品\n'
            f'原资料：{single_line(old)} · ¥{old_price/100:.2f}\n'
            f'新资料：{new} · ¥{new_price/100:.2f}'
            for code, stamp, old, new, old_price, new_price, count in self.db.product_import_history()
        )
        self.show_change_history('商品变更记录', entries, '这台电脑暂无商品导入变更记录。')

    def show_customer_name_changes(self):
        entries = (
            f'{display_time(stamp)} · 客户 {code}\n原名称：{single_line(old)}\n新名称：{single_line(new)}'
            for code, stamp, old, new in self.db.customer_name_changes()
        )
        self.show_change_history('客户变更记录', entries, '暂无客户名称变更记录。')

    def show_change_history(self, title, entries, empty):
        from .sync_ui import show_centered_modal

        window = tk.Toplevel(self)
        window.withdraw()
        window.title(title)
        window.transient(self)
        scroll = ttk.Scrollbar(window)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        text = tk.Text(window, width=74, height=20, wrap=tk.WORD, padx=12, pady=10, yscrollcommand=scroll.set)
        text.pack(fill=tk.BOTH, expand=True)
        scroll.config(command=text.yview)
        text.insert(tk.END, '\n\n'.join(entries) or empty)
        text.config(state=tk.DISABLED)
        show_centered_modal(window, self, modal=False)

    def product_copy_menu(self, event):
        tree = self.tree_prod
        row = tree.identify_row(event.y)
        column = tree.identify_column(event.x)
        if not row or tree.identify_region(event.x, event.y) != 'cell' or column not in ('#2', '#3'):
            return
        value_index, label = (1, '复制商品编号') if column == '#2' else (2, '复制商品名称')
        value = tree.item(row, 'values')[value_index]

        def copy():
            self.clipboard_clear()
            self.clipboard_append(value)

        menu = self.product_context_menu
        menu.entryconfigure(0, label=label, command=copy)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def fuzzy_search_data_product(self, event):
        if event.keysym in ('Up', 'Down', 'Left', 'Right', 'Return', 'Escape'): return
        entry = self.search_prod_data_entry
        self.update_combobox_autocomplete(entry, self.db.search_products(entry.get()))


    def locate_data_product(self, event=None):
        """自动在表格中选中并滚动跳转到目标商品"""
        raw_val = self.search_prod_data_entry.get().strip()
        if not raw_val: return
        target_id = raw_val.split('|')[0].strip() if '|' in raw_val else raw_val
        
        for item in self.tree_prod.get_children():
            if self.tree_prod.item(item, "values")[1].upper() == target_id.upper():
                self.tree_prod.selection_set(item)
                self.tree_prod.see(item)
                return
        messagebox.showinfo("提示", "当前底库列表中未找到该商品！")

    def fuzzy_search_data_buyer(self, event):
        if event.keysym in ('Up','Down','Left','Right','Return','Escape'):return
        term=self.search_buyer_data_entry.get().strip()
        self.update_combobox_autocomplete(self.search_buyer_data_entry,self.db.search_buyers(term) if term else [])


    def locate_data_buyer(self, event=None):
        """自动在表格中选中并滚动跳转到目标买家"""
        raw_val = self.search_buyer_data_entry.get().strip()
        if not raw_val: return
        target_id = raw_val.split('|')[0].strip() if '|' in raw_val else raw_val
        
        for item in self.tree_buyer.get_children():
            if self.tree_buyer.item(item, "values")[0] == target_id:
                self.tree_buyer.selection_set(item)
                self.tree_buyer.see(item)
                return
        messagebox.showinfo("提示", "当前底库列表中未找到该买家！")

    def sort_prod_by_id(self):
        """触发：按商品编号排序"""
        if getattr(self, 'prod_sort_col', 'time') == 'id':
            self.prod_sort_desc = not getattr(self, 'prod_sort_desc', False)
        else:
            self.prod_sort_col = 'id'
            self.prod_sort_desc = False
        self.load_products()

    def sort_prod_by_time(self):
        """触发：按录入时间排序"""
        if getattr(self, 'prod_sort_col', 'time') == 'time':
            self.prod_sort_desc = not getattr(self, 'prod_sort_desc', True) # 默认开启降序，即最新在最上面
        else:
            self.prod_sort_col = 'time'
            self.prod_sort_desc = True
        self.load_products()

    def load_products(self):
        """核心大脑：带智能防呆机制的商品渲染引擎"""
        for item in self.tree_prod.get_children():
            self.tree_prod.delete(item)
            
        sort_col = getattr(self, 'prod_sort_col', 'time')
        is_desc = getattr(self, 'prod_sort_desc', True) # 打开页面默认按时间最新在前
        order_dir = "DESC" if is_desc else "ASC"
        
        with self.db.get_conn() as conn:
            if sort_col == "time":
                query = f"""
                    SELECT create_time, prod_id, prod_name, price 
                    FROM products 
                    ORDER BY (CASE WHEN create_time IS NULL OR create_time = '' THEN 1 ELSE 0 END) ASC, create_time {order_dir}
                """
            else:
                query = f"SELECT create_time, prod_id, prod_name, price FROM products ORDER BY CAST(prod_id AS INTEGER) {order_dir}, prod_id {order_dir}"
                
            for row in conn.execute(query):
                time_str = display_time(row[0])
                self.tree_prod.insert("", "end", values=(time_str, row[1], single_line(row[2]), f"{row[3]:.2f}"))

    def sort_buyer_by_id(self):
        """控制买家编号的升降序状态"""
        self.buyer_sort_desc = not getattr(self, 'buyer_sort_desc', True)
        self.load_buyers()

    def load_buyers(self):
        self.tree_buyer.delete(*self.tree_buyer.get_children())
        
        order_dir = "DESC" if getattr(self, 'buyer_sort_desc', True) else "ASC"
        
        with self.db.get_conn() as conn:
            query = f"SELECT buyer_id,buyer_name,master_id FROM buyers ORDER BY CAST(buyer_id AS INTEGER) {order_dir}, buyer_id {order_dir}"
            rows = conn.execute(query).fetchall()
        groups = Counter(row[2] for row in rows)
        names = {code: name for code, name, _ in rows}
        self.linked_accounts.delete(*self.linked_accounts.get_children())
        self.linked_accounts_empty.pack_forget()
        backgrounds = self.preferences.assign_buyer_group_backgrounds(
            master for master, count in groups.items() if count > 1
        )
        for row in rows:
            master = row[2]
            code, name, _ = row
            if code != master and master in names:
                self.linked_accounts.insert('', 'end', values=(f'{master} | {names[master]}', f'{code} | {name}'))
            if groups[master] < 2:
                self.tree_buyer.insert('', 'end', values=row)
                continue
            tag = f'linked_{master}'
            self.tree_buyer.tag_configure(tag, background=backgrounds[master])
            self.tree_buyer.insert('', 'end', values=row, tags=(tag,))
        if not self.linked_accounts.get_children():
            self.linked_accounts_empty.pack(anchor='w')
    





    
    def build_stats_tab(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(2, weight=1)
        header = ttk.Frame(parent, style='Card.TFrame')
        header.grid(row=0, column=0, sticky='ew', padx=22, pady=(16, 10))
        ttk.Label(header, text='录入数据统计', style='Title.TLabel', font=self.title_font).pack(side=tk.LEFT)
        filters = ttk.Frame(header, style='Card.TFrame')
        filters.pack(side=tk.RIGHT)
        today = datetime.datetime.now(BEIJING).date()
        self.stat_start_date = tk.StringVar(value=str(today - datetime.timedelta(days=7)))
        self.stat_end_date = tk.StringVar(value=str(today))
        for label, variable in (('开始日期', self.stat_start_date), ('结束日期', self.stat_end_date)):
            ttk.Label(filters, text=label).pack(side=tk.LEFT, padx=(10, 5))
            entry = ttk.Entry(filters, textvariable=variable, width=12)
            entry.pack(side=tk.LEFT)
            entry.bind('<Return>', lambda event: self.generate_stats_chart())
        ttk.Button(filters, text='更新统计', style='Primary.TButton',
                   command=self.generate_stats_chart).pack(side=tk.LEFT, padx=(10, 0))

        cards = tk.Frame(parent, bg='#FFFFFF')
        cards.grid(row=1, column=0, sticky='ew', padx=16, pady=(0, 8))
        self.stat_cards = {}
        for index, (key, label) in enumerate((('sales', '成交金额'), ('count', '录入件数'), ('peak', '单日峰值'))):
            cards.columnconfigure(index, weight=1, uniform='metrics')
            card = tk.Frame(cards, background='#F3F1FC', padx=14, pady=7)
            card.grid(row=0, column=index, sticky='ew', padx=6)
            tk.Label(card, text=label, bg='#F3F1FC', fg='#5E6077', font=self.custom_font).pack(anchor='w')
            metric = tk.Label(card, text='—', bg='#F3F1FC', fg='#362877', font=(self.font_family, 17, 'bold'))
            metric.pack(anchor='w')
            self.stat_cards[key] = metric

        chart = ttk.Frame(parent, style='Card.TFrame')
        chart.grid(row=2, column=0, padx=22, pady=(0, 10), sticky='nsew')
        chart.columnconfigure(0, weight=1)
        chart.rowconfigure(1, weight=1)
        legend = ttk.Frame(chart, style='Card.TFrame')
        legend.grid(row=0, column=0, sticky='ew', pady=(2, 4))
        ttk.Label(legend, text='每日成交趋势', font=(self.font_family, 12, 'bold')).pack(side=tk.LEFT)
        ttk.Label(legend, text='● 成交金额', foreground='#5142A5').pack(side=tk.LEFT, padx=(14, 10))
        ttk.Label(legend, text='● 有效日增长（单日成交 > ¥200）', foreground='#14725D').pack(side=tk.LEFT)
        self.stat_hover = tk.StringVar(value='点击日期柱查看当天明细')
        ttk.Label(chart, textvariable=self.stat_hover, style='Muted.Card.TLabel').grid(row=3, column=0, sticky='w')
        self.chart_canvas = tk.Canvas(chart, bg='#FFFFFF', highlightthickness=1, highlightbackground='#DCDDEC')
        self.chart_canvas.grid(row=1, column=0, sticky='nsew')
        scrollbar = ttk.Scrollbar(chart, orient='horizontal', command=self.chart_canvas.xview)
        scrollbar.grid(row=2, column=0, sticky='ew')
        self.chart_canvas.configure(xscrollcommand=scrollbar.set)
        self._stats_chart_data = None
        self.chart_canvas.bind('<Configure>', self.resize_stats_chart)
        self.chart_canvas.tag_bind('bar', '<Button-1>', self.on_bar_click)

    def resize_stats_chart(self, event):
        if self._stats_chart_data is not None:
            self._draw_native_canvas_chart(*self._stats_chart_data)

    def generate_stats_chart(self):
        try:
            start = datetime.date.fromisoformat(self.stat_start_date.get().strip())
            end = datetime.date.fromisoformat(self.stat_end_date.get().strip())
            if start > end:
                raise ValueError
        except ValueError:
            messagebox.showwarning('日期错误', '请输入有效的起止日期，例如 2026-11-22。开始日期不能晚于结束日期。', parent=self)
            return

        days = [start + datetime.timedelta(days=offset) for offset in range((end - start).days + 1)]
        daily = dict.fromkeys(days, 0)
        count = 0
        with self.db.get_conn() as conn:
            for stamp, price in conn.execute('SELECT create_time, price_cents FROM orders'):
                if not stamp:
                    continue
                try:
                    day = beijing_time(stamp).date()
                except ValueError:
                    continue
                if day in daily:
                    daily[day] += price
                    count += 1
        amounts = [daily[day] / 100 for day in days]
        rates = []
        previous = None
        for value in amounts:
            rates.append(None if value <= 200 else 0.0 if previous is None else (value - previous) / previous * 100)
            if value > 200:
                previous = value
        self.stat_cards['sales'].config(text=f'¥{sum(daily.values())/100:,.2f}')
        self.stat_cards['count'].config(text=f'{count:,} 件')
        self.stat_cards['peak'].config(text=f'¥{max(amounts):,.2f}')
        self._stats_chart_data = ([day.isoformat() for day in days], amounts, rates)
        self.chart_canvas.xview_moveto(0)
        self._draw_native_canvas_chart(*self._stats_chart_data)

    def _draw_native_canvas_chart(self, dates, amounts, rates):
        chart = self.chart_canvas
        chart.delete('all')
        height = max(chart.winfo_height(), 150)
        left, top, right, bottom = 80, 22, 65, height - 33
        width = max(chart.winfo_width(), left + right + 57 * len(dates))
        chart.configure(scrollregion=(0, 0, width, height))
        span = max(1, bottom - top)
        max_amount = max(amounts) or 100
        extent = max((abs(rate) for rate in rates if rate is not None), default=0) or 100
        step = (width - left - right) / len(dates)

        has_growth = any(rate is not None for rate in rates)
        for index in range(5):
            fraction = index / 4
            y = bottom - fraction * span
            chart.create_line(left, y, width-right, y, fill='#E8E7F1')
            chart.create_text(left-9, y, text=f'{fraction*max_amount:,.0f}', anchor='e', fill='#5E6077')
            if has_growth:
                chart.create_text(width-right+8, y, text=f'{(fraction*2-1)*extent:+.0f}%', anchor='w', fill='#14725D')

        points = []
        for index, (date, amount, rate) in enumerate(zip(dates, amounts, rates)):
            x = left + (index + 0.5) * step
            half_bar = min(28, step * 0.28)
            y = bottom - max(2, amount / max_amount * span)
            bar = chart.create_rectangle(x-half_bar, y, x+half_bar, bottom,
                                         fill='#7464CD', outline='', tags=('bar', date))
            chart.create_text(x, bottom+17, text=date[5:], fill='#5E6077')
            if rate is not None:
                points.append((x, bottom - (rate / extent + 1) * span / 2))
            summary = f'{date} · 成交 ¥{amount:,.2f}'
            if rate is not None:
                summary += f' · 有效日增长 {rate:+.1f}%'
            chart.tag_bind(bar, '<Enter>', lambda event, bar=bar, text=summary: (
                chart.itemconfigure(bar, fill='#5142A5'), chart.configure(cursor='hand2'), self.stat_hover.set(text)
            ))
            chart.tag_bind(bar, '<Leave>', lambda event, bar=bar: (
                chart.itemconfigure(bar, fill='#7464CD'), chart.configure(cursor=''),
                self.stat_hover.set('点击日期柱查看当天明细')
            ))
        if len(points) > 1:
            chart.create_line(*(coordinate for point in points for coordinate in point),
                              fill='#14725D', width=2, state='disabled')
        for x, y in points:
            chart.create_oval(x-3, y-3, x+3, y+3, fill='#14725D', outline='', state='disabled')

    def on_bar_click(self, event):
        """侦听图表点击事件，提取被点击柱子的日期"""
        item = self.chart_canvas.find_withtag("current")
        if item:
            tags = self.chart_canvas.gettags(item[0])
            if "bar" in tags and len(tags) >= 2:
                target_date_str = tags[1]
                self.show_daily_detail(target_date_str)

    def show_daily_detail(self, date_str):
        """【下钻弹窗】：提取并展示指定营业日的全部订单明细"""
        detail_win = tk.Toplevel(self)
        detail_win.title(f"📅 营业明细 - {date_str} (按录入自然日)")
        detail_win.geometry("900x550")
        detail_win.transient(self) # 保持在主窗口之上
        
        columns = ("order_id", "buyer", "product", "price", "actual_time", "batch")
        tree = ttk.Treeview(detail_win, columns=columns, show="headings", style="Treeview")
        
        tree.heading("order_id", text="流水号")
        tree.heading("buyer", text="买家昵称")
        tree.heading("product", text="购买明细")
        tree.heading("price", text="单价 (¥)")
        tree.heading("actual_time", text="录入时间")
        tree.heading("batch", text="发货状态")
        
        tree.column("order_id", width=70, anchor="center")
        tree.column("buyer", width=140, anchor="center")
        tree.column("product", width=250, anchor="w")
        tree.column("price", width=70, anchor="center")
        tree.column("actual_time", width=160, anchor="center")
        tree.column("batch", width=80, anchor="center")
        
        self.show_clipped_table_values(tree)
        bottom_frame = tk.Frame(detail_win, bg="#F4F5F4")
        bottom_frame.pack(fill=tk.X, side=tk.BOTTOM, padx=15, pady=10)

        vsb = ttk.Scrollbar(detail_win, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side=tk.RIGHT, fill=tk.Y, pady=10)
        tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=15, pady=10)

        target_date = datetime.datetime.strptime(date_str, "%Y-%m-%d").date()
        total_amt = 0.0
        
        with self.db.get_conn() as conn:
            query = '''
                SELECT o.order_id, b.buyer_name, o.prod_name, o.price_cents / 100.0, o.create_time, o.batch_num
                FROM orders o
                JOIN buyers b ON o.buyer_id = b.buyer_id
                JOIN products p ON o.prod_id = p.prod_id
                ORDER BY o.order_id DESC
            '''
            for row in conn.execute(query):
                time_str = row[4]
                if not time_str: continue
                
                try:
                    dt = beijing_time(time_str)
                except ValueError:
                    continue
                
                business_date = dt.date()
                
                if business_date == target_date:
                    batch_str = "未发货" if (row[5] == 0 or row[5] is None) else f"批次 {row[5]}"
                    price = float(row[3])
                    total_amt += price
                    tree.insert("", "end", values=(row[0], single_line(row[1]), single_line(row[2]), f"{price:.2f}", display_time(time_str), batch_str))

        ttk.Label(bottom_frame, text=f"💰 【{date_str}】营业总计：¥ {total_amt:.2f}", font=(self.font_family, 16, "bold"), foreground="#D9001B").pack(side=tk.RIGHT)
    
    def on_tab_changed(self, event):
        """Tab 切换时自动拉取最新数据库数据"""
        active = event.widget.index('current')
        for index, button in enumerate(self.navigation_buttons):
            button.state(['selected' if index == active else '!selected'])
        tab = event.widget.tab("current")["text"]
        if "结算" in tab:
            self.load_checkout_data()
        elif "基础数据" in tab:
            self.load_products()
            self.load_buyers()
        elif "扫码" in tab:
            self.scan_entry.focus() # 回到工作台自动获取焦点
        elif "看板" in tab:
            self.generate_stats_chart() # 自动刷新统计大屏

    def build_buyer_import(self, parent):
        bar = ttk.Frame(parent)
        bar.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=8)
        ttk.Button(bar, text="新增客户 / 粘贴客户", command=lambda: self.import_records("customers")).pack(side=tk.LEFT)
        ttk.Button(bar, text="导入客户Excel", command=lambda: self.import_excel("customers")).pack(side=tk.LEFT, padx=5)
        ttk.Button(bar, text="变更记录", command=self.show_customer_name_changes).pack(side=tk.LEFT, padx=5)
        return bar

    def import_records(self, kind):
        dialog=tk.Toplevel(self);dialog.title('客户建档');dialog.geometry('560x360');dialog.transient(self);dialog.grab_set()
        ttk.Label(dialog,text='从Excel复制两列：客户名称、客户编号（可含表头）',padding=12).pack()
        field=tk.Text(dialog,height=12);field.pack(fill=tk.BOTH,expand=True,padx=15)
        def submit():
            try:records=parse_paste(field.get('1.0','end'),kind)
            except Exception as exc:messagebox.showerror('整批未导入',str(exc),parent=dialog);return
            if self.apply_import(records,kind):dialog.destroy()
        ttk.Button(dialog,text='导入客户',command=submit,style='Primary.TButton').pack(pady=12)


    def import_excel(self, kind):
        filename = filedialog.askopenfilename(filetypes=[("Excel", "*.xlsx")], parent=self)
        if not filename:
            return
        try:
            report = normalize(Path(filename), kind)
            if report['errors']:
                raise ValueError("\n".join(f"第{x['excel_row']}行：{x['message']}" for x in report['errors'][:15]))
            self.apply_import(report['rows'], kind)
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc), parent=self)

    def apply_import(self, rows, kind):
        try:
            changed, unchanged = self.db.import_records(rows, kind)
        except Exception as exc:
            self.runtime_log.write('批量导入', False)
            messagebox.showerror('整批未导入', str(exc), parent=self)
            return False
        self.runtime_log.write('批量导入', summary=f'新增或更新 {changed} 条，未变化 {unchanged} 条')
        self.load_buyers(); self.load_products()
        messagebox.showinfo('导入完成', f'新增或更新 {changed} 条，未变化 {unchanged} 条', parent=self)
        return True


    def set_editing(self, enabled):
        if enabled:
            for widget, state in list(self._disabled_widgets.items()):
                try: widget.configure(state=state)
                except tk.TclError: pass
            self._disabled_widgets.clear()
            return
        def visit(parent):
            for widget in parent.winfo_children():
                try:
                    state = widget.cget('state')
                    if widget not in self._disabled_widgets:
                        self._disabled_widgets[widget] = state
                    widget.configure(state='disabled')
                except tk.TclError: pass
                visit(widget)
        visit(self.notebook)

    def show_shipping_reminder(self):
        if self.shipping_reminder_shown:
            return
        self.shipping_reminder_shown = True
        messagebox.showinfo('发货检查提醒', '请检查是否有客户待发货。可在「结算与发货」核对待发货订单和最近发货记录。', parent=self)

    def startup_gate(self):
        if self.local_only:
            self.show_shipping_reminder()
            return
        if self.local_demo:
            messagebox.showwarning("仅供本地模拟测试", "本窗口不会下载或上传数据，禁止用于正式双机作业。", parent=self)
            self.show_shipping_reminder()
            return
        self.sync_ui.start('启动')

    def sync_alert(self, context):
        if self.local_only:
            return
        if self.local_demo:
            messagebox.showwarning('本地模拟测试', '本地测试模式不连接云端，未进行同步。', parent=self)
            return
        self.sync_ui.start(context)

    def request_close(self):
        if self.local_only:
            self.destroy()
            return
        if self.sync_ui.busy:
            self.bell()
            return
        if self.local_demo:
            messagebox.showwarning("本地测试退出 · 未同步", "本次为本地模拟测试，没有上传云端。数据仅保存在本机。", parent=self)
            self.sync_ui.start('退出')
            return
        self.sync_ui.start('退出')

    def destroy(self):
        if hasattr(self, 'runtime_log'):
            self.runtime_log.write('退出程序')
        for field in ('_startup_job', '_status_job', '_initial_backup_job', '_backup_job'):
            job = getattr(self, field, None)
            if job:
                self.after_cancel(job)
        if hasattr(self, 'speech'):
            self.speech.close()
        super().destroy()

    def show_order_detail(self, event=None):
        if event is not None and self.tree_checkout.identify_column(event.x) == '#1':
            return
        selected = self.tree_checkout.selection()
        if not selected:
            return
        order_id = self.tree_checkout.item(selected[0], 'values')[1]
        with self.db.get_conn() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute('SELECT o.*,b.buyer_name FROM orders o JOIN buyers b ON b.buyer_id=o.buyer_id WHERE o.order_id=?', (order_id,)).fetchone()
        if not row:
            return
        messagebox.showinfo('录入明细', f"客户：[{row['buyer_id']}] {row['buyer_name']}\n商品：[{row['prod_id']}] {row['prod_name']}\n原价：¥{row['original_price_cents']/100:.2f}\n成交价：¥{row['price_cents']/100:.2f}\n折扣原因：{row['discount_reason'] or '无'}\n录入时间：{display_time(row['create_time'])}\n发货批次：{row['batch_num'] or '未发货'}", parent=self)
