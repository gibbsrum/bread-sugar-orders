"""程序内操作指南。"""
import tkinter as tk
from tkinter import ttk


SECTIONS = (
    ('开始使用', (
        '正式版从 Launch-Production.cmd 启动。首次使用时，将设备编号交给管理员获取授权码，输入后等待启动同步完成。离线预览可用来练习，操作只写到测试副本。',
        '顶部显示本机与云端版本时间，以及上传、下载和备份状态。本机版本时间会在业务数据修改或应用较新的云端版本时变化。',
    )),
    ('扫码与补录', (
        '配对模式先扫商品，再扫客户。商品编号不区分大小写；客户编号保留前导零。例如先扫 A12，再扫 001，系统为 001 录入一件 A12。',
        '连续模式会锁定商品，可依次扫多位客户。换商品前先取消待配对。同一组合紧接着再次录入时，核对后点击「确认再录一件」。',
        '无扫码枪时用手动补录搜索商品和客户。录错可撤销最近录入；已发货的订单先撤销发货批次。按钮旁显示当前快捷键，可在「快捷键与语音」里修改。',
    )),
    ('单品与全场折扣', (
        '单品快速折扣需先选择商品，再填成交价和原因，可只用一次或持续用于该商品。',
        '全场折扣输入 8.5 即按原价的 85% 成交。启用后扫码和手动补录均适用，界面会持续提醒。清除或退出后恢复正常计价，已录入的订单金额保留。',
    )),
    ('结算与发货', (
        '先选定具体客户，再按商品、发货状态或批次筛选。筐底是已预付的金额，从商品总额中扣除。文字对账单可以复制，图文对账单在浏览器打开，折价商品以「（折）」标注。',
        '勾选列可逐件选择，也可先点起点，再按住 Shift 点击终点。终点未勾选时选中范围，已勾选时取消范围。已发货的行会跳过。',
        '例：客户有五件待发货，只勾两件后点「发货选中商品」，其余三件仍待发货。「全单发货」处理整组未发货明细，不受当前商品筛选影响。',
    )),
    ('基础资料与关联', (
        '商品资料支持单条建档、批量导入和搜索定位。右键点击商品编号或名称可分别复制完整文本。客户支持新增、粘贴和 Excel 导入。',
        '例：客户 021 和 087 是同一买家，可将 087 绑定到主编号 021。两个账号使用相同底色，结算搜任一编号都能查到整组订单。需要分开时使用「解绑恢复独立」。',
    )),
    ('如何读统计看板', (
        '输入起止日期后点「更新统计」。按北京时间的录入自然日统计实际成交价；已发货和未发货明细均计入。点日期柱可查当日明细，日期较多时可横向滚动。',
        '有效日增长只比较单日成交超过 ¥200 的日期。例如周一 ¥300、周二 ¥150、周三 ¥450，则周三比周一增长 50%。周二仍显示成交金额，但不参与增长折线。',
    )),
    ('同步、备份与升级', (
        '正式版会在启动、退出及手动点击「同步数据」时同步。换电脑时，先确认当前电脑上传成功并退出，再打开另一台等待下载成功。',
        '若同步异常，按提示重试或检查授权。选择保留未同步数据退出后，先在原电脑完成上传，等确认成功再换机。',
        '「本地备份」可立即备份、验证、打开最近备份或更换目录。升级时先同步并退出旧版，再完整解压新版，从正式启动器打开。',
    )),
)


def build_help_page(parent, font_family, body_font):
    parent.columnconfigure(1, weight=1)
    parent.rowconfigure(1, weight=1)
    ttk.Label(parent, text='使用说明', style='Title.TLabel', font=(font_family, 18, 'bold')).grid(
        row=0, column=0, columnspan=2, sticky='w', padx=22, pady=(16, 10)
    )
    navigation = ttk.Frame(parent, style='Card.TFrame')
    navigation.grid(row=1, column=0, sticky='ns', padx=(22, 10), pady=(0, 16))
    panel = ttk.Frame(parent, style='Card.TFrame')
    panel.grid(row=1, column=1, sticky='nsew', padx=(0, 22), pady=(0, 16))
    scrollbar = ttk.Scrollbar(panel)
    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    guide = tk.Text(panel, wrap=tk.WORD, relief='flat', bg='#F7F7FC', fg='#202134',
                    padx=24, pady=18, font=body_font, yscrollcommand=scrollbar.set)
    guide.pack(fill=tk.BOTH, expand=True)
    scrollbar.config(command=guide.yview)
    guide.tag_configure('heading', font=(font_family, 15, 'bold'), foreground='#5142A5', spacing3=8)
    guide.tag_configure('paragraph', spacing2=3, spacing3=8)
    for index, (heading, paragraphs) in enumerate(SECTIONS):
        mark = f'chapter_{index}'
        guide.mark_set(mark, 'end-1c')
        guide.mark_gravity(mark, tk.LEFT)
        guide.insert(tk.END, heading + '\n', 'heading')
        for paragraph in paragraphs:
            guide.insert(tk.END, paragraph + '\n', 'paragraph')
        guide.insert(tk.END, '\n')
        ttk.Button(navigation, text=heading, command=lambda chapter=mark: guide.yview(chapter)).pack(fill=tk.X, pady=(0, 5))
    guide.configure(state=tk.DISABLED)
