"""一致本地备份：SQLite、可读CSV、完全离线HTML、完整性清单。"""
import csv
import hashlib
import html
import json
import shutil
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from .core import TransactionConnection
from .time_display import display_time
from .snapshot import TABLES, export, validate

LABELS = {
 'products': ('商品资料', ['商品编号','商品名称','标准价','建档时间']),
 'buyers': ('客户资料', ['客户编号','客户名称','关联主编号','名称锁定']),
 'orders': ('购买明细', ['记录编号','客户编号','商品编号','录入时间','发货批次','成交商品名称','成交价（元）','原价（元）','折扣原因']),
 'entry_audit': ('操作记录', ['记录编号','操作','购买记录编号','记录内容','记录时间']),
 'buyer_history_log': ('名称历史', ['记录编号','客户编号','修改前名称','修改后名称','修改时间'])}
DB_FILE = '完整数据库.sqlite3'
VIEW_FILE = '打开查看.html'


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def csv_cell(value, identifier=False):
    if isinstance(value, str):
        if identifier and value.isdigit(): return "'"+value
        if value.lstrip().startswith(('=', '+', '-', '@')): return "'"+value
    return value


def create_bundle(db, destination, reason='自动', clock=None):
    stamp = clock or datetime.now(timezone.utc)
    root = Path(destination).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    id_ = stamp.astimezone().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
    staging, finished = root/('.pending-'+id_), root/id_
    staging.mkdir()
    try:
        db.backup(staging/DB_FILE)
        with sqlite3.connect(staging/DB_FILE, factory=TransactionConnection) as conn:
            if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or conn.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('备份数据库校验失败')
            doc = validate(export(conn))
            cursor = conn.execute('SELECT * FROM sync_state WHERE id=1')
            sync = dict(zip([c[0] for c in cursor.description], cursor.fetchone()))
        counts = {name: len(rows) for name, rows in doc['tables'].items()}
        total = sum(row[6] for row in doc['tables']['orders'])
        sections = []
        files = [DB_FILE]
        for name, columns in TABLES.items():
            title, labels = LABELS[name]
            rows = doc['tables'][name]
            displayed = [list(row) for row in rows]
            for row in displayed:
                if name=='orders':row[6],row[7]=f'{row[6]/100:.2f}',f'{row[7]/100:.2f}'
                if name=='entry_audit':row[1]={'create':'录入','undo':'撤销录入','ship':'发货','unship':'撤销发货','move':'账号调整','delete':'移除','restore':'恢复'}.get(row[1],row[1])
            filename = title+'.csv'
            with (staging/filename).open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.writer(stream); writer.writerow(labels)
                for row in displayed:
                    writer.writerow([csv_cell(value, columns[i] in ('prod_id','buyer_id','master_id')) for i,value in enumerate(row)])
            files.append(filename)
            headers = ''.join('<th>'+html.escape(label)+'</th>' for label in labels)
            body = ''.join('<tr>'+''.join('<td>'+html.escape(display_time(v) if column in ('create_time', 'modify_time', 'recorded_at') else str(v))+'</td>' for column, v in zip(columns, row))+'</tr>' for row in displayed)
            sections.append(f'<section id="{name}"><h2>{title} · {len(rows)} 条</h2><div class="scroll"><table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></div></section>')
        links = ' '.join(f'<a href="#{name}">{LABELS[name][0]}</a>' for name in TABLES)
        shown = display_time(stamp)
        content = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'none'; base-uri 'none'; form-action 'none'">
<title>{db.shop_name} · 本地备份</title><style>
body{{margin:0;background:#f4f5f2;color:#293d34;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif}}main{{max-width:1400px;margin:auto;padding:32px}}h1{{margin:0}}.card,section{{background:white;padding:24px;margin:20px 0;border-radius:12px}}nav a{{display:inline-block;padding:6px 16px;color:#356450}}.scroll{{overflow:auto;max-height:65vh}}table{{border-collapse:collapse;width:100%;white-space:pre-wrap;overflow-wrap:anywhere}}th,td{{border-bottom:1px solid #e4e9e2;padding:10px;text-align:left;vertical-align:top;min-width:80px}}th{{position:sticky;top:0;background:#edf3ec}}small{{color:#637167}}.amount{{font-size:24px;font-weight:700}}
</style><main><h1>{db.shop_name} · 本地备份</h1><small>完全离线可读 · 不会连接云端或修改数据</small><div class="card">备份时间：{html.escape(shown)}<br>购买明细：{counts['orders']} 件<br><span class="amount">商品成交金额：¥{total/100:.2f}</span><br>最近上传成功：{html.escape(display_time(sync['last_upload'], '从未'))}<br>最近下载成功：{html.escape(display_time(sync['last_download'], '从未'))}<br>云端版本：{sync['cloud_revision']} · 本地待上传变更：{sync['local_revision']-sync['uploaded_revision']}<p>可使用浏览器查找（Ctrl+F / ⌘F）核对名称与编号。金额列以元显示。CSV对纯数字编号加前导单引号，防止Excel丢失前导零；本页显示原始编号。</p></div><nav>{links}</nav>{''.join(sections)}</main></html>'''
        (staging/VIEW_FILE).write_text(content, encoding='utf-8'); files.append(VIEW_FILE)
        manifest = {'shop':db.shop,'shop_name':db.shop_name,'format':1,'created_at':stamp.isoformat(),'reason':reason,'counts':counts,'total_cents':total,
                    'sync':sync,'files':{name:digest(staging/name) for name in files}}
        (staging/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        verify_bundle(staging)
        staging.rename(finished)
        return finished
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def verify_bundle(folder, shop=None):
    folder = Path(folder)
    manifest = json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    if shop is not None and manifest.get('shop', 'bread') != shop:
        raise ValueError('备份所属店铺与当前店铺不一致')
    expected = {DB_FILE, VIEW_FILE} | {labels[0]+'.csv' for labels in LABELS.values()}
    if manifest.get('format') != 1 or set(manifest.get('files',{})) != expected:
        raise ValueError('备份清单结构错误')
    for name, checksum in manifest['files'].items():
        path = folder/name
        if path.is_symlink() or not path.is_file() or digest(path) != checksum:
            raise ValueError('备份文件缺失或校验失败：'+name)
    with sqlite3.connect((folder/DB_FILE).resolve().as_uri()+'?mode=ro',uri=True,factory=TransactionConnection) as conn:
        if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or conn.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('备份数据库完整性错误')
        doc = validate(export(conn))
        if {name:len(rows) for name,rows in doc['tables'].items()} != manifest['counts'] or sum(r[6] for r in doc['tables']['orders']) != manifest['total_cents']:
            raise ValueError('备份数量或金额不一致')
    return manifest
