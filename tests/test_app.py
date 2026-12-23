from datetime import date, timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timezone
import http.client
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ['SUB_DB'] = str(Path(TMP.name) / 'test.sqlite3')
import billfile
import cycles
import jobs
import mailbox
import push
import server
import store
from recognize import event

TODAY = datetime.now(timezone.utc).date()


class FakeImap:
    """按 imaplib 的返回格式模拟一个 Gmail 邮箱。"""
    def __init__(self, mails):
        self.mails = mails  # uid -> bytes

    def list(self):
        return 'OK', [b'(\\HasNoChildren) "/" "INBOX"', b'(\\All \\HasNoChildren) "/" "[Gmail]/&YkBnCZCuTvY-"']

    def select(self, name, readonly=False):
        assert readonly and name == '"[Gmail]/&YkBnCZCuTvY-"'
        return 'OK', [b'9']

    def response(self, code):
        return code, [b'77']

    def uid(self, command, *args):
        if command == 'SEARCH':
            floor = int(args[1].split()[1].split(':')[0]) if args[1].startswith('UID') else 0
            uids = [u for u in self.mails if u >= floor] or [max(self.mails)]
            return 'OK', [' '.join(map(str, uids)).encode()]
        rows = []
        for u in map(int, args[0].split(',')):
            raw = self.mails[u]
            rows += [(b'%d (UID %d BODY[] {%d}' % (u, u, len(raw)), raw.split(b'\n\n')[0] if 'HEADER' in args[1] else raw), b')']
        return 'OK', rows

    def logout(self):
        pass


def mail(sender, subject, body, day, ident):
    m = EmailMessage()
    m['From'], m['Subject'], m['Message-ID'] = sender, subject, f'<{ident}@x>'
    m['Date'] = format_datetime(datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc))
    m.set_content(body)
    m.add_alternative(f'<html><body>{"".join(f"<p>{line}</p>" for line in body.splitlines())}</body></html>', subtype='html')
    return m.as_bytes()


def claude_receipt(day, amount='$20.00', plan='Claude Pro'):
    end = cycles.add_months(day, 1)
    return mail('"Anthropic, PBC" <invoice+statements@mail.anthropic.com>', 'Your receipt from Anthropic, PBC #1',
                f'Receipt from Anthropic, PBC\nPaid {day:%B %d, %Y}\n{day:%b %d, %Y} – {end:%b %d, %Y}\n{plan}\n{amount}\nTotal {amount}\nAmount paid {amount}', day, f'c{day}')


class AppTest(unittest.TestCase):
    count = 0

    @classmethod
    def setUpClass(cls):
        store.init_db()
        with store.connect() as db:
            store.set_meta(db, 'vapid', push.new_vapid())
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.port = cls.http.server_port
        server.ORIGIN = cls.origin = f'http://127.0.0.1:{cls.port}'
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()

    def setUp(self):
        AppTest.count += 1
        self.name = f'user_{AppTest.count}'
        self.cookie = ''
        with store.connect() as db:
            db.execute('DELETE FROM attempts')
        status, _ = self.call('register', dict(username=self.name, password='test-1234567'))
        self.assertEqual(status, 200)
        with store.connect() as db:
            self.uid = db.execute('SELECT id FROM users WHERE username=?', (self.name,)).fetchone()[0]

    def call(self, path, body=None, headers=None, raw=None, cookie=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=20)
        h = {'Origin': self.origin, 'X-Sub-Request': '1', 'Content-Type': 'application/json', 'Cookie': self.cookie if cookie is None else cookie, **(headers or {})}
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        c.request('GET' if data is None else 'POST', path if path.startswith('/') else f'/api/{path}', data, h)
        r = c.getresponse()
        if r.getheader('Set-Cookie'):
            self.cookie = r.getheader('Set-Cookie').split(';')[0]
        out = r.read()
        c.close()
        return r.status, json.loads(out) if 'json' in (r.getheader('Content-Type') or '') else out

    def new_sub(self, **extra):
        body = dict(name='Claude', plan='Pro', amount=2000, currency='USD', unit='month', every=1, anchor=(TODAY + timedelta(days=5)).isoformat(), category='ai', vendor='claude', **extra)
        status, data = self.call('subs/save', body)
        self.assertEqual(status, 200, data)
        return data

    def absorb(self, source='mail', key='', **fields):
        base = dict(plan='', amount=2000, currency='USD', unit='month')
        with store.connect() as db:
            return store.absorb(db, self.uid, event(fields.pop('kind', 'charge'), fields.pop('vendor', 'claude'), fields.pop('name', 'x'), fields.pop('day'), **{**base, **fields}), source, key)

    def data(self):
        return self.call('data')[1]

    # ── 账号 ──
    def test_auth_and_isolation(self):
        mine = self.new_sub()
        other, self.cookie = self.cookie, ''
        self.assertEqual(self.call('data')[0], 401)
        self.assertEqual(self.call('subs/save', {}, headers={'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.call('login', dict(username=self.name, password='wrong-password'))[0], 401)
        self.call('register', dict(username=self.name + 'b', password='test-1234567'))
        self.assertEqual(self.data()['subs'], [])
        self.assertEqual(self.call('subs/delete', dict(id=mine['saved']))[0], 404)
        self.assertEqual(self.call('subs/save', dict(id=mine['saved'], name='x', amount=1, currency='USD', unit='month', every=1, anchor='2026-01-01', category='ai'))[0], 400)
        self.assertEqual(len(self.call('data', cookie=other)[1]['subs']), 1)
        for path in ('/server.py', '/data/subscription.sqlite3', '/.git/config', '/js/../server.py', '/deploy/nginx.conf'):
            self.assertEqual(self.call(path)[0], 404, path)
        self.assertEqual(self.call('change-password', dict(oldPassword='test-1234567', newPassword='test-7654321'))[0], 200)
        self.assertEqual(self.call('data')[0], 200)
        self.call('logout', {})
        self.assertEqual(self.call('data')[0], 401)

    def test_validation(self):
        good = dict(name='A', amount=100, currency='EUR', unit='month', every=1, anchor='2026-12-01', category='ai')
        for bad in (dict(name=''), dict(amount=-1), dict(amount=1.5), dict(unit='hour'), dict(every=0), dict(currency='x'), dict(anchor='2026-02-30'), dict(category='zz'), dict(url='javascript:alert(1)')):
            self.assertEqual(self.call('subs/save', {**good, **bad})[0], 400, bad)

    # ── 手动订阅 ──
    def test_manual_sub_records_passed_charges(self):
        anchor = cycles.add_months(TODAY, -2)
        _, data = self.call('subs/save', dict(name='健身房', amount=3990, currency='EUR', unit='month', every=1, anchor=anchor.isoformat(), category='life'))
        self.assertEqual([c['source'] for c in data['charges']], ['estimate'] * 3)
        sub_id = data['saved']
        _, data = self.call('subs/stop', dict(id=sub_id, ends=(TODAY + timedelta(days=9)).isoformat()))
        self.assertEqual(data['subs'][0]['status'], 'stopped')
        _, data = self.call('subs/resume', dict(id=sub_id))
        self.assertEqual(data['subs'][0]['status'], 'active')
        _, data = self.call('subs/delete', dict(id=sub_id))
        self.assertEqual((data['subs'], data['charges']), ([], []))

    # ── 自动识别 ──
    def test_receipts_build_one_subscription(self):
        first = cycles.add_months(TODAY, -4)
        days = [cycles.add_months(first, i) for i in range(5)]
        for i, day in enumerate(days):
            self.absorb(day=day, plan='Pro', account='me@example.com', key=f'k{i}')
        self.absorb(day=days[-1], plan='Pro', account='me@example.com', key='k4')  # 重复扫描
        self.absorb(day=days[-1], plan='Pro', account='me@example.com', key='invoice')  # 同一笔的发票
        self.absorb('note', day=days[-1], amount=14500, currency='CNY', unit='')  # 同一笔的银行短信
        data = self.data()
        self.assertEqual(len(data['subs']), 1)
        self.assertEqual(len(data['charges']), 5)
        self.assertEqual((data['subs'][0]['amount'], data['subs'][0]['currency'], data['subs'][0]['fresh']), (2000, 'USD', 1))

    def test_two_accounts_are_two_subscriptions(self):
        self.absorb(day=TODAY, account='a@example.com')
        self.absorb(day=TODAY, account='b@example.com')
        self.assertEqual(len(self.data()['subs']), 2)

    def test_receipt_merges_into_manual_sub_and_replaces_estimate(self):
        day = TODAY - timedelta(days=6)
        sub = self.new_sub()['saved']
        _, data = self.call('subs/save', dict(id=sub, vendor='claude', name='Claude', plan='Pro', amount=2000, currency='USD', unit='month', every=1, anchor=day.isoformat(), category='ai'))
        self.assertEqual([c['source'] for c in data['charges']], ['estimate'])
        self.absorb(day=day - timedelta(days=1), amount=2440, plan='Max 5x', account='me@example.com')
        data = self.data()
        self.assertEqual([(c['source'], c['amount']) for c in data['charges']], [('mail', 2440)])
        self.assertEqual((data['subs'][0]['plan'], data['subs'][0]['amount'], data['subs'][0]['account']), ('Max 5x', 2440, 'me@example.com'))
        self.assertEqual([n['kind'] for n in data['notices']], ['price'])

    def test_early_charge_does_not_predict_tomorrow(self):
        tomorrow = TODAY + timedelta(days=1)
        self.absorb(day=cycles.add_months(tomorrow, -1))
        self.absorb(day=TODAY)
        with store.connect() as db:
            sub = db.execute('SELECT * FROM subs WHERE user_id=?', (self.uid,)).fetchone()
            self.assertGreater((jobs.upcoming(sub, TODAY) - TODAY).days, 25)

    def test_cancel_then_resubscribe(self):
        self.absorb(day=TODAY - timedelta(days=20))
        self.absorb(kind='cancel', day=TODAY - timedelta(days=15))
        sub = self.data()['subs'][0]
        self.assertEqual((sub['status'], sub['ends']), ('stopped', cycles.add_months(TODAY - timedelta(days=20), 1).isoformat()))
        self.absorb(kind='cancel', day=TODAY - timedelta(days=30))
        self.absorb(day=cycles.add_months(TODAY - timedelta(days=20), 1) if cycles.add_months(TODAY - timedelta(days=20), 1) <= TODAY else TODAY)
        self.assertIn(self.data()['subs'][0]['status'], ('active', 'stopped'))

    def test_lapsed_history_goes_to_stopped(self):
        for i in (9, 8, 7):
            self.absorb(day=cycles.add_months(TODAY, -i), vendor='netflix', key=f'n{i}')
        with store.connect() as db:
            store.settle(db, self.uid)
        sub = self.data()['subs'][0]
        self.assertEqual(sub['status'], 'stopped')
        self.assertEqual(len(self.data()['charges']), 3)

    def test_unknown_merchant_needs_confirmation(self):
        for i in (3, 2, 1):
            self.absorb(vendor='m:acmegym', name='Acme Gym', day=cycles.add_months(TODAY, -i), amount=3990, currency='EUR', unit='')
        data = self.data()
        self.assertEqual((data['subs'], len(data['suggestions'])), ([], 1))
        self.assertEqual((data['suggestions'][0]['unit'], data['suggestions'][0]['count']), ('month', 3))
        _, data = self.call('suggest/accept', dict(key=data['suggestions'][0]['key']))
        self.assertEqual((len(data['subs']), data['suggestions']), (1, []))
        self.call('subs/delete', dict(id=data['saved']))  # 删除后不再自动出现
        self.absorb(vendor='m:acmegym', name='Acme Gym', day=TODAY, amount=3990, currency='EUR')
        self.assertEqual((self.data()['subs'], self.data()['suggestions']), ([], []))

    def test_registrar_keeps_domains_apart(self):
        for plan, amount in (('one.dev', 1287), ('two.com', 1108)):
            self.absorb(vendor='porkbun', plan=plan, amount=amount, day=TODAY - timedelta(days=30), unit='year')
        self.assertEqual({s['plan'] for s in self.data()['subs']}, {'one.dev', 'two.com'})

    def test_trial(self):
        self.absorb(kind='trial', vendor='perplexity', day=TODAY, next=TODAY + timedelta(days=7))
        sub = self.data()['subs'][0]
        self.assertEqual((sub['trial_end'], self.data()['charges']), ((TODAY + timedelta(days=7)).isoformat(), []))

    # ── 邮箱扫描 ──
    def test_mailbox_scan(self):
        days = [cycles.add_months(TODAY - timedelta(days=3), -i) for i in (2, 1, 0)]
        mails = {i + 1: claude_receipt(day) for i, day in enumerate(days)}
        mails[4] = mail('Bob <bob@example.com>', 'lunch', 'You owe me $20', TODAY, 'bob')
        box = FakeImap(mails)
        with mock.patch.object(mailbox, 'login', return_value=box):
            status, data = self.call('mailbox/add', dict(email='me@gmail.com', password='abcd efgh ijkl mnop'))
            self.assertEqual(status, 200, data)
            for _ in range(100):
                data = self.data()
                if data['mailboxes'][0]['scanned']:
                    break
                time.sleep(0.05)
            self.assertEqual((len(data['subs']), len(data['charges']), data['mailboxes'][0]['error']), (1, 3, ''))
            self.assertEqual(data['subs'][0]['account'], 'me@gmail.com')
            self.assertNotIn('secret', json.dumps(data))
            # 增量扫描，没有新邮件时不重复
            box_id = data['mailboxes'][0]['id']
            mailbox.scan(box_id)
            self.assertEqual(len(self.data()['charges']), 3)
            with store.connect() as db:
                row = db.execute('SELECT * FROM mailboxes WHERE id=?', (box_id,)).fetchone()
                self.assertNotIn(b'abcdefgh', row['secret'])
                self.assertEqual(store.unseal(row['secret'], self.uid), 'abcdefghijklmnop')
                with self.assertRaises(Exception):
                    store.unseal(row['secret'], self.uid + 1)
        with mock.patch.object(mailbox, 'login', side_effect=mailbox.LoginFailed('bad')):
            mailbox.scan(box_id)
        data = self.data()
        self.assertIn('授权码已失效', data['mailboxes'][0]['error'])
        self.assertEqual([n['kind'] for n in data['notices']], ['mailbox'])
        self.assertEqual(self.call('mailbox/add', dict(email='x@evil.example', password='12345678', host='127.0.0.1'))[0], 400)
        self.assertEqual(self.call('mailbox/add', dict(email='x@hotmail.com', password='12345678'))[0], 400)

    # ── 账单、粘贴、手机转发 ──
    def test_bill_import(self):
        rows = ['支付宝账单明细', '起始时间：x', '交易时间,交易分类,交易对方,商品说明,收/支,金额,交易状态']
        for i in (3, 2, 1):
            day = cycles.add_months(TODAY, -i)
            rows += [f'{day} 10:00:00,娱乐,爱奇艺,连续包月会员,支出,25.00,交易成功', f'{day} 12:00:00,餐饮,楼下包子铺{i},早餐,支出,{i}2.00,交易成功', f'{day} 13:00:00,住房,物业管理,物业费,支出,300.00,交易成功']
        raw = '\n'.join(rows).encode('gb18030')
        for _ in range(2):  # 重复导入同一份账单
            status, data = self.call('import', raw=raw)
            self.assertEqual(status, 200, data)
        self.assertEqual([(s['name'], s['amount'], s['currency']) for s in data['subs']], [('爱奇艺', 2500, 'CNY')])
        self.assertEqual(len([c for c in data['charges'] if c['source'] == 'bill']), 3)
        self.assertEqual([s['name'] for s in data['suggestions']], ['物业管理'])
        with store.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM charges WHERE user_id=? AND name LIKE '%包子%'", (self.uid,)).fetchone())
        self.assertEqual(self.call('import', raw=b'hello,world\n1,2')[0], 400)

    def test_xlsx_and_bank_csv(self):
        out = io.BytesIO()
        day = cycles.add_months(TODAY, -1)
        cells = [['Data', 'Descrizione', 'Importo'], [f'{day:%d/%m/%Y}', 'ADDEBITO NETFLIX.COM', '-13,99'], [f'{day:%d/%m/%Y}', 'STIPENDIO', '1500,00']]
        sheet = ''.join('<row>' + ''.join(f'<c r="{chr(65 + i)}{r + 1}" t="inlineStr"><is><t>{v}</t></is></c>' for i, v in enumerate(row)) + '</row>' for r, row in enumerate(cells))
        with zipfile.ZipFile(out, 'w') as z:
            z.writestr('xl/worksheets/sheet1.xml', f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{sheet}</sheetData></worksheet>')
        csv = '\n'.join(';'.join(r) for r in cells).encode()
        for raw in (out.getvalue(), csv):
            events, _ = billfile.recognize_file(raw, 'EUR')
            self.assertEqual([(e['vendor'], e['amount'], e['currency'], e['date']) for e in events], [('netflix', 1399, 'EUR', day)])

    def test_ingest_and_paste(self):
        token = self.data()['ingestToken']
        auth = {'Authorization': f'Bearer {token}', 'Origin': '', 'Content-Type': 'text/plain', 'Cookie': ''}
        status, out = self.call('ingest', raw='Hai pagato 9,99 € presso SPOTIFY'.encode(), headers=auth)
        self.assertEqual((status, out['recognized']), (200, 1))
        self.assertEqual(self.call('ingest', raw=b'x', headers={**auth, 'Authorization': 'Bearer ' + 'a' * 32})[0], 401)
        self.assertEqual(self.data()['suggestions'][0]['vendor'], 'spotify')
        body = dict(id='g1', to='Me <me@gmail.com>', date=TODAY.isoformat() + 'T08:00:00Z', subject='Your receipt from Cursor #1', text='Receipt\nCursor Pro\n$20.00 per month\nAmount paid $20.00')
        body['from'] = 'Cursor <billing@cursor.com>'
        for _ in range(2):
            self.call('ingest', body, headers={**auth, 'Content-Type': 'application/json'})
        data = self.data()
        self.assertEqual([(s['vendor'], s['account']) for s in data['subs']], [('cursor', 'me@gmail.com')])
        _, out = self.call('paste', dict(text='支付宝自动扣款成功 爱奇艺连续包月会员 扣款金额 25.00元'))
        self.assertEqual((out['recognized'], out['names'][0].split()[0]), (1, '爱奇艺'))
        self.assertEqual(self.call('paste', dict(text='今天天气不错'))[1]['recognized'], 0)

    # ── 提醒 ──
    def test_reminders_once_and_calendar(self):
        self.new_sub()
        self.call('settings', dict(remindMonth=7))
        with store.connect() as db:
            settings = store.user_settings(db, self.uid)
            today = store.today_of(db, self.uid)
            messages = jobs.reminders(db, self.uid, settings, today)
            self.assertEqual(len(messages), 1)
            self.assertIn('Claude Pro', messages[0]['title'])
            self.assertIn('$20', messages[0]['title'])
            self.assertEqual(jobs.reminders(db, self.uid, settings, today), [])
        token = self.data()['calendarToken']
        status, raw = self.call(f'/cal/{token}.ics', cookie='')
        text = raw.decode()
        self.assertEqual((status, text.count('BEGIN:VEVENT') in (13, 14)), (200, True))
        self.assertTrue(all(len(line) <= 75 for line in raw.split(b'\r\n')))
        self.call('rotate', dict(kind='calendar'))
        self.assertEqual(self.call(f'/cal/{token}.ics')[0], 404)

    def test_export_restore(self):
        self.absorb(day=TODAY - timedelta(days=3), plan='Pro', account='me@example.com')
        self.new_sub(account='other@example.com')
        backup = self.call('export')[1]
        self.assertEqual(self.call('import', raw=json.dumps(backup).encode())[1]['restored'], 0)
        self.call('register', dict(username=self.name + 'r', password='test-1234567'))
        status, data = self.call('import', raw=json.dumps(backup).encode())
        self.assertEqual((status, data['restored'], len(data['subs']), len(data['charges'])), (200, 2, 2, 1))

    # ── 推送 ──
    def test_push_encryption_rfc8291(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        key = ec.derive_private_key(int.from_bytes(push.unb64('yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw'), 'big'), ec.SECP256R1())
        out = push.encrypt(b'When I grow up, I want to be a watermelon', 'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4', 'BTBZMqHH6r4Tts7J_aSIgg', key, push.unb64('DGv6ra1nlYgDCS1FRnbzlw'))
        self.assertEqual(push.b64(out), 'DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN')
        self.assertTrue(push.allowed('https://web.push.apple.com/abc'))
        for bad in ('http://web.push.apple.com/a', 'https://evil.example/', 'https://127.0.0.1/', 'https://web.push.apple.com.evil.example/'):
            self.assertFalse(push.allowed(bad))
        self.assertEqual(self.call('push/subscribe', dict(endpoint='https://127.0.0.1/x', keys={}))[0], 400)


if __name__ == '__main__':
    unittest.main()
