"""IMAP 只读扫描：先看标题，只下载像收据的邮件，识别完立即丢弃原文。"""
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
from email.header import decode_header, make_header
from email.policy import compat32
from email.utils import parseaddr, parsedate_to_datetime
import hashlib
import imaplib
import json
import re
import ssl
import threading
import time
from zoneinfo import ZoneInfo

import store
from recognize import MONEY, SUBJECT_FILTER, clean, html_text, recognize_mail

# 只允许连接这些服务器，避免被当成端口扫描器
HOSTS = {
    'imap.gmail.com': ('gmail.com', 'googlemail.com'), 'imap.qq.com': ('qq.com', 'foxmail.com', 'vip.qq.com'), 'imap.163.com': ('163.com',), 'imap.126.com': ('126.com',),
    'imap.mail.me.com': ('icloud.com', 'me.com', 'mac.com'), 'imap.mail.yahoo.com': ('yahoo.com', 'yahoo.it', 'yahoo.fr', 'yahoo.de', 'yahoo.co.uk'),
    'imap.aliyun.com': ('aliyun.com',), 'imap.sina.com': ('sina.com',), 'imap.exmail.qq.com': (), 'imap.qiye.aliyun.com': (), 'imapmail.libero.it': ('libero.it',),
    'imap.gmx.com': ('gmx.com', 'gmx.net', 'gmx.de'), 'imap.fastmail.com': ('fastmail.com',), 'imap.zoho.com': ('zoho.com',), 'imap.zoho.eu': ('zohomail.eu',),
}
HOST_OF = {domain: host for host, domains in HOSTS.items() for domain in domains}
FIRST_SCAN_DAYS = 430
MAX_HEADERS = 40000
progress = {}  # mailbox id -> {'done': n, 'total': n}
_lock = threading.Lock()
_slots = threading.BoundedSemaphore(2)
imaplib.Commands['ID'] = ('NONAUTH', 'AUTH', 'SELECTED')


class LoginFailed(Exception):
    pass


def login(host, address, password):
    try:
        box = imaplib.IMAP4_SSL(host, 993, ssl_context=ssl.create_default_context(), timeout=25)
    except (OSError, imaplib.IMAP4.error) as exc:
        raise ConnectionError('暂时连不上邮箱服务器，请稍后再试') from exc
    try:
        box.login(address, password)
    except imaplib.IMAP4.error as exc:
        try:
            box.logout()
        except Exception:
            pass
        raise LoginFailed('登录失败：请确认已开启 IMAP，并且填的是授权码（应用专用密码），不是邮箱登录密码') from exc
    try:  # 网易邮箱要求客户端先表明身份，否则拒绝读取
        box._simple_command('ID', '("name" "SubscriptionManager" "version" "1.0")')
    except Exception:
        pass
    return box


def folders(box):
    """Gmail 用“所有邮件”；其他邮箱用收件箱和归档。"""
    found = {}
    status, rows = box.list()
    for row in rows or []:
        m = re.match(rb'\((?P<flags>[^)]*)\) (?:"[^"]*"|NIL) (?P<name>.+)$', row if isinstance(row, bytes) else b'')
        if m:
            flags = m['flags'].lower()
            for flag in (b'\\all', b'\\archive'):
                if flag in flags.split():
                    found[flag] = m['name'].decode('ascii', 'replace')
    if b'\\all' in found:
        return [found[b'\\all']]
    return ['INBOX'] + ([found[b'\\archive']] if b'\\archive' in found else [])


def header(value):
    try:
        return re.sub(r'\s+', ' ', str(make_header(decode_header(value or '')))).strip()
    except Exception:
        return re.sub(r'\s+', ' ', str(value or '')).strip()


def interesting(sender, subject):
    return '@' in parseaddr(sender)[1] and bool(SUBJECT_FILTER.search(subject[:300]))


def body_text(message):
    plain, rich = '', ''
    for part in message.walk():
        if part.is_multipart() or part.get_filename():
            continue
        kind = part.get_content_type()
        if kind not in ('text/plain', 'text/html'):
            continue
        raw = part.get_payload(decode=True) or b''
        charset = part.get_content_charset() or 'utf-8'
        try:
            text = raw.decode('gb18030' if charset.lower() in ('gb2312', 'gbk') else charset, 'replace')
        except LookupError:
            text = raw.decode('utf-8', 'replace')
        if kind == 'text/html':
            rich += html_text(text) + '\n'
        else:
            plain += clean(text) + '\n'
    if rich and (MONEY.search(rich) or not MONEY.search(plain)):
        return rich
    return plain or rich


def fetched(rows):
    """imaplib 的 FETCH 返回里挑出 (uid, 内容)。"""
    for row in rows or []:
        if isinstance(row, tuple):
            m = re.search(rb'UID (\d+)', row[0])
            if m:
                yield int(m[1]), row[1]


def when_of(message):
    try:
        stamp = parsedate_to_datetime(message['Date'])
        stamp = stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
        return stamp
    except Exception:
        return datetime.now(timezone.utc)


def scan_folder(box, folder, state, account, tz, on_event, tick):
    status, _ = box.select(folder if folder.startswith('"') or re.fullmatch(r'[\w/\[\].-]+', folder) else f'"{folder}"', readonly=True)
    if status != 'OK':
        return state
    validity = (box.response('UIDVALIDITY')[1] or [b'0'])[0]
    validity = int(validity or 0)
    if state.get('validity') == validity and state.get('uid'):
        status, data = box.uid('SEARCH', None, f'UID {state["uid"] + 1}:*')
        floor = state['uid']
    else:
        since = (datetime.now() - timedelta(days=FIRST_SCAN_DAYS))
        month = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[since.month - 1]
        status, data = box.uid('SEARCH', None, f'SINCE {since.day}-{month}-{since.year}')
        floor = 0
    if status != 'OK':
        raise ConnectionError('邮箱搜索失败，请稍后再试')
    uids = [u for u in map(int, (data[0] or b'').split()) if u > floor][-MAX_HEADERS:]
    picked = []
    for i in range(0, len(uids), 400):
        batch = uids[i:i + 400]
        _, rows = box.uid('FETCH', ','.join(map(str, batch)), '(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])')
        for uid, raw in fetched(rows):
            message = message_from_bytes(raw, policy=compat32)
            if interesting(header(message['From']), header(message['Subject'])):
                picked.append(uid)
        tick(min(i + 400, len(uids)), len(uids) * 2)
    found = []
    for i in range(0, len(picked), 20):
        batch = picked[i:i + 20]
        _, rows = box.uid('FETCH', ','.join(map(str, batch)), '(UID BODY.PEEK[]<0.600000>)')
        for uid, raw in fetched(rows):
            message = message_from_bytes(raw, policy=compat32)
            stamp = when_of(message)
            ident = message['Message-ID'] or f'{folder}:{validity}:{uid}'
            try:
                events = recognize_mail(header(message['From']), header(message['Subject']), body_text(message), stamp.astimezone(tz).date(), account)
            except Exception as exc:  # 单封怪异邮件不影响整次扫描
                print('mail parse error:', type(exc).__name__, flush=True)
                continue
            digest = hashlib.sha256(ident.strip().encode('utf-8', 'replace')).hexdigest()[:24]
            found += [(stamp, f'mail:{digest}:{n}', ev) for n, ev in enumerate(events)]
        tick(len(uids) + len(uids) * (i + len(batch)) // max(1, len(picked)), len(uids) * 2)
    found.sort(key=lambda x: x[0])
    on_event(found)
    return {'validity': validity, 'uid': max(uids, default=state.get('uid', 0) if floor else 0)}


def scan(mailbox_id):
    """扫描一个邮箱；同一邮箱不会并行扫描。"""
    with _lock:
        if mailbox_id in progress:
            return
        progress[mailbox_id] = {'done': 0, 'total': 0}
    try:
        with _slots:
            _scan(mailbox_id)
    finally:
        progress.pop(mailbox_id, None)


def _scan(mailbox_id):
    with store.connect() as db:
        row = db.execute('SELECT * FROM mailboxes WHERE id=?', (mailbox_id,)).fetchone()
        if not row:
            return
        db.execute('UPDATE mailboxes SET attempted=? WHERE id=?', (int(time.time()), mailbox_id))
        tz = ZoneInfo(store.user_settings(db, row['user_id'])['tz'])
    uid, state, error = row['user_id'], json.loads(row['state']), ''
    recognized = 0

    def on_event(found):
        nonlocal recognized
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM mailboxes WHERE id=?', (mailbox_id,)).fetchone():
                return
            for _, key, ev in found:
                store.absorb(db, uid, ev, 'mail', key)
            store.settle(db, uid)
        recognized += len(found)

    box = None
    try:
        box = login(row['host'], row['email'], store.unseal(row['secret'], uid))
        for folder in folders(box):
            state[folder] = scan_folder(box, folder, state.get(folder, {}), row['email'], tz, on_event, lambda done, total: progress.get(mailbox_id, {}).update(done=done, total=total))
    except LoginFailed:
        error = '授权码已失效，请重新连接这个邮箱'
    except Exception as exc:
        error = str(exc) if isinstance(exc, ConnectionError) and str(exc).startswith('暂时') else '扫描中断，稍后会自动重试'
        print('mail scan error:', type(exc).__name__, exc, flush=True)
    finally:
        if box:
            try:
                box.logout()
            except Exception:
                pass
    with store.connect() as db:
        if error.startswith('授权码') and not row['error'].startswith('授权码'):
            store.notice(db, uid, None, 'mailbox', '邮箱需要重新连接', f"{row['email']} 的授权码已失效")
        if error:
            db.execute('UPDATE mailboxes SET state=?, error=?, found=found+? WHERE id=?', (json.dumps(state), error, recognized, mailbox_id))
        else:
            db.execute("UPDATE mailboxes SET state=?, error='', scanned=?, found=found+? WHERE id=?", (json.dumps(state), int(time.time()), recognized, mailbox_id))


def start(mailbox_id):
    threading.Thread(target=scan, args=(mailbox_id,), daemon=True).start()
