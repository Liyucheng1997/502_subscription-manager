"""从邮件、短信、通知文字里认出订阅扣费。纯规则，不联网，不保存原文。"""
from datetime import date, timedelta
from email.utils import parseaddr
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re

from cycles import cycle_of

CATALOG = json.loads((Path(__file__).resolve().parent / 'catalog.json').read_text(encoding='utf-8'))
SERVICES = CATALOG['services']
I = re.I

# ── 金额 ────────────────────────────────────────────────
SYMBOLS = {'US$': 'USD', 'HK$': 'HKD', 'NT$': 'TWD', 'CA$': 'CAD', 'C$': 'CAD', 'A$': 'AUD', 'AU$': 'AUD', 'S$': 'SGD', 'R$': 'BRL',
           '$': 'USD', '€': 'EUR', '£': 'GBP', '¥': 'CNY', '￥': 'CNY', '₩': 'KRW', '₹': 'INR', '₺': 'TRY', '人民币': 'CNY', '元': 'CNY', 'RMB': 'CNY'}
CODES = 'USD EUR GBP CNY JPY HKD TWD KRW SGD AUD CAD CHF SEK NOK DKK PLN CZK HUF RON TRY INR THB MYR IDR PHP NZD BRL MXN ZAR ILS ISK'.split()
_cur = '|'.join(re.escape(s) for s in sorted(SYMBOLS, key=len, reverse=True)) + '|' + '|'.join(rf'\b{c}\b' for c in CODES)
_num = r"\d{1,3}(?:[.,\u00a0\u202f'’]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
MONEY = re.compile(rf'(?P<c1>{_cur})[ \u00a0\u202f]{{0,2}}(?P<n1>{_num})(?!\d)(?:[ \u00a0]?(?P<c3>{"|".join(CODES)})\b)?'
                   rf'|(?<![\d.,])(?P<n2>{_num})[ \u00a0\u202f]{{0,2}}(?P<c2>{_cur})', I)


def minor(number):
    """"1.234,56" → 123456。统一保存两位小数。"""
    number = re.sub(r"[\s\u00a0\u202f'’]", '', number)
    tail = re.search(r'[.,](\d{1,2})$', number)
    whole = re.sub(r'[.,]', '', number[:tail.start()] if tail else number)
    return int(whole or 0) * 100 + (int(tail[1].ljust(2, '0')) if tail else 0)


def moneys(text):
    for m in MONEY.finditer(text):
        raw = (m['c3'] or m['c1'] or m['c2']).upper()
        yield m.start(), m.end(), minor(m['n1'] or m['n2']), SYMBOLS.get(raw, raw)


PAID_LABEL = re.compile(r'amount (?:paid|charged)|total (?:paid|charged|billed)|you(?:\'ve)? paid|实付(?:金额|款)?|支付金额|扣款金额|扣费金额|付款金额|交易金额|消费金额|'
                        r'importo (?:pagato|addebitato)|totale pagato|hai pagato|montant (?:payé|débité)|gezahlter betrag|importe pagado', I)
TOTAL_LABEL = re.compile(r'(?<![a-z-])(?:grand |order )?total(?![a-z]*\s*(?:excl|before|ex\b|saving|discount))|合计|总计|总额|总金额|订单金额|totale(?!\s+(?:impon|esclus|parzial))|gesamt(?:betrag)?|summe|importe total', I)
AMOUNT_LABEL = re.compile(r'\bamount\b|金额|importo|montant|betrag|importe|\bcharged\b|扣款|扣费|消费|支付|付款|\bprice\b|价格|费用|addebit\w*', I)


def pick_amount(text):
    found = list(moneys(text))
    if not found:
        return None
    for label, choose_max in ((PAID_LABEL, False), (TOTAL_LABEL, True), (AMOUNT_LABEL, False)):
        hits = []
        for m in label.finditer(text):
            near = next((x for x in found if 0 <= x[0] - m.end() <= 60 or (label is AMOUNT_LABEL and m.start() == x[1])), None)
            if near and near[2] > 0:
                hits.append(near)
        if hits:
            best = max(hits, key=lambda x: x[2]) if choose_max else hits[0]
            return best[2], best[3]
    best = next((x for x in found if x[2] > 0), None)
    return best and (best[2], best[3])


# ── 日期 ────────────────────────────────────────────────
_months = {
    1: 'january jan gennaio gen januar janvier janv enero ene', 2: 'february feb febbraio februar février févr fevrier febrero',
    3: 'march mar marzo märz mars', 4: 'april apr aprile avril avr abril abr', 5: 'may maggio mag mai mayo',
    6: 'june jun giugno giu juni juin junio', 7: 'july jul luglio lug juli juillet juil julio', 8: 'august aug agosto ago août aout',
    9: 'september sept sep settembre set septembre septiembre', 10: 'october oct ottobre ott oktober okt octobre octubre',
    11: 'november nov novembre noviembre', 12: 'december dec dicembre dic dezember dez décembre déc diciembre'}
MONTHS = {w: n for n, words in _months.items() for w in words.split()}
_mon = '|'.join(sorted(MONTHS, key=len, reverse=True))
DATE = re.compile(rf'(?P<y1>20\d\d)\s*[年./-]\s*(?P<m1>\d{{1,2}})\s*[月./-]\s*(?P<d1>\d{{1,2}})\s*日?'
                  rf'|(?<!\d)(?P<m2>\d{{1,2}})\s*月\s*(?P<d2>\d{{1,2}})\s*日'
                  rf'|\b(?P<m3>{_mon})\.?\s+(?P<d3>\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s*(?P<y3>20\d\d))?(?!\d)'
                  rf'|(?<!\d)(?P<d4>\d{{1,2}})(?:st|nd|rd|th|\.)?\s+(?:de\s+)?(?P<m4>{_mon})\b\.?,?(?:\s+(?:de\s+)?(?P<y4>20\d\d))?'
                  rf'|(?<![\d./-])(?P<a5>\d{{1,2}})[./-](?P<b5>\d{{1,2}})[./-](?P<y5>20\d\d)(?!\d)', I)


def dates_in(text, ref):
    """yield (start, end, date)；没写年份时取离 ref 最近的一年。"""
    for m in DATE.finditer(text):
        g = m.groupdict()
        if g['a5']:
            a, b, year = int(g['a5']), int(g['b5']), int(g['y5'])
            day, month = (b, a) if b > 12 else (a, b)  # 有歧义时按欧洲习惯 日/月/年
        else:
            i = next(i for i in '1234' if g['d' + i])
            day, month = int(g['d' + i]), g['m' + i]
            month = int(month) if month.isdigit() else MONTHS[month.lower()]
            year = int(g.get('y' + i) or 0)
        try:
            if year:
                yield m.start(), m.end(), date(year, month, day)
            else:
                options = [date(y, month, day) for y in (ref.year - 1, ref.year, ref.year + 1)]
                yield m.start(), m.end(), min(options, key=lambda d: abs((d - ref).days))
        except ValueError:
            continue


RANGE_GAP = re.compile(r'\s*(?:[-–—~～]|至|到|to|al|au|bis|through|until)\s*', I)
NEXT_LABEL = re.compile(r'next (?:billing|payment|charge|renewal|invoice)(?: date)?|(?:auto-?)?renews?(?: automatically)?(?: on)?|will (?:be )?(?:auto-?)?(?:renew(?:ed)?|charged?|billed?)(?: again)?|renewal date|'
                        r'下次(?:扣费|扣款|续费|续订|付款|账单)(?:日期|时间|日)?|(?:将|会)[于在]|续订日期|续期(?:日期)?|到期(?:日期|时间|日)?|有效期至|'
                        r'prossim[oa] (?:addebito|rinnovo|pagamento|fattura(?:zione)?)|si rinnov\w+|rinnovo(?: il)?|prochain (?:paiement|renouvellement)|nächste (?:zahlung|abrechnung)|próxim[oa] (?:pago|cobro)', I)


def pick_next(text, ref):
    found = [x for x in dates_in(text, ref) if 0 < (x[2] - ref).days <= 800]
    for m in NEXT_LABEL.finditer(text):
        near = next((x for x in found if 0 <= x[0] - m.end() <= 45), None)
        if near:
            return near[2]
    return None


def pick_range(text, ref):
    """账单里的服务期：“Dec 5, 2026 – Jan 5, 2027”。"""
    found = list(dates_in(text, ref))
    for a, b in zip(found, found[1:]):
        if RANGE_GAP.fullmatch(text[a[1]:b[0]]):
            start, end = a[2], b[2]
            if end < start and (start - end).days < 370:  # “Dec 5 – Jan 5, 2027” 前一个日期没写年份
                start = start.replace(year=end.year - 1) if (start.month, start.day) != (2, 29) else start
            cycle = cycle_of((end - start).days) or cycle_of((end - start).days + 1)
            if cycle and abs((start - ref).days) < 45:
                return cycle, end
    return None, None


CYCLE_WORDS = [
    (('month', 3), re.compile(r'quarterly|every 3 months|3[- ]months?\b|每季|季度|季卡|连续包季|包季|trimestral\w*', I)),
    (('month', 6), re.compile(r'every 6 months|6[- ]months?\b|half[- ]yearly|半年|semestral\w*', I)),
    (('year', 1), re.compile(r'\bannual(?:ly)?\b|\byearly\b|(?:per|a|every|1)[ -]year\b|/ ?(?:yr|year)\b|12[- ]months?\b|每年|年费|年度|包年|年付|年卡|\bannuale\b|all.anno|/ ?anno\b|\bannuel\w*|par an\b|jährlich|pro jahr|\banual\b', I)),
    (('month', 1), re.compile(r'\bmonthly\b|(?:per|a|every|1)[ -]month\b|/ ?mo(?:nth)?\b|每月|月费|月度|包月|按月|月付|月卡|/ ?月|\bmensile\b|al mese|/ ?mese\b|\bmensuel\w*|par mois|/ ?mois\b|monatlich|pro monat|/ ?monat\b|\bmensual\b|/ ?mes\b', I)),
    (('week', 1), re.compile(r'\bweekly\b|per week|/ ?week\b|每周|包周|周卡|settimanale', I)),
]


def pick_cycle(text):
    hits = [(m.start(), cycle) for cycle, rx in CYCLE_WORDS if (m := rx.search(text))]
    return min(hits)[1] if hits else None


# ── 邮件类型 ─────────────────────────────────────────────
FAILED = re.compile(r'payment (?:has )?(?:failed|declined|unsuccessful|was unsuccessful|was declined|issue|problem)|(?:unable|failed|couldn.t|could not) to (?:process|charge|collect|complete)[^.\n]{0,40}payment|declined|unsuccessful payment|update your payment|past due|action (?:needed|required)[^.\n]{0,30}payment|扣款失败|扣费失败|支付失败|付款失败|续费失败|pagamento (?:non riuscito|rifiutato|fallito)|problema con il pagamento|paiement (?:refusé|échoué)|zahlung fehlgeschlagen', I)
CANCEL = re.compile(r'(?:subscription|membership|plan|auto-?renew(?:al)?)\b[^.\n]{0,40}(?:has been|was|is(?: now)?|been|will be)? ?cancel(?:l?ed|lation)|cancel(?:l?ed|lation)[^.\n]{0,30}(?:subscription|membership|plan)|(?:订阅|会员|续订|续费|自动续费|自动续订)(?:服务)?已?(?:被)?(?:取消|关闭|终止)|已(?:为您)?(?:取消|关闭)[^。\n]{0,12}(?:订阅|续费|续订)|(?:abbonamento|rinnovo)[^.\n]{0,30}(?:annullat|cancellat|disdett|disattivat)\w*|(?:disdetta|cancellazione)[^.\n]{0,20}abbonamento|abonnement[^.\n]{0,30}(?:annulé|résilié)|abo[^.\n]{0,30}gekündigt', I)
REFUND = re.compile(r'\brefund(?:ed)?\b|退款|rimborso|remboursement|rückerstattung|credit note|nota di credito', I)
UPCOMING = re.compile(r'upcoming (?:renewal|payment|invoice|charge)|(?:renews?|renewing|renewal|expires?) (?:soon|in \d|on|reminder|notice)|will (?:auto-?)?(?:renew|be renewed|be charged)|about to renew|即将(?:续订|续费|扣费|扣款|到期|自动续)|(?:续费|续订|到期|扣费|扣款)提醒|si rinnover\w+|(?:prossimo|imminente) (?:rinnovo|addebito)|in scadenza|renouvellement (?:prochain|imminent)', I)
TRIAL = re.compile(r'(?:free )?trial\b[^.\n]{0,40}(?:end|expir|start|begin|convert)\w*|(?:start|begin|welcome)[^.\n]{0,30}\btrial\b|试用[^。\n]{0,10}(?:结束|到期|开始|开通)|(?:prova|periodo di prova)[^.\n]{0,30}(?:gratuit\w+|termin\w+|scad\w+)', I)
PAID_SUBJECT = re.compile(r'receipt|\binvoice\b|\bbill(?:ing)?\b|payment|\bpaid\b|\bcharged\b|order (?:confirm|receipt)|your order|renewed|purchase|statement|收据|账单|发票|付款|支付|扣费|扣款|续费成功|续订成功|开通成功|订单|ricevuta|fattura|pagamento|rinnovat|addebito|conferma|\breçu\b|facture|paiement|rechnung|quittung|zahlung|\brecibo\b|factura|\bpago\b', I)
SUB_SUBJECT = re.compile(r'subscri|membership|\bplan\b|renew|订阅|会员|续费|续订|abbonamento|abonnement|suscripci|\bpro\b|\bplus\b|premium', I)
PAID_BODY = re.compile(r'amount paid|date paid|paid on|receipt (?:number|#|no)|invoice (?:number|#|no|id)|order (?:id|number|#|no)|has been charged|we.ve charged|you.ve been charged|payment method|transaction id|订单(?:编?号|号码)|交易(?:单)?号|支付成功|扣款成功|扣费成功|已扣|已支付|付款方式|支付方式|收据编号|numero (?:di )?(?:ordine|fattura|ricevuta)|metodo di pagamento|abbiamo (?:addebitato|ricevuto)|mode de paiement|zahlungsmethode|método de pago', I)
MARKETING = re.compile(r'\d+ ?% ?(?:off|discount)|save \d|sconto|折扣|优惠券|\d折|limited[- ]time|last chance|black friday|newsletter|webinar', I)
ONE_OFF = re.compile(r'one-?time|credit (?:purchase|grant|top)|(?:api|prepaid|usage|extra) credits?|credits? (?:purchase|added)|top-?up|extra usage|auto-?recharge|gift card|充值|额度|ricarica|credito prepagato', I)
PRORATED = re.compile(r'unused time|remaining time on|prorat|按比例', I)
SUB_WORD = re.compile(r'subscription|membership|auto-?renew|自动续[费订]|连续包|订阅|会员|abbonamento|rinnovo automatico|abonnement', I)
SUBJECT_FILTER = re.compile('|'.join(rx.pattern for rx in (FAILED, CANCEL, REFUND, UPCOMING, TRIAL, PAID_SUBJECT, SUB_SUBJECT)), I)

# 代收平台：发件人不是真正的商家
CHANNELS = {'apple.com': 'apple', 'google.com': 'google', 'paypal.com': 'paypal', 'paypal.it': 'paypal', 'paypal.cn': 'paypal', 'paypal.co.uk': 'paypal',
            'stripe.com': 'stripe', 'paddle.com': 'paddle', 'lemonsqueezy.com': 'lemon', 'fastspring.com': 'fastspring', 'gumroad.com': 'gumroad',
            'alipay.com': 'alipay', 'link.com': 'link', 'klarna.com': 'klarna', '2checkout.com': '2co', 'polar.sh': 'polar', 'cleverbridge.com': 'cleverbridge'}
CHANNEL_NAMES = {'apple': 'Apple', 'google': 'Google Play', 'paypal': 'PayPal', 'alipay': '支付宝', 'klarna': 'Klarna'}

PLANS = {
    'claude': re.compile(r'claude (?:max(?: plan)?(?:\s*[-–(]?\s*(?:5|20)x)?|pro|team|enterprise)|max plan\s*[-–(]\s*(?:5|20)x|(?<=anthropic )pro', I),
    'openai': re.compile(r'chatgpt (?:plus|pro|go|team|business|enterprise|edu)', I),
    'google-ai': re.compile(r'(?:google )?ai (?:pro|ultra|plus)\b(?: \(\d+ ?TB\))?', I),
    'cursor': re.compile(r'cursor (?:pro\+?|ultra|business|teams?)', I),
}
PLAN_LINE = re.compile(r'^[^\n]{0,30}\b(?:pro\+?|plus|premium|basic|standard|family|individual|duo|student|personal|team|business|ultra|unlimited|starter|hobby|essential)\b[^\n]{0,24}$|^[^\n]{0,20}(?:连续包[月季年]|月度会员|年度会员|超级会员|大会员)[^\n]{0,16}$', I | re.M)
DOMAIN_NAME = re.compile(r'\b(?!www\.)([a-z0-9][a-z0-9-]{1,50}\.(?:com|net|org|me|io|dev|app|ai|it|eu|fr|de|es|co|cn|xyz|top|site|online|store|shop|info|tech|cc|tv|us|uk|cloud|page|blog))\b', I)


class _Text(HTMLParser):
    BLOCK = set('p div tr table li br h1 h2 h3 h4 h5 h6 section article header footer ul ol hr'.split())

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ('style', 'script', 'title'):
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append('\n')
        elif tag in ('td', 'th'):
            self.out.append(' ')

    def handle_endtag(self, tag):
        if tag in ('style', 'script', 'title'):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.out.append('\n')

    def handle_data(self, data):
        if not self.skip:
            self.out.append(re.sub(r'\s+', ' ', data))


def clean(text):
    text = re.sub(r'[\u200b-\u200f\u2060\ufeff\u034f\u00ad\u2007]', '', unescape(text))
    text = re.sub(r'[ \t\r\u3000]+', ' ', text)
    return re.sub(r'\n[ \n]*', '\n', re.sub(r' *\n *', '\n', text)).strip()


def html_text(source):
    parser = _Text()
    try:
        parser.feed(source)
        parser.close()
    except Exception:
        return clean(re.sub(r'<[^>]+>', ' ', source))
    return clean(''.join(parser.out))


# ── 商家 ────────────────────────────────────────────────
def _word_rx(word):
    left = r'(?<![a-z0-9])' if re.match(r'[a-z0-9]', word) else ''
    right = r'(?![a-z0-9])' if re.search(r'[a-z0-9]$', word) else ''
    return left + re.escape(word) + right


# 关键词越长越具体，先匹配（“github copilot” 先于 “github”）
WORDS = sorted(((w, key) for key, s in SERVICES.items() for w in s['words']), key=lambda x: -len(x[0]))
WORD_RX = [(re.compile(_word_rx(w), I), key) for w, key in WORDS]
DOMAINS = {d: key for key, s in SERVICES.items() for d in s['domains']}


def by_domain(host, table=DOMAINS):
    parts = host.lower().split('.')
    for i in range(len(parts) - 1):
        hit = table.get('.'.join(parts[i:]))
        if hit:
            return hit
    return None


def by_words(text):
    for rx, key in WORD_RX:
        if rx.search(text):
            return key
    return None


NOISE = re.compile(r'\b(?:receipts?|billing|invoices?|no-?reply|support|team|payments?|notifications?|customer service|accounts?|orders?|info|service|via \w+)\b|(?:客服|通知|账单|官方)', I)
LEGAL = re.compile(r'[,.]?\s+(?:inc|llc|ltd|limited|pbc|gmbh|s\.?r\.?l|s\.?p\.?a|corp|co|sas|b\.?v|ag|oy|ab|plc|opco|pte)\b\.?', I)


def merchant_name(raw):
    name = LEGAL.sub('', raw)
    name = NOISE.sub('', name)
    name = re.sub(r'\s*#?\d[\d-]{3,}.*$', '', name)
    return re.sub(r'\s+', ' ', name).strip(' "\'.,-–|:·*【】[]')[:40]


def vendor_key(name):
    """自定义名称也先对一遍目录，对不上就用名称本身。"""
    known = by_words(name)
    if known:
        return known
    slug = re.sub(r'[^\w]+', '', name.lower())
    return f'm:{slug[:40]}' if slug else ''


FROM_SUBJECT = re.compile(r'(?:receipt|invoice|payment|bill|order)\b.{0,20}?\b(?:from|to|for|at)\s+(?:your payment to\s+)?(.+?)(?:\s*[#(\[].*|\s+(?:is|has|was)\b.*|\.?$)', I)
PAYEE = re.compile(r'(?:you (?:paid|sent)|payment of|pagamento di|hai (?:pagato|inviato))[^\n]{0,60}?\b(?:to|a|at|presso)\s+([^\n,]{2,40}?)(?=\s*(?:\n|$|\.\s|,|\bon\b|\bil\b))|(?:向|付款给|收款方[:：]?\s*|商户(?:名称)?[:：]\s*)([^\n，。,]{2,30}?)(?=付款|支付|\n|$|，|。|\s)|(?:merchant|seller|commerciante|esercente|venditore)[:\s]+([^\n]{2,40})', I)


def plan_of(vendor, text):
    rx = PLANS.get(vendor)
    m = rx.search(text) if rx else None
    if m:
        plan = re.sub(r'\s+', ' ', m[0]).strip(' (-–')
        for prefix in ('claude ', 'chatgpt ', 'cursor ', 'google '):
            if plan.lower().startswith(prefix):
                plan = plan[len(prefix):]
        plan = re.sub(r'(?i)max(?: plan)?\s*[-–(]?\s*(5|20)x', r'Max \1x', plan)
        return re.sub(r'(?i)^max(?: plan)?$', 'Max', plan[:1].upper() + plan[1:])
    if SERVICES.get(vendor, {}).get('multi'):
        own = SERVICES[vendor]['domains']
        name = next((d[1].lower() for d in DOMAIN_NAME.finditer(text) if not any(d[1].lower().endswith(o) for o in own)
                     and (d.start() == 0 or text[d.start() - 1] not in '@./')), '')
        return name
    if vendor in SERVICES and vendor not in PLANS:
        name = SERVICES[vendor]['name'].split(' ')[0]
        m = next((m for m in PLAN_LINE.finditer(text[:3000]) if not MONEY.search(m[0]) and not re.search(r'[.!?。]$|\b(?:your|you|we)\b', m[0], I)), None)
        if m:
            return re.sub(rf'^{re.escape(name)}\s*', '', re.sub(r'\s+', ' ', m[0]).strip(' :·-'), flags=I)[:30]
    return ''


def event(kind, vendor, name, when, **extra):
    base = dict(kind=kind, vendor=vendor, name=SERVICES[vendor]['name'] if vendor in SERVICES else name, plan='', amount=0, currency='', date=when,
                unit='', every=1, next=None, via='', account='', prorated=False)
    return {**base, **{k: v for k, v in extra.items() if v is not None}}


# ── 应用商店：一封收据里可能有多个订阅 ─────────────────────────
RENEW_LINE = re.compile(r'renews?\b|续订|续期|si rinnova|rinnovo|se renouvelle|verlängert|auto-?renewing|自动续', I)
STORE_NOISE = re.compile(r'^(?:app store|apple services?|itunes.*|subscriptions?|订阅|abbonamenti|item|price|articolo|prezzo|商品|价格|billed to.*|report a problem|报告问题|segnala un problema|write a review.*|撰写评论|total.*|subtotal.*|order (?:id|number|date).*|document.*|apple (?:account|id).*|receipt|invoice|fattura|ricevuta|收据|.*@.*|\d+|tax.*|vat.*|iva.*|[a-z ]*\d{4})$', I)


def store_items(text, channel, when, account):
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    events, start = [], 0
    for i, line in enumerate(lines):
        if not RENEW_LINE.search(line) or i < start:
            continue
        price_at = next((j for j in [*range(i, min(i + 4, len(lines))), *range(i - 1, max(start - 1, i - 4), -1)] if MONEY.search(lines[j])), None)
        if price_at is None:
            continue
        block = lines[max(start, min(i, price_at) - 4):max(i, price_at) + 1]
        titles = [t for t in (MONEY.sub('', b).strip(' /') for b in block) if t and not STORE_NOISE.match(t) and not RENEW_LINE.search(t)
                  and not re.fullmatch(r'(?:per |/)?(?:month|year|week|mo|yr|mese|anno|月|年)', t, I)]
        if not titles:
            continue
        joined = ' \n'.join(titles)
        vendor = by_words(joined)
        name = re.sub(r'\s*\((?:[^()]*)\)\s*$', '', titles[0])[:40]
        paren = re.search(r'\(([^()]{2,40})\)\s*$', titles[0]) if channel == 'google' else None
        if not vendor and paren:
            name = paren[1]
        next_day = pick_next('\n'.join(block), when) or next((d for _, _, d in dates_in(line, when) if d > when), None)
        cycle = pick_cycle('\n'.join(block)) or (next_day and cycle_of((next_day - when).days))
        _, _, amount, currency = next(moneys(lines[price_at]))
        start = max(i, price_at) + 1
        if not amount:
            continue
        plan = plan_of(vendor, joined) if vendor in PLANS else ''
        if not plan and vendor or len(titles) > 1:
            plan = plan or titles[1 if len(titles) > 1 else 0]
            plan = re.sub(r'\s*[(（][^()（）]*[)）]|\s*/ ?(?:month|year|week|mo|yr|mese|anno|月|年)\b', '', plan, flags=I).strip()[:30]
            plan = '' if vendor and plan.lower() == SERVICES[vendor]['name'].lower() else plan
        events.append(event('charge', vendor or vendor_key(name), name, when, plan=plan, amount=amount, currency=currency,
                            unit=cycle[0] if cycle else 'month', every=cycle[1] if cycle else 1, next=next_day, via=CHANNEL_NAMES[channel], account=account))
    return events


def recognize_mail(sender, subject, body, when, account=''):
    """返回事件列表。body 为纯文本，when 为邮件日期。"""
    display, address = parseaddr(sender)
    host = address.rpartition('@')[2].lower()
    subject = clean(subject)[:300]
    text = clean(body)[:40000]
    if not subject and not text:
        return []
    vendor = by_domain(host)
    channel = None if vendor else by_domain(host, CHANNELS)
    head = text[:900]

    if channel in ('apple', 'google') and PAID_SUBJECT.search(subject) and not (FAILED.search(subject) or REFUND.search(subject)):
        items = store_items(text, channel, when, account)
        if items or channel == 'apple':
            return items

    name = ''
    if not vendor:
        m = FROM_SUBJECT.search(subject)
        payee = PAYEE.search(text[:3000])
        raw = next((x for x in (payee.groups() if payee else ()) if x), '')
        choices = [raw, m[1] if m else '', subject] if channel else [display, m[1] if m else '', host.split('.')[-2] if '.' in host else '']
        if channel not in (None, 'apple', 'google', 'paypal', 'alipay', 'link', 'klarna'):
            choices.insert(0, display)
        if channel in ('google', 'apple'):
            choices = [subject, head]
        vendor = next((v for c in choices if c and (v := by_words(c))), None)
        # 转发来的邮件：发件人是自己，商家在正文开头
        if not vendor and not channel and re.match(r'(?:fwd?|转发|i)\s*[:：]', subject, I):
            vendor = by_words(subject + '\n' + head)
        if channel not in ('google', 'apple'):
            name = next((n for c in choices if (n := merchant_name(c)) and len(n) > 1 and not (channel and n.lower() == channel)), '')
        if not vendor:
            vendor = vendor_key(name)
        if not vendor:
            return []
    known = vendor in SERVICES
    via = CHANNEL_NAMES.get(channel, '')
    both = subject + '\n' + text
    amount = pick_amount(text) or pick_amount(subject)
    money = dict(amount=amount[0], currency=amount[1]) if amount else {}
    plan = plan_of(vendor, both)
    base = dict(plan=plan, via=via, account=account)

    if REFUND.search(subject):
        return []
    if FAILED.search(subject):
        return [event('failed', vendor, name, when, **base, **money)] if known or SUB_WORD.search(both) else []
    paid_subject = PAID_SUBJECT.search(subject)
    if CANCEL.search(subject) or (not paid_subject and CANCEL.search(head) and not re.search(r'(?:if|unless|until|如果|如需|se )[^.\n]{0,60}cancel', head, I)):
        return [event('cancel', vendor, name, when, **base, next=next((d for _, _, d in dates_in(text[:2500], when) if d > when), None))]
    if MARKETING.search(subject) and not PAID_BODY.search(text):
        return []
    next_day = pick_next(both, when)
    if TRIAL.search(subject) or (not paid_subject and known and TRIAL.search(head) and not amount):
        end = next_day or next((d for _, _, d in dates_in(text[:2500], when) if 0 < (d - when).days <= 100), None)
        cycle = pick_cycle(both)
        return [event('trial', vendor, name, when, **base, **money, next=end, unit=cycle[0] if cycle else '', every=cycle[1] if cycle else 1)] if known and end else []
    if UPCOMING.search(subject):
        cycle = pick_cycle(both)
        next_day = next_day or next((d for _, _, d in dates_in(both, when) if 0 < (d - when).days <= 100), None)
        return [event('upcoming', vendor, name, when, **base, **money, next=next_day, unit=cycle[0] if cycle else '', every=cycle[1] if cycle else 1)] if next_day else []
    if not amount or not (paid_subject or (SUB_SUBJECT.search(subject) and PAID_BODY.search(text))):
        return []
    if not paid_subject and not known and not SUB_WORD.search(both):
        return []

    cycle, range_end = pick_range(text, when)
    cycle = cycle or (next_day and cycle_of((next_day - when).days)) or pick_cycle(both)
    if ONE_OFF.search(both) and not range_end and not next_day and not plan:
        return []
    if not known and not PAID_BODY.search(text) and not cycle:
        return []
    return [event('charge', vendor, name, when, **base, **money, unit=cycle[0] if cycle else '', every=cycle[1] if cycle else 1,
                  next=next_day or range_end, prorated=bool(PRORATED.search(text)))]


BANK_PAID = re.compile(r'消费|扣款|扣费|支出|支付|付款|代扣|交易|paid|charged|purchase|spent|transaction|payment|pagat|pagamento|addebit|acquisto|spesa|paiement|zahlung|pago|\bat\b', I)
BANK_SKIP = re.compile(r'退款|收入|入账|到账|转入|验证码|refund|received|rimborso|accredit|ricevuto|declined|rifiutat|失败', I)
BANK_PAYEE = re.compile(r'(?:\bat|\bto|presso|\bda|\bsu)\s+([A-Z0-9][^\n,;]{1,34}?)(?=\s+(?:on|il|with|con|for|per)\b|[,;\n.]|$)|[【\[]([^】\]]{2,30})[】\]]|(?:商户|在|向)[:：]?\s*([^\s，。,]{2,24}?)(?=消费|扣款|支付|付款|，|。|,|\s|$)')


def recognize_note(text, when, title=''):
    """银行短信、支付通知这类一两句话的文字。"""
    text = clean(f'{title}\n{text}' if title else text)[:2000]
    if BANK_SKIP.search(text) or not BANK_PAID.search(text):
        return []
    amount = pick_amount(text)
    if not amount:
        return []
    vendor = by_words(text)
    name = ''
    if not vendor:
        m = BANK_PAYEE.search(text)
        name = merchant_name(next((g for g in m.groups() if g), '')) if m else ''
        vendor = vendor_key(name)
        if not vendor:
            return []
    day = next((d for _, _, d in dates_in(text, when) if -7 <= (d - when).days <= 0), when)
    cycle = pick_cycle(text)
    return [event('charge', vendor, name, day, plan=plan_of(vendor, text) if vendor in PLANS else '', amount=amount[0], currency=amount[1],
                  unit=cycle[0] if cycle else '', every=cycle[1] if cycle else 1)]


def recognize_paste(text, when, account=''):
    """粘贴的内容：可能是整封邮件，也可能是一条短信。"""
    text = clean(text)
    lines = text.split('\n')
    sender = re.search(r'(?:from|发件人|da|de|von)\s*[:：]\s*(.+)', text[:1500], I)
    subject = re.search(r'(?:subject|主题|oggetto|objet|betreff)\s*[:：]\s*(.+)', text[:1500], I)
    if len(text) > 220 or sender or subject:
        first = subject[1] if subject else lines[0][:160]
        source = sender[1] if sender else ''
        if '<' not in source and '@' in source:
            source = f'<{re.search(r"[^ <]+@[^ >]+", source)[0]}>'
        day = next((d for _, _, d in dates_in(text, when) if -400 <= (d - when).days <= 0), when)
        found = recognize_mail(source, first, text, day, account)
        if not found and not sender:  # 没有发件人时，从正文里猜商家
            vendor = by_words(text[:1500])
            if vendor:
                found = recognize_mail(f'<x@{(SERVICES[vendor]["domains"] or ["example.com"])[0]}>', first if PAID_SUBJECT.search(first) else f'receipt {first}', text, day, account)
                for e in found:
                    if vendor and e['vendor'] != vendor and not SERVICES[vendor]['domains']:
                        e.update(vendor=vendor, name=SERVICES[vendor]['name'])
        if found:
            return found
    return recognize_note(text, when)
