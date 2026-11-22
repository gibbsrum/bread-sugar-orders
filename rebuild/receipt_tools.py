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
