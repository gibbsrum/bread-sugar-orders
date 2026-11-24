"""将发货、关联、导入与纠错约束集中到SQLite事务中。"""
import json
from contextlib import nullcontext
from datetime import datetime

ORDER_COLUMNS=('order_id','buyer_id','prod_id','create_time','batch_num','prod_name','price_cents','original_price_cents','discount_reason')
ACTIONS=('create','undo','ship','unship','move','delete','restore')


def stamp():return datetime.now().astimezone().isoformat(timespec='seconds')


def rows(conn, sql, args=()):
    cursor=conn.execute(sql,args)
    return [dict(zip([c[0] for c in cursor.description],row)) for row in cursor.fetchall()]


class BusinessRules:
    def resolve_group(self, term, conn=None):
        term=str(term).split('|')[0].strip()
        if not term:raise ValueError('请先选定具体客户编号')
        with (self.get_conn() if conn is None else nullcontext(conn)) as cx:
            exact=cx.execute('SELECT master_id FROM buyers WHERE buyer_id=?',(term,)).fetchone()
            if exact:master=exact[0]
            else:
                matches=cx.execute('''SELECT DISTINCT b.master_id FROM buyers b WHERE b.buyer_name LIKE ? COLLATE NOCASE OR EXISTS(SELECT 1 FROM buyer_history_log h WHERE h.buyer_id=b.buyer_id AND (h.old_name LIKE ? COLLATE NOCASE OR h.new_name LIKE ? COLLATE NOCASE))''',('%'+term+'%',)*3).fetchall()
                if len(matches)!=1:raise ValueError('名称对应多个客户或未找到客户，请从联想列表选择具体编号')
                master=matches[0][0]
            root=cx.execute('SELECT master_id FROM buyers WHERE buyer_id=?',(master,)).fetchone()
            if not root or root[0]!=master:raise ValueError('账号关联结构异常，请先核查关联资料')
            return master

    def _audit(self, conn, action, order_id, payload):
        conn.execute('INSERT INTO entry_audit(action,order_id,payload,recorded_at) VALUES(?,?,?,?)',
                     (action,order_id,json.dumps(payload,ensure_ascii=False,separators=(',',':')),stamp()))

    def _next_batch(self, conn, master):
        current=conn.execute('SELECT COALESCE(MAX(o.batch_num),0) FROM orders o JOIN buyers b ON b.buyer_id=o.buyer_id WHERE b.master_id=?',(master,)).fetchone()[0]
        audit=conn.execute('''SELECT COALESCE(MAX(MAX(COALESCE(json_extract(payload,'$.old_batch'),0),COALESCE(json_extract(payload,'$.new_batch'),0))),0)
            FROM entry_audit WHERE json_extract(payload,'$.buyer_id') IN (SELECT buyer_id FROM buyers WHERE master_id=?)''',(master,)).fetchone()[0]
        maximum=max(int(current),int(audit))
        if maximum>=1000000000:raise ValueError('发货批次编号异常，请先核查记录')
        return maximum+1

    def ship(self, customer, order_ids=None):
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            master=self.resolve_group(customer,conn)
            selected=rows(conn,'SELECT o.* FROM orders o JOIN buyers b ON b.buyer_id=o.buyer_id WHERE b.master_id=? AND o.batch_num=0',(master,))
            if order_ids is not None:
                wanted={int(v) for v in order_ids}
                if not wanted or not wanted.issubset({r['order_id'] for r in selected}):
                    raise ValueError('选中明细已变化、已发货或不属于该客户，未执行发货')
                selected=[r for r in selected if r['order_id'] in wanted]
            if not selected:raise ValueError('该客户没有未发货商品')
            batch=self._next_batch(conn,master)
            for row in selected:
                self._audit(conn,'ship',row['order_id'],dict(row,old_batch=0,new_batch=batch))
                conn.execute('UPDATE orders SET batch_num=? WHERE order_id=? AND batch_num=0',(batch,row['order_id']))
            return batch,len(selected)

    def batch_rows(self, customer, batch):
        with self.get_conn() as conn:
            master=self.resolve_group(customer,conn)
            return rows(conn,'SELECT o.* FROM orders o JOIN buyers b ON b.buyer_id=o.buyer_id WHERE b.master_id=? AND o.batch_num=?',(master,int(batch)))

    def recent_shipments(self, limit=50):
        with self.get_conn() as conn:
            records = conn.execute("""
                WITH latest_ship AS (
                    SELECT order_id, MAX(id) AS event_id
                    FROM entry_audit WHERE action='ship' GROUP BY order_id
                )
                SELECT root.buyer_id, root.buyer_name, o.batch_num,
                       a.recorded_at, o.order_id, b.buyer_id, b.buyer_name,
                       o.prod_name, o.price_cents
                FROM orders o
                JOIN buyers b ON b.buyer_id=o.buyer_id
                JOIN buyers root ON root.buyer_id=b.master_id
                LEFT JOIN latest_ship s ON s.order_id=o.order_id
                LEFT JOIN entry_audit a ON a.id=s.event_id
                WHERE o.batch_num>0
                ORDER BY julianday(a.recorded_at) DESC, a.id DESC, o.order_id DESC
            """)
            batches = {}
            for master, customer, batch, shipped_at, *detail in records:
                key = master, batch
                if key not in batches:
                    if len(batches) >= limit:
                        continue
                    batches[key] = (master, customer, batch, shipped_at, [])
                batches[key][-1].append(detail)
            return list(batches.values())

    def unship(self, customer, batch):
        batch=int(batch)
        if batch<=0:raise ValueError('请选择一个具体发货批次')
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            master=self.resolve_group(customer,conn)
            selected=rows(conn,'SELECT o.* FROM orders o JOIN buyers b ON b.buyer_id=o.buyer_id WHERE b.master_id=? AND o.batch_num=?',(master,batch))
            if not selected:raise ValueError('该批次没有商品，未执行撤销')
            for row in selected:
                self._audit(conn,'unship',row['order_id'],dict(row,old_batch=batch,new_batch=0))
                conn.execute('UPDATE orders SET batch_num=0 WHERE order_id=?',(row['order_id'],))
            return len(selected)

    def bind_buyer(self, child, target):
        child,target=child.strip(),target.strip()
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current=conn.execute('SELECT master_id FROM buyers WHERE buyer_id=?',(child,)).fetchone()
            if not current:raise ValueError('找不到待关联客户')
            # Target must be an exact account; canonicalize to its root.
            if not conn.execute('SELECT 1 FROM buyers WHERE buyer_id=?',(target,)).fetchone():raise ValueError('找不到目标客户编号')
            root=self.resolve_group(target,conn)
            if current[0]==root:raise ValueError('这些账号已在同一组，不重复关联')
            members=[r[0] for r in conn.execute('SELECT buyer_id FROM buyers WHERE master_id=?',(child,))] if current[0]==child else [child]
            placeholders=','.join('?' for _ in members)
            affected=rows(conn,f'SELECT * FROM orders WHERE buyer_id IN ({placeholders}) AND batch_num>0',members)
            next_batch=self._next_batch(conn,root)
            mapping={old:next_batch+i for i,old in enumerate(sorted({r['batch_num'] for r in affected}))}
            for row in affected:
                updated=mapping[row['batch_num']]
                self._audit(conn,'move',row['order_id'],dict(row,old_batch=row['batch_num'],new_batch=updated,from_group=current[0],to_group=root))
                conn.execute('UPDATE orders SET batch_num=? WHERE order_id=?',(updated,row['order_id']))
            conn.execute(f'UPDATE buyers SET master_id=? WHERE buyer_id IN ({placeholders})',(root,*members))
            return len(members)

    def unbind_buyer(self, code):
        code=code.strip()
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            master=self.resolve_group(code,conn)
            if master==code:raise ValueError('该账号已是独立主编号，无需解绑')
            conn.execute('UPDATE buyers SET master_id=buyer_id WHERE buyer_id=?',(code,))

    def rename_buyer(self, code, name):
        if not name.strip() or len(name.strip())>200:raise ValueError('名称须为1至200字')
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute('SELECT buyer_name FROM buyers WHERE buyer_id=?',(code,)).fetchone()
            if not row:raise ValueError('客户不存在')
            conn.execute('INSERT INTO buyer_history_log(buyer_id,old_name,new_name,modify_time) VALUES(?,?,?,?)',(code,row[0],name.strip(),stamp()))
            conn.execute('UPDATE buyers SET buyer_name=?,is_manual=1 WHERE buyer_id=?',(name.strip(),code))

    def restore_buyer_name(self, code):
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute('SELECT buyer_name,is_manual FROM buyers WHERE buyer_id=?',(code,)).fetchone()
            old=conn.execute('SELECT old_name FROM buyer_history_log WHERE buyer_id=? ORDER BY log_id DESC LIMIT 1',(code,)).fetchone()
            if not row or not row[1] or not old:raise ValueError('该客户没有可恢复的人工更名')
            conn.execute('INSERT INTO buyer_history_log(buyer_id,old_name,new_name,modify_time) VALUES(?,?,?,?)',(code,row[0],old[0],stamp()))
            conn.execute('UPDATE buyers SET buyer_name=?,is_manual=0 WHERE buyer_id=?',(old[0],code))
            return old[0]

    def customer_name_changes(self):
        with self.get_conn() as conn:
            return conn.execute('''SELECT buyer_id,modify_time,old_name,new_name
                FROM buyer_history_log WHERE old_name<>new_name
                ORDER BY julianday(modify_time) DESC, log_id DESC''').fetchall()

    def remove_orders(self, ids):
        ids=sorted({int(v) for v in ids})
        if not ids:raise ValueError('请先选择要移除的明细')
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            placeholders=','.join('?' for _ in ids)
            selected=rows(conn,f'SELECT * FROM orders WHERE order_id IN ({placeholders})',ids)
            if len(selected)!=len(ids) or any(r['batch_num'] for r in selected):raise ValueError('明细不存在或已经发货，请先核查；本次未移除任何记录')
            for row in selected:
                self._audit(conn,'delete',row['order_id'],row)
                conn.execute('DELETE FROM orders WHERE order_id=?',(row['order_id'],))
            return len(selected)

    def removed_orders(self):
        with self.get_conn() as conn:
            return rows(conn,'''SELECT a.* FROM entry_audit a WHERE a.action='delete'
                AND a.id=(SELECT MAX(b.id) FROM entry_audit b WHERE b.order_id=a.order_id)
                AND NOT EXISTS(SELECT 1 FROM orders o WHERE o.order_id=a.order_id) ORDER BY a.id DESC''')

    def restore_removed(self, event_id):
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            event=conn.execute("SELECT order_id,payload FROM entry_audit WHERE id=? AND action='delete'",(event_id,)).fetchone()
            if not event:raise ValueError('移除记录不存在')
            latest=conn.execute('SELECT id FROM entry_audit WHERE order_id=? ORDER BY id DESC LIMIT 1',(event[0],)).fetchone()[0]
            if latest!=int(event_id) or conn.execute('SELECT 1 FROM orders WHERE order_id=?',(event[0],)).fetchone():raise ValueError('该记录已恢复或状态已变化')
            record=json.loads(event[1])
            if any(key not in record for key in ORDER_COLUMNS) or record['batch_num']!=0:raise ValueError('历史记录结构错误')
            conn.execute(f"INSERT INTO orders({','.join(ORDER_COLUMNS)}) VALUES({','.join('?' for _ in ORDER_COLUMNS)})",[record[c] for c in ORDER_COLUMNS])
            from .snapshot import export,validate
            validate(export(conn))
            self._audit(conn,'restore',event[0],dict(record,source_event=event_id))
            return event[0]

    def delete_product(self, code):
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM orders WHERE prod_id=? COLLATE NOCASE',(str(code).strip(),)).fetchone() or conn.execute("SELECT 1 FROM entry_audit WHERE json_extract(payload,'$.prod_id')=? COLLATE NOCASE",(str(code).strip(),)).fetchone():raise ValueError('商品有购买或历史操作记录，不能删除')
            conn.execute('DELETE FROM products WHERE prod_id=? COLLATE NOCASE',(str(code).strip(),))

    def delete_buyer(self, code):
        with self.get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM orders WHERE buyer_id=?',(code,)).fetchone() or conn.execute("SELECT 1 FROM entry_audit WHERE json_extract(payload,'$.buyer_id')=?",(code,)).fetchone():raise ValueError('客户有购买或历史操作记录，不能删除')
            if conn.execute('SELECT 1 FROM buyers WHERE master_id=? AND buyer_id<>?',(code,code)).fetchone():raise ValueError('请先解除其他账号关联')
            if conn.execute('SELECT 1 FROM buyer_history_log WHERE buyer_id=?',(code,)).fetchone():raise ValueError('客户有名称变更记录，需保留核查，不能删除')
            conn.execute('DELETE FROM buyers WHERE buyer_id=?',(code,))

    def search_buyers(self, term):
        pattern='%'+term.strip()+'%'
        with self.get_conn() as conn:
            return conn.execute('''SELECT b.buyer_id,b.buyer_name FROM buyers b WHERE b.buyer_id LIKE ? COLLATE NOCASE OR b.buyer_name LIKE ? COLLATE NOCASE
                OR EXISTS(SELECT 1 FROM buyer_history_log h WHERE h.buyer_id=b.buyer_id AND (h.old_name LIKE ? COLLATE NOCASE OR h.new_name LIKE ? COLLATE NOCASE))
                ORDER BY (b.buyer_id=?) DESC,(b.buyer_id LIKE ?) DESC,CAST(b.buyer_id AS INTEGER),b.buyer_id LIMIT 15''',(pattern,pattern,pattern,pattern,term.strip(),term.strip()+'%')).fetchall()
