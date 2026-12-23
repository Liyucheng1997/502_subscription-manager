"""后台任务：定时扫描邮箱、更新汇率、发送扣费提醒。"""
from datetime import datetime, timedelta, timezone
import os
import threading
import time
import urllib.request
from xml.etree import ElementTree

import cycles
import mailbox
import push
import store

SCAN_EVERY = 3 * 3600
ECB = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
ORIGIN = os.environ.get('SUB_ORIGIN', 'http://127.0.0.1:4982')


def refresh_rates():
    """欧洲央行每日参考汇率：1 EUR = x 外币。"""
    with urllib.request.urlopen(urllib.request.Request(ECB, headers={'User-Agent': 'subscription-manager'}), timeout=20) as res:
        root = ElementTree.fromstring(res.read(200000))
    rates = {'EUR': 1.0}
    day = ''
    for node in root.iter():
        day = node.get('time') or day
        if node.get('currency'):
            rates[node.get('currency')] = float(node.get('rate'))
    if len(rates) < 10:
        raise ValueError('rates incomplete')
    with store.connect() as db:
        store.set_meta(db, 'rates', rates)
        store.set_meta(db, 'rates_date', day)
        store.set_meta(db, 'rates_checked', int(time.time()))


def upcoming(sub, today):
    """下一次扣费日；已停止或之后不再扣费返回 None。"""
    if sub['status'] != 'active':
        return None
    start = max(today, store.d(sub['rolled']) + timedelta(days=1))
    if sub['trial_end']:
        start = max(start, store.d(sub['trial_end']))
    day = cycles.next_on(store.d(sub['anchor']), sub['unit'], sub['every'], start)
    return None if sub['ends'] and day >= store.d(sub['ends']) else day


def reminders(db, uid, settings, today):
    out = []
    word = {0: '今天', 1: '明天', 2: '后天'}
    for sub in db.execute("SELECT * FROM subs WHERE user_id=? AND status='active'", (uid,)).fetchall():
        day = upcoming(sub, today)
        if not day:
            continue
        left = (day - today).days
        trial = sub['trial_end'] and store.d(sub['trial_end']) >= today
        lead = max(2, settings['remindMonth']) if trial else settings['remindYear'] if cycles.length(sub['unit'], sub['every']) > 100 else settings['remindMonth']
        if lead < 0 or left > lead:
            continue
        key = f"remind:{sub['id']}:{day}"
        if not store.first_time(db, uid, key):
            continue
        amount = store.money(sub['amount'], sub['currency']) if sub['amount'] else ''
        rel = word.get(left, f'{left} 天后')
        title = f"{store.label(sub)} {rel}{'试用到期' if trial else '扣费'} {amount}".strip()
        out.append(dict(title=title, body=f"{day.month}月{day.day}日{'，不想继续记得先取消' if trial or left > 2 else ''}", tag=key, url=f"/#sub={sub['id']}"))
    return out


def deliver(db, uid, messages):
    vapid = store.meta(db, 'vapid')
    targets = [dict(r) for r in db.execute('SELECT push.* FROM push JOIN sessions ON sessions.token=push.session WHERE push.user_id=? AND expires>?', (uid, int(time.time())))]
    db.commit()  # 发送期间不占着写锁
    sent = 0
    for target in targets:
        for message in messages:
            ok = push.send(target, message, vapid, ORIGIN if ORIGIN.startswith('https') else 'https://example.com')
            sent += ok is True
            if ok is None:
                db.execute('DELETE FROM push WHERE endpoint=?', (target['endpoint'],))
                break
    db.commit()
    return sent


def notify_all():
    with store.connect() as db:
        users = db.execute('SELECT id, settings FROM users').fetchall()
    for user in users:
        try:
            notify(user)
        except Exception as exc:  # 一个账号出错不影响其他人
            print('notify error:', type(exc).__name__, exc, flush=True)


def notify(user):
    with store.connect() as db:
        settings = store.settings_of(user)
        now = store.local_now(settings)
        store.roll(db, user['id'])
        messages = []
        listening = db.execute('SELECT 1 FROM push WHERE user_id=?', (user['id'],)).fetchone()
        if listening and now.hour >= settings['remindHour']:
            messages = reminders(db, user['id'], settings, now.date())
        if 8 <= now.hour < 22:
            fresh = db.execute('SELECT * FROM notices WHERE user_id=? AND pushed=0', (user['id'],)).fetchall()
            messages += [dict(title=n['title'], body=n['body'], tag=f"notice:{n['id']}", url=f"/#sub={n['sub_id']}" if n['sub_id'] else '/') for n in fresh[:5]]
            db.execute('UPDATE notices SET pushed=1 WHERE user_id=?', (user['id'],))
        db.commit()
        if messages:
            deliver(db, user['id'], messages)


def tick(state):
    now = time.time()
    with store.connect() as db:
        due = [r['id'] for r in db.execute('SELECT id FROM mailboxes WHERE attempted<?', (int(now) - SCAN_EVERY,))]
        checked = store.meta(db, 'rates_checked', 0)
    for mailbox_id in due:
        if mailbox_id not in mailbox.progress:
            mailbox.start(mailbox_id)
    if now - checked > 12 * 3600 and now - state.get('rates', 0) > 1800:
        state['rates'] = now
        refresh_rates()
    if now - state.get('notify', 0) > 300:
        state['notify'] = now
        notify_all()


def run():
    with store.connect() as db:
        if not store.meta(db, 'vapid'):
            store.set_meta(db, 'vapid', push.new_vapid())

    def loop():
        state = {}
        while True:
            try:
                tick(state)
            except Exception as exc:
                print('job error:', type(exc).__name__, exc, flush=True)
            time.sleep(30)
    threading.Thread(target=loop, daemon=True).start()


def calendar(db, user):
    """iCalendar 订阅源：未来一年的扣费日。"""
    settings = store.settings_of(user)
    today = store.local_now(settings).date()
    esc = lambda s: s.replace('\\', '\\\\').replace(';', r'\;').replace(',', r'\,').replace('\n', r'\n')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//subscription//CN', 'CALSCALE:GREGORIAN', 'X-WR-CALNAME:订阅扣费', 'REFRESH-INTERVAL;VALUE=DURATION:PT12H', 'X-PUBLISHED-TTL:PT12H']
    for sub in db.execute("SELECT * FROM subs WHERE user_id=? AND status='active'", (user['id'],)).fetchall():
        first = upcoming(sub, today)
        if not first:
            continue
        lead = max(0, settings['remindYear'] if cycles.length(sub['unit'], sub['every']) > 100 else settings['remindMonth'])
        for day in cycles.between(store.d(sub['anchor']), sub['unit'], sub['every'], first, today + timedelta(days=400)):
            title = f"{store.label(sub)} 扣费 {store.money(sub['amount'], sub['currency'])}"
            trigger = f'-PT{lead * 24 - 9}H' if lead else 'PT9H'
            lines += ['BEGIN:VEVENT', f"UID:{sub['id']}-{day}@subscription", f'DTSTAMP:{stamp}', f'DTSTART;VALUE=DATE:{day:%Y%m%d}', f'SUMMARY:{esc(title)}', 'TRANSP:TRANSPARENT',
                      'BEGIN:VALARM', 'ACTION:DISPLAY', f'DESCRIPTION:{esc(title)}', f'TRIGGER:{trigger}', 'END:VALARM', 'END:VEVENT']
    lines.append('END:VCALENDAR')
    out = []
    for line in lines:  # 每行最多 75 字节
        raw = line.encode()
        while len(raw) > 73:
            cut = 73
            while raw[cut] & 0xC0 == 0x80:
                cut -= 1
            out.append(raw[:cut])
            raw = b' ' + raw[cut:]
        out.append(raw)
    return b'\r\n'.join(out) + b'\r\n'
