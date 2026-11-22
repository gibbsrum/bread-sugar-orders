from .core import cents


class ReceiptTools:
    def receipt_bill(self):
        name, prepay, _, _, stamp, items = self._aggregate_receipt_data(require_customer=True)
        rows = [{'product_code': str(index), 'product_name': product, 'unit_price_cents': cents(str(details['price'])), 'quantity': details['qty']}
                for index, ((product, _), details) in enumerate(items.items())]
        total_cents = sum(row['unit_price_cents']*row['quantity'] for row in rows)
        return {'state': 'issued', 'created_at': stamp, 'snapshot': {'label': name, 'items': rows, 'total_cents': total_cents, 'starting_cents': cents(str(prepay))}}
