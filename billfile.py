"""账单文件（支付宝 / 微信 / PayPal / Revolut / 银行 CSV、XLSX）→ 只留下像订阅的扣费。"""
import csv
from datetime import date, datetime, timedelta
import io
import re
import zipfile
from xml.etree import ElementTree

import cycles
from recognize import SERVICES, SYMBOLS, by_words, event, merchant_name, minor, pick_cycle, plan_of, vendor_key

DATE_COL = re.compile(r'^(?:交易(?:创建)?时间|交易日期?|付款时间|记账日期?|入账日期?|日期|时间|completed date|started date|(?:transaction |booking |posting |value )?date|data(?: (?:operazione|contabile|valuta|transazione))?|datum|buchungstag|fecha)$', re.I)
AMOUNT_COL = re.compile(r'^(?:金额.*|交易金额.*|支出(?:金额)?.*|人民币金额|amount.*|gross|total|importo.*|uscite|addebit[oi]|dare|debit.*|betrag.*|montant.*|importe.*)$', re.I)
NAME_COL = re.compile(r'^(?:交易对方|商户名称?|对方户名|对方名称|description|name|merchant.*|payee|counterparty|descrizione.*|causale|beneficiario|verwendungszweck|empfänger|libellé|concepto)$', re.I)
ITEM_COL = re.compile(r'^(?:商品(?:说明|名称)?|摘要|交易摘要|备注|item title|subject|note|details?|dettagli.*|causale)$', re.I)
KIND_COL = re.compile(r'^(?:收/支|收支|收支类型|资金状态)$')
STATUS_COL = re.compile(r'^(?:交易状态|当前状态|status|state|stato)$', re.I)
CURRENCY_COL = re.compile(r'^(?:币种|货币|currency|valuta|divisa|währung)$', re.I)
SKIP_STATUS = re.compile(r'关闭|失败|退款|refund|revert|declin|fail|pending|cancel', re.I)


def xlsx_rows(raw):
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist()) > 60 * 1024 * 1024:
            raise ValueError('文件太大')
        strings = []
        if 'xl/sharedStrings.xml' in z.namelist():
            strings = [''.join(t.text or '' for t in si.iter(ns + 't')) for si in ElementTree.fromstring(z.read('xl/sharedStrings.xml')).iter(ns + 'si')]
        sheet = sorted(n for n in z.namelist() if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', n))[0]
        for row in ElementTree.fromstring(z.read(sheet)).iter(ns + 'row'):
            cells = {}
            for c in row.iter(ns + 'c'):
                letters = re.match(r'[A-Z]+', c.get('r', 'A'))[0]
                col = 0
                for ch in letters:
                    col = col * 26 + ord(ch) - 64
                value = c.find(ns + 'v')
                inline = c.find(ns + 'is')
                text = ''.join(t.text or '' for t in inline.iter(ns + 't')) if inline is not None else (value.text or '' if value is not None else '')
                cells[min(col, 200) - 1] = strings[int(text)] if c.get('t') == 's' and text else text
            yield [cells.get(i, '') for i in range(max(cells, default=-1) + 1)]


def csv_rows(raw):
    for encoding in ('utf-8-sig', 'gb18030', 'latin-1'):
        try:
            text = raw.decode('utf-16' if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else encoding)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:20000]
    delimiter = max(',;\t', key=lambda c: sum(1 for line in sample.split('\n') if line.count(c) >= 2))
    yield from csv.reader(io.StringIO(text), delimiter=delimiter)


def parse_day(text):
    text = text.strip()
    if re.fullmatch(r'\d{5}(?:\.\d+)?', text):  # Excel 日期序号
        return date(1899, 12, 30) + timedelta(days=int(float(text)))
    m = re.match(r'(20\d\d)[-/.年](\d{1,2})[-/.月](\d{1,2})', text)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r'(20\d\d)(\d\d)(\d\d)(?!\d)', text)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r'(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})', text)
    if m:
        a, b, year = int(m[1]), int(m[2]), int(m[3]) % 100 + 2000
        return date(year, a, b) if b > 12 else date(year, b, a)
    return datetime.strptime(text[:11].strip(), '%d %b %Y').date()


def table(rows):
    """跳过文件开头的说明，找到表头，返回字典行。"""
    head = None
    for row in rows:
        cells = [str(c).strip().strip('\t') for c in row]
        if head is None:
            find = lambda rx: next((i for i, c in enumerate(cells) if rx.match(c)), None)
            cols = {k: find(rx) for k, rx in dict(date=DATE_COL, amount=AMOUNT_COL, name=NAME_COL, item=ITEM_COL, kind=KIND_COL, status=STATUS_COL, currency=CURRENCY_COL).items()}
            if cols['date'] is not None and cols['amount'] is not None and (cols['name'] is not None or cols['item'] is not None):
                head = cols
                head['unit_text'] = cells[cols['amount']]
            continue
        yield {k: cells[i] if isinstance(i, int) and i < len(cells) else '' for k, i in head.items() if k != 'unit_text'} | {'unit_text': head['unit_text']}
    if head is None:
        raise ValueError('没有认出这个文件的列，请导出包含日期、金额和商户名称的明细')


def recognize_file(raw, default_currency):
    if raw[:4] == b'PK\x03\x04':
        try:
            rows = list(table(xlsx_rows(raw)))
        except (zipfile.BadZipFile, KeyError, IndexError, ElementTree.ParseError):
            raise ValueError('这个 Excel 文件打不开，请重新导出') from None
    else:
        rows = list(table(csv_rows(raw)))
    signed = any(r['amount'].lstrip('¥€$ ').startswith(('-', '−', '(')) for r in rows)
    entries = []
    for r in rows:
        amount = r['amount'].replace('−', '-').strip()
        outgoing = '支出' in r['kind'] or '不计' in r['kind'] if r['kind'] else (amount.lstrip('¥€$ ').startswith(('-', '(')) if signed else bool(amount))
        digits = re.sub(r'[^\d.,]', '', amount)
        if not outgoing or not digits or SKIP_STATUS.search(r['status']):
            continue
        try:
            day, value = parse_day(r['date']), minor(digits)
        except ValueError:
            continue
        text = f"{r['name']} {r['item']}".strip()
        if not value or not text:
            continue
        code = r['currency'].upper()
        if not re.fullmatch('[A-Z]{3}', code):
            code = next((c for s, c in SYMBOLS.items() if s in amount + r['unit_text']), default_currency)
        vendor = by_words(text)
        name = merchant_name(re.sub(r'\d{4,}|\b\d{1,2}[/.]\d{1,2}\b.*$', '', r['name'] or r['item']))
        vendor = vendor or vendor_key(name)
        if vendor:
            cycle = pick_cycle(text)
            entries.append(event('charge', vendor, name, day, plan=plan_of(vendor, text) if vendor in ('claude', 'openai') else '', amount=value, currency=code,
                                 unit=cycle[0] if cycle else '', every=cycle[1] if cycle else 1))
    # 只保留认识的订阅服务，或者规律扣款的商户；普通消费不入库
    groups = {}
    for e in entries:
        groups.setdefault(e['vendor'], []).append(e)
    keep = []
    for vendor, items in groups.items():
        amounts = sorted(e['amount'] for e in items)
        steady = amounts[-1] <= amounts[len(amounts) // 2] * 1.5
        if vendor in SERVICES or (steady and cycles.detect([e['date'] for e in items])):
            keep += items
    return sorted(keep, key=lambda e: e['date']), len(rows)
