"""只读 XLSX 预检与测试载荷生成；无需安装第三方包，不执行公式或宏。"""
import argparse
import hashlib
import json
import math
import re
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def read_xlsx(path, *, columns=None, skip_first_row=False, price_column=None):
    with zipfile.ZipFile(path) as book:
        if sum(i.file_size for i in book.infolist()) > 20_000_000:
            raise ValueError("工作簿解压后超过20MB")
        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            strings = ["".join(t.text or "" for t in s.findall(".//m:t", NS))
                       for s in ET.fromstring(book.read("xl/sharedStrings.xml"))]
        sheets = ET.fromstring(book.read("xl/workbook.xml")).find("m:sheets", NS)
        if sheets is None or len(sheets) != 1:
            raise ValueError("当前导入要求恰好一个工作表，请明确选定后再导入")
        sheet = sheets[0]
        relationships = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
        target = next(r.attrib["Target"] for r in relationships
                      if r.attrib["Id"] == sheet.attrib[f"{{{REL}}}id"])
        target = target.lstrip("/") if target.startswith("/") else "xl/" + target
        result = []
        for row in ET.fromstring(book.read(target)).findall("m:sheetData/m:row", NS):
            number = int(row.attrib["r"])
            if skip_first_row and number == 1:
                continue
            cells = {}
            for c in row.findall("m:c", NS):
                col = re.sub(r"\d", "", c.attrib["r"])
                if columns is not None and col not in columns:
                    continue
                if c.find("m:f", NS) is not None:
                    raise ValueError(f"{c.attrib['r']}含公式，请先转为明确值")
                value = c.findtext("m:v", "", NS)
                if c.attrib.get("t") == "s":
                    value = strings[int(value)]
                elif c.attrib.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in c.findall(".//m:t", NS))
                elif c.attrib.get("t") in ("e", "b"):
                    raise ValueError(f"{c.attrib['r']}含错误或布尔值")
                elif col == price_column and c.attrib.get("t", "n") == "n":
                    value = normalize_excel_price(value)
                cells[col] = value
            if any(str(v).strip() for v in cells.values()):
                result.append((number, cells))
        return sheet.attrib["name"], result


def normalize_excel_price(value):
    try:
        price = Decimal(value)
    except InvalidOperation:
        return value
    if price.is_finite() and 0 <= price <= 1_000_000:
        nearest_cent = price.quantize(Decimal('0.01'))
        # Excel numeric cells serialize binary doubles, sometimes with a tail.
        if abs(price - nearest_cent) <= Decimal(str(math.ulp(float(price)))):
            return str(nearest_cent)
    return value


from .text_fields import single_line


def normalize(path, kind):
    products = kind == 'products'
    sheet, source = read_xlsx(path, columns=('A', 'B', 'C') if products else None,
                              skip_first_row=products, price_column='C' if products else None)
    source = [(number, {column: single_line(value) for column, value in cells.items()})
              for number, cells in source]
    first = source[0][1] if source else {}
    customer_header = kind == 'customers' and first.get('A') in ('昵称','客户名称','客户昵称','名称') and first.get('B') in ('编号','客户编号')
    if customer_header:
        source = source[1:]
    header_skipped = products or customer_header
    rows, errors, seen = [], [], set()
    for number, cells in source:
        code = cells.get("A" if kind == "products" else "B", "").strip()
        name = cells.get("B" if kind == "products" else "A", "").strip()
        try:
            from .core import classify
            code_type, code = classify(code)
            if code_type != ('product' if kind == 'products' else 'buyer'):
                raise ValueError("编号不符合条码规则")
            if not name or len(name) > 200:
                raise ValueError("名称为空或超过200字符")
            if code in seen:
                raise ValueError("编号重复，请人工核对")
            seen.add(code)
            record = {"code": code, "name": name}
            if kind == "products":
                try:
                    price = Decimal(cells.get("C", "").strip())
                except InvalidOperation:
                    raise ValueError("价格不是有效数字") from None
                if not price.is_finite() or price < 0 or price > 1_000_000 or price * 100 != (price * 100).to_integral_value():
                    raise ValueError("价格须非负、不超过100万元且最多两位小数")
                record["price_cents"] = int(price * 100)
            rows.append(record)
        except ValueError as e:
            errors.append({"excel_row": number, "code": code, "message": str(e)})
    return {"source": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "sheet": sheet, "header_skipped": header_skipped, "source_rows": len(source), "valid_rows": len(rows),
            "errors": errors, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--products", type=Path, required=True)
    parser.add_argument("--customers", type=Path, required=True)
    parser.add_argument("--date", default="2026-11-18")
    parser.add_argument("--out", type=Path, default=Path("data/local-fixtures.json"))
    args = parser.parse_args()
    from datetime import date
    date.fromisoformat(args.date)
    report = {"session_date": args.date, "purpose": "local-test-only", **{
        kind: normalize(path, kind) for kind, path in [("products", args.products), ("customers", args.customers)]}}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for kind in ("products", "customers"):
        part = report[kind]
        print(f"{kind}: {part['source_rows']}行，合格{part['valid_rows']}，错误{len(part['errors'])}")
        for e in part["errors"][:20]:
            print(f"  第{e['excel_row']}行 {e['code']}: {e['message']}")
    if any(report[k]["errors"] for k in ("products", "customers")):
        raise SystemExit(2)


if __name__ == "__main__":
    main()


def parse_paste(text, kind):
    """Excel制表符粘贴：支持引号及单元格换行，任何异常整批拒绝。"""
    import csv
    import io
    records=[]
    reader=csv.reader(io.StringIO(text),delimiter='\t',strict=True)
    seen=set()
    for index, values in enumerate(reader,1):
        if not any(v.strip() for v in values):continue
        parts=[single_line(v) for v in values]
        if not records and index==1:
            if kind=='products' and len(parts)==3 and parts[0] in ('商品编号','编号') and parts[1] in ('商品名称','名称') and parts[2] in ('商品价格','价格','单价'):continue
            if kind=='customers' and len(parts)==2 and parts[0] in ('客户名称','客户昵称','昵称','名称') and parts[1] in ('客户编号','编号'):continue
        if kind=='products' and len(parts)==3:
            code,name,price=parts
            from .core import cents
            record={'code':code,'name':name,'price_cents':cents(price)}
        elif kind=='customers' and len(parts)==2:
            name,code=parts;record={'code':code,'name':name}
        else:raise ValueError(f'第{index}行列数错误，请直接从Excel复制规定的列')
        from .core import classify
        code_type, code = classify(code)
        record['code'] = code
        if code_type != ('product' if kind=='products' else 'buyer') or not name or len(name)>200:
            raise ValueError(f'第{index}行编号或名称错误')
        if code in seen:raise ValueError(f'第{index}行编号重复，请先核对')
        seen.add(code);records.append(record)
    if not records:raise ValueError('没有可导入的数据')
    return records
