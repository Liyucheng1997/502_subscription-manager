"""SQLite 存储，以及把识别到的扣费合并进订阅的规则。"""
from datetime import date, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import cycles
from recognize import SERVICES, vendor_key

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get('SUB_DB', ROOT / 'data/subscription.sqlite3'))
DEFAULTS = {'theme': 'auto', 'currency': 'CNY', 'tz': 'Europe/Rome', 'remindMonth': 1, 'remindYear': 7, 'remindHour': 9}
CURRENCIES = 'CNY EUR USD GBP HKD JPY TWD KRW SGD AUD CAD CHF'.split()
SUB_FIELDS = 'id vendor name plan amount currency unit every anchor started ends trial_end status account payment via category note url source rolled created updated fresh'.split()


def connect():
    db = sqlite3.connect(DB, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def init_db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password_hash TEXT NOT NULL,
            settings TEXT NOT NULL DEFAULT '{}', ingest_token TEXT UNIQUE NOT NULL, calendar_token TEXT UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS attempts (bucket TEXT, stamp INTEGER);
        CREATE INDEX IF NOT EXISTS attempts_lookup ON attempts(bucket, stamp);
        CREATE TABLE IF NOT EXISTS subs (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), vendor TEXT NOT NULL, name TEXT NOT NULL,
            plan TEXT NOT NULL DEFAULT '', amount INTEGER NOT NULL, currency TEXT NOT NULL, unit TEXT NOT NULL, every INTEGER NOT NULL,
            anchor TEXT NOT NULL, started TEXT NOT NULL, ends TEXT, trial_end TEXT, status TEXT NOT NULL DEFAULT 'active',
            account TEXT NOT NULL DEFAULT '', payment TEXT NOT NULL DEFAULT '', via TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT 'other',
            note TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'manual',
            rolled TEXT NOT NULL, created INTEGER NOT NULL, updated INTEGER NOT NULL, fresh INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS subs_owner ON subs(user_id, vendor);
        CREATE TABLE IF NOT EXISTS charges (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), sub_id TEXT REFERENCES subs(id) ON DELETE CASCADE,
            vendor TEXT NOT NULL, name TEXT NOT NULL, plan TEXT NOT NULL DEFAULT '', amount INTEGER NOT NULL, currency TEXT NOT NULL,
            date TEXT NOT NULL, unit TEXT NOT NULL DEFAULT '', every INTEGER NOT NULL DEFAULT 1, account TEXT NOT NULL DEFAULT '',
            via TEXT NOT NULL DEFAULT '', source TEXT NOT NULL, prorated INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS charges_owner ON charges(user_id, vendor, date);
        CREATE INDEX IF NOT EXISTS charges_sub ON charges(sub_id, date);
        CREATE TABLE IF NOT EXISTS seen (user_id INTEGER NOT NULL, key TEXT NOT NULL, PRIMARY KEY(user_id, key)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS ignored (user_id INTEGER NOT NULL, key TEXT NOT NULL, PRIMARY KEY(user_id, key)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS notices (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), sub_id TEXT REFERENCES subs(id) ON DELETE CASCADE,
            kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, created INTEGER NOT NULL, pushed INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS mailboxes (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), email TEXT NOT NULL, host TEXT NOT NULL, secret BLOB NOT NULL,
            state TEXT NOT NULL DEFAULT '{}', scanned INTEGER NOT NULL DEFAULT 0, attempted INTEGER NOT NULL DEFAULT 0, found INTEGER NOT NULL DEFAULT 0,
            error TEXT NOT NULL DEFAULT '', UNIQUE(user_id, email));
        CREATE TABLE IF NOT EXISTS push (
            endpoint TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), session TEXT NOT NULL, p256dh TEXT NOT NULL, auth TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        ''')


def meta(db, key, default=None):
    row = db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_meta(db, key, value):
    db.execute('INSERT INTO meta VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, json.dumps(value)))


# ── 邮箱授权码加密：密钥在环境变量里，和数据库分开存放 ──────────────────
def _key():
    secret = os.environ.get('SUB_SECRET', '')
    if len(secret) < 32:
        if os.environ.get('SUB_ORIGIN', '').startswith('https://'):
            raise RuntimeError('SUB_SECRET 未配置')
        secret = 'local-development-only-secret-value'
    return hashlib.sha256(secret.encode()).digest()


def seal(text, owner):
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(_key()).encrypt(nonce, text.encode(), str(owner).encode())


def unseal(blob, owner):
    return AESGCM(_key()).decrypt(blob[:12], blob[12:], str(owner).encode()).decode()


# ── 设置与时间 ────────────────────────────────────────────
def settings_of(row):
    return {**DEFAULTS, **json.loads(row['settings'])}


def user_settings(db, uid):
    return settings_of(db.execute('SELECT settings FROM users WHERE id=?', (uid,)).fetchone())


def local_now(settings):
    return datetime.now(ZoneInfo(settings['tz']))


def today_of(db, uid):
    return local_now(user_settings(db, uid)).date()


def d(text):
    return date.fromisoformat(text)


# ── 合并扣费 ─────────────────────────────────────────────
def ignore_key(vendor, account=''):
    return f'{vendor}|{account.lower()}'


def is_mail(text):
    return '@' in text


def matches(sub, ev):
    """同一商家的这笔扣费是否属于这个订阅。"""
    if is_mail(sub['account']) and is_mail(ev['account']) and sub['account'].lower() != ev['account'].lower():
        return False
    if SERVICES.get(sub['vendor'], {}).get('multi'):
        if sub['plan'] and ev['plan']:
            return sub['plan'].lower() == ev['plan'].lower()
        return sub['currency'] == ev['currency'] and abs(sub['amount'] - ev['amount']) <= sub['amount'] * 0.15
    return True


def find_sub(db, uid, ev):
    rows = db.execute('SELECT * FROM subs WHERE user_id=? AND vendor=?', (uid, ev['vendor'])).fetchall()
    rows = [r for r in rows if matches(r, ev)]
    same = lambda a, b: bool(a) and a.lower() == b.lower()
    return max(rows, default=None, key=lambda r: (
        same(r['account'], ev['account']), same(r['plan'], ev['plan']), bool(ev['unit']) and (r['unit'], r['every']) == (ev['unit'], ev['every']),
        r['status'] == 'active', -abs(r['amount'] - ev['amount']) if r['currency'] == ev['currency'] else -10**9))


def money(amount, currency):
    sign = {'USD': '$', 'EUR': '€', 'CNY': '¥', 'GBP': '£', 'HKD': 'HK$', 'JPY': 'JP¥'}.get(currency, currency + ' ')
    return sign + (f'{amount / 100:.2f}'.removesuffix('.00'))


def notice(db, uid, sub_id, kind, title, body=''):
    db.execute('INSERT INTO notices(user_id,sub_id,kind,title,body,created) VALUES (?,?,?,?,?,?)', (uid, sub_id, kind, title, body, int(time.time())))


def label(sub):
    return f"{sub['name']} {sub['plan']}".strip()


def update_sub(db, sub_id, **fields):
    fields['updated'] = int(time.time() * 1000)
    db.execute(f"UPDATE subs SET {','.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), sub_id))


def first_time(db, uid, key):
    return db.execute('INSERT OR IGNORE INTO seen VALUES (?,?)', (uid, key)).rowcount > 0


def absorb(db, uid, ev, source, key=''):
    """处理一个识别事件，返回受影响的订阅 id（没有对应订阅时为 None）。"""
    if key and not first_time(db, uid, key):
        return None
    if db.execute('SELECT 1 FROM ignored WHERE user_id=? AND key IN (?,?,?)', (uid, ignore_key(ev['vendor'], ev['account']), ignore_key(ev['vendor']), bucket(ev))).fetchone():
        return None
    today, day = today_of(db, uid), ev['date']
    recent = (today - day).days <= 45
    sub = find_sub(db, uid, ev)
    if ev['kind'] == 'charge':
        return absorb_charge(db, uid, ev, source, sub, today)
    if ev['kind'] == 'trial':
        if sub:
            if sub['status'] == 'active' and not sub['trial_end'] and ev['next'] >= today:
                update_sub(db, sub['id'], trial_end=ev['next'].isoformat())
            return sub['id']
        if ev['next'] < today:
            return None
        return create_sub(db, uid, ev, source, anchor=ev['next'], trial_end=ev['next'].isoformat())
    if not sub:
        return None
    last = db.execute("SELECT max(date) FROM charges WHERE sub_id=? AND source<>'estimate'", (sub['id'],)).fetchone()[0]
    if last and d(last) > day:  # 后来又扣过费，这封旧通知不再算数
        return sub['id']
    if ev['kind'] == 'cancel':
        if sub['status'] == 'active':
            ends = ev['next'] or cycles.next_on(d(sub['anchor']), sub['unit'], sub['every'], day)
            update_sub(db, sub['id'], status='stopped', ends=ends.isoformat())
            if recent:
                notice(db, uid, sub['id'], 'cancel', f'{label(sub)} 已取消', f'可以用到 {ends.month}月{ends.day}日，之后不再扣费')
    elif ev['kind'] == 'failed':
        if (today - day).days <= 14:
            notice(db, uid, sub['id'], 'failed', f'{label(sub)} 扣款失败', '检查一下付款方式，以免服务中断')
    elif ev['kind'] == 'upcoming' and ev['next'] > today and sub['status'] == 'active':
        off = abs((cycles.nearest(d(sub['anchor']), sub['unit'], sub['every'], ev['next']) - ev['next']).days)
        fields = {'anchor': ev['next'].isoformat()} if off > 1 else {}
        if ev['amount'] and ev['currency'] == sub['currency'] and abs(ev['amount'] - sub['amount']) > sub['amount'] * 0.01:
            price_notice(db, uid, sub, ev, '下次')
            fields['amount'] = ev['amount']
        if fields:
            update_sub(db, sub['id'], **fields)
    return sub['id']


def price_notice(db, uid, sub, ev, when='最近一次'):
    up = ev['amount'] > sub['amount']
    notice(db, uid, sub['id'], 'price', f"{label(sub)} {'涨价了' if up else '变便宜了'}", f"{when}扣费 {money(ev['amount'], ev['currency'])}，之前是 {money(sub['amount'], sub['currency'])}")


def dup_window(unit, every):
    return max(2, min(12, int(cycles.length(unit, every) * 0.35))) if unit else 3


def add_charge(db, uid, sub_id, ev, source):
    return db.execute('INSERT INTO charges(user_id,sub_id,vendor,name,plan,amount,currency,date,unit,every,account,via,source,prorated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
        uid, sub_id, ev['vendor'], ev['name'], ev['plan'], ev['amount'], ev['currency'], ev['date'].isoformat(), ev['unit'], ev['every'],
        ev['account'], ev['via'], source, int(ev['prorated']))).lastrowid


def absorb_charge(db, uid, ev, source, sub, today):
    day = ev['date']
    if day > today + timedelta(days=1):
        return None
    window = dup_window(sub['unit'], sub['every']) if sub else 3
    near = lambda row: abs((d(row['date']) - day).days)
    rows = [r for r in db.execute('SELECT * FROM charges WHERE user_id=? AND vendor=? AND sub_id IS ? AND date BETWEEN ? AND ?', (
        uid, ev['vendor'], sub['id'] if sub else None, (day - timedelta(days=window)).isoformat(), (day + timedelta(days=window)).isoformat()))]
    if not sub:
        rows = [r for r in rows if not (is_mail(r['account']) and is_mail(ev['account']) and r['account'].lower() != ev['account'].lower())]
    for row in sorted(rows, key=near):
        if row['source'] == 'estimate':
            db.execute('DELETE FROM charges WHERE id=?', (row['id'],))
            continue
        same_amount = row['currency'] == ev['currency'] and row['amount'] == ev['amount']
        cross_source = row['source'] != source and near(row) <= 4 and not ev['prorated'] and not row['prorated']
        if same_amount and (not ev['plan'] or not row['plan'] or ev['plan'] == row['plan']) or cross_source:
            # 发票和收据、银行短信和邮件说的是同一笔；邮件里的信息更全，以邮件为准
            if source == 'mail' and row['source'] != 'mail':
                db.execute('DELETE FROM charges WHERE id=?', (row['id'],))
                continue
            return sub['id'] if sub else None
    add_charge(db, uid, sub['id'] if sub else None, ev, source)
    if not sub:
        return discover(db, uid, ev['vendor'], source)
    apply_charge(db, uid, sub, ev, today, source)
    return sub['id']


def apply_charge(db, uid, sub, ev, today, source):
    """用最新一笔真实扣费校准订阅的金额、周期和日期。"""
    later = db.execute("SELECT 1 FROM charges WHERE sub_id=? AND source<>'estimate' AND date>?", (sub['id'], ev['date'].isoformat())).fetchone()
    fields, covered = {}, ev['date']
    if ev['date'] < d(sub['started']):
        fields['started'] = ev['date'].isoformat()
    if not later:
        unit, every = (ev['unit'], ev['every']) if ev['unit'] else (sub['unit'], sub['every'])
        if (unit, every) != (sub['unit'], sub['every']):
            fields.update(unit=unit, every=every, anchor=ev['date'].isoformat())
        elif not ev['prorated']:
            due = cycles.nearest(d(sub['anchor']), unit, every, ev['date'])
            if abs((due - ev['date']).days) > 1:
                fields['anchor'] = ev['date'].isoformat()
            else:  # 早扣了一天也算这一期已付
                covered = max(covered, due)
        if ev['plan'] and ev['plan'] != sub['plan']:
            fields['plan'] = ev['plan']
        if not ev['prorated']:
            changed = ev['amount'] != sub['amount'] or ev['currency'] != sub['currency']
            # 银行短信可能是换汇后的金额，不拿它覆盖原币种价格
            if changed and (ev['currency'] == sub['currency'] or source == 'mail'):
                fields.update(amount=ev['amount'], currency=ev['currency'])
                if ev['currency'] == sub['currency'] and abs(ev['amount'] - sub['amount']) > sub['amount'] * 0.01 and (today - ev['date']).days <= 45 and not SERVICES.get(sub['vendor'], {}).get('usage'):
                    price_notice(db, uid, {**dict(sub), 'plan': ev['plan'] or sub['plan']}, ev)
        if ev['account'] and not sub['account']:
            fields['account'] = ev['account']
        if ev['via'] and not sub['via']:
            fields['via'] = ev['via']
        if sub['trial_end'] and d(sub['trial_end']) <= ev['date'] + timedelta(days=2):
            fields['trial_end'] = None
        if sub['status'] == 'stopped' and (not sub['ends'] or d(sub['ends']) <= ev['date'] + timedelta(days=3)):
            fields.update(status='active', ends=None)
        fields['rolled'] = max(sub['rolled'], covered.isoformat())
    if fields:
        update_sub(db, sub['id'], **fields)


def create_sub(db, uid, ev, source, anchor=None, **extra):
    service = SERVICES.get(ev['vendor'], {})
    day = (anchor or ev['date']).isoformat()
    now = int(time.time() * 1000)
    row = dict(id=secrets.token_urlsafe(12), user_id=uid, vendor=ev['vendor'], name=service.get('name', ev['name'])[:40], plan=ev['plan'], amount=ev['amount'],
               currency=ev['currency'] or 'USD', unit=ev['unit'] or 'month', every=ev['every'], anchor=day, started=min(day, ev['date'].isoformat()), ends=None, trial_end=None,
               status='active', account=ev['account'], payment='', via=ev['via'], category=service.get('cat', 'other'), note='', url=service.get('url', ''),
               source=source, rolled=ev['date'].isoformat(), created=now, updated=now, fresh=1)
    row.update(extra)
    db.execute(f"INSERT INTO subs({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    return row['id']


def bucket(row):
    """未归类扣费的分组：多订阅商家再按套餐或金额细分。"""
    extra = ''
    if SERVICES.get(row['vendor'], {}).get('multi'):
        extra = row['plan'].lower() or str(round(row['amount'], -2))
    return ignore_key(row['vendor'], row['account']) + '|' + extra


def analyse(rows):
    """一组同商家扣费 → (周期, 把握：auto / suggest / None)。"""
    last = rows[-1]
    known = last['vendor'] in SERVICES
    dates = [d(r['date']) for r in rows if not r['prorated']]
    regular = cycles.detect(dates, 2 if known else 3)
    amounts = sorted(r['amount'] for r in rows if r['currency'] == last['currency'])
    steady = amounts[-1] <= amounts[len(amounts) // 2] * 1.5
    if not known and not steady:
        return None, None
    stated = (last['unit'], last['every']) if last['unit'] else None
    cycle = stated or regular
    if known:
        if cycle:
            return cycle, 'auto'
        return (None, None) if SERVICES[last['vendor']].get('usage') or SERVICES[last['vendor']].get('multi') else (('month', 1), 'suggest')
    return cycle, 'suggest' if cycle else None


def groups(db, uid, vendor=None):
    out = {}
    for row in db.execute('SELECT * FROM charges WHERE user_id=? AND sub_id IS NULL' + (' AND vendor=?' if vendor else '') + ' ORDER BY date, id', (uid, vendor) if vendor else (uid,)):
        out.setdefault(bucket(row), []).append(row)
    return out


def adopt(db, uid, rows, cycle, source, **extra):
    """把一组扣费变成订阅。"""
    last = rows[-1]
    ev = {**dict(last), 'date': d(last['date']), 'unit': cycle[0], 'every': cycle[1]}
    sub_id = create_sub(db, uid, ev, source, started=rows[0]['date'], **extra)
    db.executemany('UPDATE charges SET sub_id=? WHERE id=?', [(sub_id, r['id']) for r in rows])
    return sub_id


def discover(db, uid, vendor, source):
    for rows in groups(db, uid, vendor).values():
        cycle, verdict = analyse(rows)
        if verdict == 'auto':
            sub_id = adopt(db, uid, rows, cycle, source)
    row = db.execute('SELECT id FROM subs WHERE user_id=? AND vendor=? ORDER BY created DESC LIMIT 1', (uid, vendor)).fetchone()
    return row and row['id']


def lapsed(sub, last, today):
    grace = 40 if cycles.length(sub['unit'], sub['every']) > 300 else 12
    due = cycles.next_on(d(sub['anchor']), sub['unit'], sub['every'], last + timedelta(days=max(2, int(cycles.length(sub['unit'], sub['every']) * 0.5))))
    return today > due + timedelta(days=grace), due


def settle(db, uid):
    """一次扫描或导入结束后：早就没再扣费的新发现直接归到“已停止”。"""
    today = today_of(db, uid)
    for sub in db.execute("SELECT * FROM subs WHERE user_id=? AND fresh=1 AND status='active' AND source<>'manual' AND created>?", (uid, int((time.time() - 86400) * 1000))).fetchall():
        last = db.execute("SELECT max(date) FROM charges WHERE sub_id=? AND source<>'estimate'", (sub['id'],)).fetchone()[0]
        if last:
            gone, due = lapsed(sub, d(last), today)
            if gone:
                update_sub(db, sub['id'], status='stopped', ends=due.isoformat(), fresh=0)
    # 不成规律的一次性消费不必长期留着
    db.execute('DELETE FROM charges WHERE user_id=? AND sub_id IS NULL AND date<?', (uid, (today - timedelta(days=430)).isoformat()))


def roll(db, uid):
    """日子到了但没收到凭证的，先按预计金额记一笔；凭证到了再替换。"""
    today = today_of(db, uid)
    has_mail = db.execute("SELECT 1 FROM mailboxes WHERE user_id=? AND error='' AND scanned>?", (uid, int(time.time()) - 3 * 86400)).fetchone()
    for sub in db.execute("SELECT * FROM subs WHERE user_id=? AND rolled<?", (uid, today.isoformat())).fetchall():
        tracked = sub['source'] == 'mail'
        until = today - timedelta(days=3 if tracked else 0)
        if sub['ends']:
            until = min(until, d(sub['ends']) - timedelta(days=1))
        start = d(sub['rolled']) + timedelta(days=1)
        if until < start:
            continue
        window = dup_window(sub['unit'], sub['every'])
        for day in cycles.between(d(sub['anchor']), sub['unit'], sub['every'], start, until):
            if sub['trial_end'] and day < d(sub['trial_end']):
                continue
            if db.execute('SELECT 1 FROM charges WHERE sub_id=? AND date BETWEEN ? AND ?', (sub['id'], (day - timedelta(days=window)).isoformat(), (day + timedelta(days=window)).isoformat())).fetchone():
                continue
            add_charge(db, uid, sub['id'], {**dict(sub), 'date': day, 'prorated': 0}, 'estimate')
        update_sub(db, sub['id'], rolled=until.isoformat(), **({'trial_end': None} if sub['trial_end'] and d(sub['trial_end']) <= until else {}))
        if tracked and has_mail and sub['status'] == 'active' and not sub['trial_end']:
            last = db.execute("SELECT max(date) FROM charges WHERE sub_id=? AND source<>'estimate'", (sub['id'],)).fetchone()[0]
            if last:
                gone, due = lapsed(sub, d(last), today)
                if gone and first_time(db, uid, f"missing:{sub['id']}:{due}"):
                    notice(db, uid, sub['id'], 'missing', f'{label(sub)} 还在续费吗？', f'没有收到 {due.month}月{due.day}日 前后的扣费邮件')


def suggestions(db, uid):
    ignored = {r[0] for r in db.execute('SELECT key FROM ignored WHERE user_id=?', (uid,))}
    today, out = today_of(db, uid), []
    for key, rows in groups(db, uid).items():
        last = rows[-1]
        if key in ignored or {ignore_key(last['vendor'], last['account']), ignore_key(last['vendor'])} & ignored:
            continue
        cycle, verdict = analyse(rows)
        if not verdict or (today - d(last['date'])).days > cycles.length(*cycle) + 40:
            continue
        out.append(dict(key=key, vendor=last['vendor'], name=SERVICES.get(last['vendor'], {}).get('name', last['name']), plan=last['plan'], amount=last['amount'], currency=last['currency'],
                        unit=cycle[0], every=cycle[1], date=last['date'], count=len(rows), account=last['account'], via=last['via']))
    return sorted(out, key=lambda x: x['date'], reverse=True)[:30]


# ── 手动编辑 ─────────────────────────────────────────────
def clean_text(body, key, limit, required=''):
    value = body.get(key) or ''
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(required or '内容过长')
    return value.strip()


def clean_day(value, message='日期无效'):
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(message) from None
    if not 2000 <= day.year <= 2100:
        raise ValueError(message)
    return day


def save_sub(db, uid, body, categories):
    name = clean_text(body, 'name', 40, '请填写名称')
    amount, every = body.get('amount'), body.get('every')
    if type(amount) is not int or not 0 <= amount <= 10**10:
        raise ValueError('请填写正确的金额')
    if body.get('unit') not in cycles.UNITS or type(every) is not int or not 1 <= every <= 60:
        raise ValueError('扣费周期无效')
    currency = body.get('currency')
    if not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency):
        raise ValueError('币种无效')
    if body.get('category') not in categories:
        raise ValueError('分类无效')
    url = clean_text(body, 'url', 300)
    if url and not re.match(r'https?://', url):
        raise ValueError('管理链接需要以 http:// 或 https:// 开头')
    anchor = clean_day(body.get('anchor'), '请选择扣费日期')
    trial = clean_day(body['trial_end']) if body.get('trial_end') else None
    vendor = body.get('vendor') if body.get('vendor') in SERVICES else vendor_key(name)
    if not vendor:
        raise ValueError('请填写名称')
    fields = dict(vendor=vendor, name=name, plan=clean_text(body, 'plan', 30), amount=amount, currency=currency, unit=body['unit'], every=every, anchor=anchor.isoformat(),
                  trial_end=trial and trial.isoformat(), account=clean_text(body, 'account', 80), payment=clean_text(body, 'payment', 40),
                  category=body['category'], note=clean_text(body, 'note', 500), url=url, fresh=0)
    today = today_of(db, uid)
    sub_id = body.get('id')
    if sub_id:
        old = db.execute('SELECT * FROM subs WHERE id=? AND user_id=?', (sub_id, uid)).fetchone()
        if not old:
            raise ValueError('这个订阅已被删除')
        if (old['anchor'], old['unit'], old['every']) != (fields['anchor'], fields['unit'], every):
            # 改了日期后，之前按旧日期预计的记录作废重算
            db.execute("DELETE FROM charges WHERE sub_id=? AND source='estimate' AND date>=?", (sub_id, min(fields['anchor'], old['anchor'])))
            fields['rolled'] = min(old['rolled'], (anchor - timedelta(days=1)).isoformat())
        update_sub(db, sub_id, **fields)
    else:
        if db.execute('SELECT count(*) FROM subs WHERE user_id=?', (uid,)).fetchone()[0] >= 500:
            raise ValueError('最多保存 500 个订阅')
        db.execute('DELETE FROM ignored WHERE user_id=? AND key LIKE ?', (uid, vendor.replace('%', '') + '|%'))
        ev = dict(vendor=vendor, name=name, plan='', amount=amount, currency=currency, date=min(anchor, today), unit=body['unit'], every=every, account='', via='')
        sub_id = create_sub(db, uid, ev, 'manual', anchor=anchor, started=anchor.isoformat(), rolled=(anchor - timedelta(days=1)).isoformat())
        update_sub(db, sub_id, **fields)
        # 之前识别到但没归类的同商家扣费，归到这个订阅下
        sub = db.execute('SELECT * FROM subs WHERE id=?', (sub_id,)).fetchone()
        loose = [r for rows in groups(db, uid, vendor).values() for r in rows if matches(sub, r)]
        db.executemany('UPDATE charges SET sub_id=? WHERE id=?', [(sub_id, r['id']) for r in loose])
    roll(db, uid)
    return sub_id


def snapshot(db, uid):
    """前端需要的全部数据。"""
    roll(db, uid)
    user = db.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
    settings = settings_of(user)
    today = local_now(settings).date()
    rows = lambda sql, *args: [dict(r) for r in db.execute(sql, args)]
    return dict(
        username=user['username'], settings=settings, today=today.isoformat(), rates=meta(db, 'rates', {}), ratesDate=meta(db, 'rates_date', ''),
        subs=rows(f"SELECT {','.join(SUB_FIELDS)} FROM subs WHERE user_id=? ORDER BY created", uid),
        charges=rows('SELECT id,sub_id,amount,currency,date,plan,source,prorated FROM charges WHERE user_id=? AND sub_id IS NOT NULL AND date>=? ORDER BY date DESC', uid, (today - timedelta(days=800)).isoformat()),
        suggestions=suggestions(db, uid),
        notices=rows('SELECT id,sub_id,kind,title,body,created FROM notices WHERE user_id=? ORDER BY id DESC LIMIT 20', uid),
        mailboxes=rows('SELECT id,email,scanned,found,error FROM mailboxes WHERE user_id=? ORDER BY id', uid),
        ingestToken=user['ingest_token'], calendarToken=user['calendar_token'], pushKey=meta(db, 'vapid', {}).get('public', ''),
        pushCount=db.execute('SELECT count(*) FROM push WHERE user_id=?', (uid,)).fetchone()[0])
