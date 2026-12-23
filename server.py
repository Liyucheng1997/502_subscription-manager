"""订阅管家：HTTP 接口与账号。"""
import base64
import hashlib
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import billfile
import jobs
import push
import store
from recognize import CATALOG, recognize_note, recognize_paste

ROOT = Path(__file__).resolve().parent
ORIGIN = os.environ.get('SUB_ORIGIN', 'http://127.0.0.1:4982')
SECURE = ORIGIN.startswith('https://')
COOKIE = '__Host-sub_session' if SECURE else 'sub_session'
SESSION_SECONDS = 90 * 86400
AUTH_SLOTS = threading.BoundedSemaphore(4)
STATIC = re.compile(r'index\.html|sw\.js|manifest\.webmanifest|catalog\.json|js/[\w-]+\.js|css/[\w-]+\.css|icons/[\w-]+\.png|icons/brands/[\w-]+\.svg')
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.svg': 'image/svg+xml',
        '.json': 'application/json; charset=utf-8', '.webmanifest': 'application/manifest+json'}
INLINE = re.search(r'<script>(.*?)</script>', (ROOT / 'index.html').read_text(encoding='utf-8'), re.S)[1]
CSP = f"default-src 'self'; script-src 'self' 'sha256-{base64.b64encode(hashlib.sha256(INLINE.encode()).digest()).decode()}'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Handler(BaseHTTPRequestHandler):
    server_version = 'Subscription'
    timeout = 60

    def log_message(self, fmt, *args):  # 日历订阅地址里带有私密 token，不写进日志
        pass

    def send(self, status, raw, mime, headers=()):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(raw)

    def reply(self, status, body, cookie=None):
        headers = [('Cache-Control', 'no-store')]
        if cookie is not None:
            headers.append(('Set-Cookie', f'{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_SECONDS if cookie else 0}' + ('; Secure' if SECURE else '')))
        self.send(status, json.dumps(body, ensure_ascii=False).encode(), 'application/json; charset=utf-8', headers)

    def session(self):
        try:
            jar = SimpleCookie(self.headers.get('Cookie', ''))
            return digest(jar[COOKIE].value) if COOKIE in jar else ''
        except Exception:
            return ''

    def user(self, db):
        row = db.execute('SELECT users.* FROM sessions JOIN users ON users.id=sessions.user_id WHERE token=? AND expires>?', (self.session(), int(time.time()))).fetchone()
        if not row:
            raise Problem(401, '登录已过期，请重新登录')
        return row

    def ip(self):
        local = self.client_address[0] == '127.0.0.1'
        return self.headers.get('X-Real-IP', '127.0.0.1') if local else self.client_address[0]

    def limit(self, db, bucket, count, window, message='操作太频繁，请稍后再试'):
        now = int(time.time())
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM attempts WHERE stamp<?', (now - 3600,))
        used = db.execute('SELECT count(*) FROM attempts WHERE bucket=? AND stamp>?', (bucket, now - window)).fetchone()[0]
        if used < count:
            db.execute('INSERT INTO attempts VALUES (?,?)', (bucket, now))
        db.commit()
        if used >= count:
            raise Problem(429, message)

    def state(self, db, uid, **extra):
        body = store.snapshot(db, uid)
        db.commit()
        self.reply(200, {**body, **extra})

    # ── 分发 ──
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urlsplit(self.path).path
        try:
            if path == '/api/health':
                with store.connect() as db:
                    db.execute('SELECT 1').fetchone()
                return self.reply(200, {'ok': True})
            if path == '/api/data':
                with store.connect() as db:
                    return self.state(db, self.user(db)['id'])
            if path == '/api/export':
                return self.export()
            feed = re.fullmatch(r'/cal/([A-Za-z0-9_-]{32})\.ics', path)
            if feed:
                return self.calendar(feed[1])
            self.static('index.html' if path == '/' else path.lstrip('/'))
        except Problem as exc:
            self.reply(exc.status, {'error': str(exc)})

    def static(self, relative):
        file = (ROOT / relative).resolve()
        if not STATIC.fullmatch(relative) or not file.is_relative_to(ROOT) or not file.is_file():
            return self.reply(404, {'error': '页面不存在'})
        raw = file.read_bytes().replace(b'\r\n', b'\n') if file.suffix == '.html' else file.read_bytes()
        tag = '"' + hashlib.sha256(raw).hexdigest()[:20] + '"'
        headers = [('Cache-Control', 'public, max-age=2592000' if file.suffix == '.svg' else 'no-cache'), ('ETag', tag), ('Referrer-Policy', 'same-origin'), ('Content-Security-Policy', CSP)]
        if tag in self.headers.get('If-None-Match', ''):
            return self.send(304, b'', MIME[file.suffix], headers)
        self.send(200, raw, MIME[file.suffix], headers)

    def calendar(self, token):
        with store.connect() as db:
            user = db.execute('SELECT * FROM users WHERE calendar_token=?', (token,)).fetchone()
            if not user:
                raise Problem(404, '日历地址已失效')
            store.roll(db, user['id'])
            self.send(200, jobs.calendar(db, user), 'text/calendar; charset=utf-8', [('Cache-Control', 'no-store')])

    def export(self):
        with store.connect() as db:
            uid = self.user(db)['id']
            data = store.snapshot(db, uid)
            subs = [{k: v for k, v in s.items() if k not in ('fresh', 'rolled')} for s in data['subs']]
            charges = [dict(r) for r in db.execute('SELECT sub_id,amount,currency,date,plan,source FROM charges WHERE user_id=? AND sub_id IS NOT NULL ORDER BY date', (uid,))]
        self.reply(200, {'app': 'subscription', 'version': 1, 'exported': data['today'], 'subs': subs, 'charges': charges})

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            if path == '/api/ingest':
                return self.ingest()
            if self.headers.get('Origin') != ORIGIN or self.headers.get('X-Sub-Request') != '1':
                raise Problem(403, '请求来源无效，请刷新页面')
            if path == '/api/import':
                return self.import_file()
            body = self.json_body()
            if path in ('/api/register', '/api/login'):
                return self.sign_in(path == '/api/register', body)
            action = self.ROUTES.get(path)
            if not action:
                raise Problem(404, '接口不存在')
            with store.connect() as db:
                action(self, db, self.user(db), body)
        except Problem as exc:
            self.reply(exc.status, {'error': str(exc)})
        except ValueError as exc:
            self.reply(400, {'error': str(exc) or '请求格式错误'})
        except sqlite3.OperationalError as exc:
            print('database error:', exc, flush=True)
            self.reply(503, {'error': '服务器正忙，请稍后再试'})

    def raw_body(self, limit):
        try:
            size = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            size = 0
        if not 0 < size <= limit:
            raise Problem(413, '内容为空或过大')
        raw = self.rfile.read(size)
        if len(raw) != size:
            raise Problem(400, '上传中断，请重试')
        return raw

    def json_body(self):
        if self.headers.get_content_type() != 'application/json':
            raise Problem(415, '需要 JSON 数据')
        try:
            body = json.loads(self.raw_body(512 * 1024))
        except (ValueError, UnicodeError):
            raise Problem(400, '请求格式错误') from None
        if not isinstance(body, dict):
            raise Problem(400, '请求格式错误')
        return body

    # ── 账号 ──
    def sign_in(self, register, body):
        username, password = body.get('username'), body.get('password')
        if not isinstance(username, str) or not isinstance(password, str):
            raise Problem(400, '请输入账号和密码')
        username = username.strip().lower()
        if not re.fullmatch(r'[\w.-]{3,32}', username) or not 8 <= len(password) <= 128:
            raise Problem(400, '账号需 3–32 位字母、数字、中文、下划线或点；密码需 8–128 位')
        busy = '尝试次数过多，请稍后再试'
        with store.connect() as db:
            self.limit(db, f'auth:{self.ip()}:{username}', 20, 900, busy)
            self.limit(db, f'auth:{username}', 60, 900, busy)
            if register:
                self.limit(db, f'reg:{self.ip()}', 20, 3600, busy)
            if not AUTH_SLOTS.acquire(blocking=False):
                raise Problem(429, '登录繁忙，请稍后再试')
            try:
                user = db.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
                if register:
                    if user:
                        raise Problem(409, '这个账号已被注册')
                    salt = secrets.token_hex(16)
                    hashed = password_hash(password, salt)
                    db.execute('BEGIN IMMEDIATE')
                    try:
                        user_id = db.execute('INSERT INTO users(username,salt,password_hash,ingest_token,calendar_token) VALUES (?,?,?,?,?)', (
                            username, salt, hashed, secrets.token_urlsafe(24), secrets.token_urlsafe(24))).lastrowid
                    except sqlite3.IntegrityError:
                        raise Problem(409, '这个账号已被注册') from None
                else:
                    hashed = password_hash(password, user['salt'] if user else '00' * 16)
                    if not user or not hmac.compare_digest(hashed, user['password_hash']):
                        raise Problem(401, '账号或密码不正确')
                    user_id = user['id']
                    db.execute('BEGIN IMMEDIATE')
                    if db.execute('SELECT password_hash FROM users WHERE id=?', (user_id,)).fetchone()[0] != user['password_hash']:
                        raise Problem(401, '密码已更新，请使用新密码登录')
                db.execute('DELETE FROM sessions WHERE expires<? OR token=?', (int(time.time()), self.session()))
                token = self.new_session(db, user_id)
                db.commit()
            finally:
                AUTH_SLOTS.release()
        self.reply(200, {'username': username}, token)

    def new_session(self, db, user_id):
        token = secrets.token_urlsafe(32)
        db.execute('INSERT INTO sessions VALUES (?,?,?)', (digest(token), user_id, int(time.time()) + SESSION_SECONDS))
        return token

    def logout(self, db, user, body):
        db.execute('DELETE FROM push WHERE session=?', (self.session(),))
        db.execute('DELETE FROM sessions WHERE token=?', (self.session(),))
        db.commit()
        self.reply(200, {'ok': True}, '')

    def change_password(self, db, user, body):
        old, new = body.get('oldPassword'), body.get('newPassword')
        if not all(isinstance(p, str) and 8 <= len(p) <= 128 for p in (old, new)):
            raise Problem(400, '旧密码和新密码均需 8–128 位')
        if old == new:
            raise Problem(400, '新密码不能与旧密码相同')
        self.limit(db, f"password:{user['id']}", 20, 900)
        if not AUTH_SLOTS.acquire(blocking=False):
            raise Problem(429, '修改繁忙，请稍后再试')
        try:
            if not hmac.compare_digest(password_hash(old, user['salt']), user['password_hash']):
                raise Problem(400, '旧密码不正确')
            salt = secrets.token_hex(16)
            hashed = password_hash(new, salt)
        finally:
            AUTH_SLOTS.release()
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('UPDATE users SET salt=?, password_hash=? WHERE id=? AND password_hash=?', (salt, hashed, user['id'], user['password_hash'])).rowcount:
            raise Problem(409, '密码已更新，请重新登录后再试')
        db.execute('DELETE FROM sessions WHERE user_id=?', (user['id'],))
        token = self.new_session(db, user['id'])
        db.execute('DELETE FROM push WHERE user_id=? AND session<>?', (user['id'], self.session()))
        db.execute('UPDATE push SET session=? WHERE user_id=?', (digest(token), user['id']))
        db.commit()
        self.reply(200, {'ok': True}, token)

    def save_settings(self, db, user, body):
        settings = store.settings_of(user)
        checks = {
            'theme': lambda v: v in ('auto', 'light', 'dark'), 'currency': lambda v: v in store.CURRENCIES,
            'remindMonth': lambda v: v in (-1, 0, 1, 2, 3, 7), 'remindYear': lambda v: v in (-1, 1, 3, 7, 14, 30),
            'remindHour': lambda v: type(v) is int and 0 <= v <= 23, 'tz': valid_zone}
        for key, value in body.items():
            if key not in checks or not checks[key](value):
                raise Problem(400, '设置无效')
            settings[key] = value
        db.execute('UPDATE users SET settings=? WHERE id=?', (json.dumps(settings), user['id']))
        self.state(db, user['id'])

    def rotate(self, db, user, body):
        column = {'ingest': 'ingest_token', 'calendar': 'calendar_token'}.get(body.get('kind'))
        if not column:
            raise Problem(400, '请求无效')
        db.execute(f'UPDATE users SET {column}=? WHERE id=?', (secrets.token_urlsafe(24), user['id']))
        self.state(db, user['id'])

    # ── 订阅 ──
    def own_sub(self, db, user, body):
        row = db.execute('SELECT * FROM subs WHERE id=? AND user_id=?', (str(body.get('id')), user['id'])).fetchone()
        if not row:
            raise Problem(404, '这个订阅已被删除')
        return row

    def save_sub(self, db, user, body):
        db.execute('BEGIN IMMEDIATE')
        sub_id = store.save_sub(db, user['id'], body, CATALOG['categories'])
        self.state(db, user['id'], saved=sub_id)

    def stop_sub(self, db, user, body):
        db.execute('BEGIN IMMEDIATE')
        sub = self.own_sub(db, user, body)
        ends = store.clean_day(body.get('ends'))
        store.update_sub(db, sub['id'], status='stopped', ends=ends.isoformat(), fresh=0)
        db.execute("DELETE FROM charges WHERE sub_id=? AND source='estimate' AND date>=?", (sub['id'], ends.isoformat()))
        db.execute('DELETE FROM notices WHERE sub_id=?', (sub['id'],))
        self.state(db, user['id'])

    def resume_sub(self, db, user, body):
        db.execute('BEGIN IMMEDIATE')
        sub = self.own_sub(db, user, body)
        today = store.today_of(db, user['id'])
        fields = {'status': 'active', 'ends': None}
        if sub['ends'] and store.d(sub['ends']) < today:  # 停了一阵再恢复，中间没有扣费
            fields['rolled'] = today.isoformat()
        store.update_sub(db, sub['id'], **fields)
        self.state(db, user['id'])

    def delete_sub(self, db, user, body):
        db.execute('BEGIN IMMEDIATE')
        sub = self.own_sub(db, user, body)
        db.execute('DELETE FROM subs WHERE id=?', (sub['id'],))
        if sub['source'] != 'manual':
            db.execute('INSERT OR IGNORE INTO ignored VALUES (?,?)', (user['id'], store.bucket(sub) if store.SERVICES.get(sub['vendor'], {}).get('multi') else store.ignore_key(sub['vendor'], sub['account'])))
        self.state(db, user['id'])

    def delete_charge(self, db, user, body):
        db.execute('DELETE FROM charges WHERE id=? AND user_id=?', (body.get('id') if type(body.get('id')) is int else 0, user['id']))
        self.state(db, user['id'])

    def seen(self, db, user, body):
        db.execute('UPDATE subs SET fresh=0 WHERE user_id=?', (user['id'],))
        self.state(db, user['id'])

    def accept(self, db, user, body):
        db.execute('BEGIN IMMEDIATE')
        rows = store.groups(db, user['id']).get(body.get('key'))
        if not rows:
            raise Problem(404, '这条建议已处理')
        cycle, verdict = store.analyse(rows)
        sub_id = store.adopt(db, user['id'], rows, cycle or ('month', 1), rows[-1]['source'], fresh=0)
        self.state(db, user['id'], saved=sub_id)

    def ignore(self, db, user, body):
        key = body.get('key')
        rows = store.groups(db, user['id']).get(key) if isinstance(key, str) else None
        if rows:
            db.execute('INSERT OR IGNORE INTO ignored VALUES (?,?)', (user['id'], key))
            db.executemany('DELETE FROM charges WHERE id=?', [(r['id'],) for r in rows])
        self.state(db, user['id'])

    def dismiss(self, db, user, body):
        db.execute('DELETE FROM notices WHERE id=? AND user_id=?', (body.get('id') if type(body.get('id')) is int else 0, user['id']))
        self.state(db, user['id'])

    # ── 自动识别 ──
    def digest_events(self, db, uid, events, source, key=''):
        """入库并汇总给前端看的结果。"""
        db.execute('BEGIN IMMEDIATE')
        hit = []
        for n, ev in enumerate(events):
            sub_id = store.absorb(db, uid, ev, source, key and f'{key}:{n}')
            hit.append(sub_id)
        store.settle(db, uid)
        names = []
        for sub_id in dict.fromkeys(h for h in hit if h):
            row = db.execute('SELECT name, plan FROM subs WHERE id=?', (sub_id,)).fetchone()
            if row:
                names.append(store.label(row))
        return names

    def paste(self, db, user, body):
        text = body.get('text')
        if not isinstance(text, str) or not text.strip() or len(text) > 200000:
            raise Problem(400, '请粘贴收据、扣费短信或通知的文字')
        events = recognize_paste(text, store.today_of(db, user['id']))
        names = self.digest_events(db, user['id'], events, 'note') if events else []
        self.state(db, user['id'], recognized=len(events), names=names)

    def import_file(self):
        with store.connect() as db:
            user = self.user(db)
            raw = self.raw_body(12 * 1024 * 1024)
            self.limit(db, f"import:{user['id']}", 30, 3600)
            if raw.lstrip()[:1] == b'{':
                return self.restore(db, user, raw)
            events, total = billfile.recognize_file(raw, store.settings_of(user)['currency'])
            # 重复导入同一份账单不会重复记账
            names = []
            for ev in events:
                key = 'bill:' + digest(f"{ev['vendor']}|{ev['date']}|{ev['amount']}|{ev['currency']}")[:24]
                names += self.digest_events(db, user['id'], [ev], 'bill', key)
                db.commit()
            self.state(db, user['id'], recognized=len(events), total=total, names=list(dict.fromkeys(names)))

    def restore(self, db, user, raw):
        try:
            data = json.loads(raw)
            assert data['app'] == 'subscription' and isinstance(data['subs'], list) and len(data['subs']) <= 500
            charges = [c for c in data.get('charges', [])[:20000] if isinstance(c, dict)]
        except (ValueError, KeyError, TypeError, AssertionError):
            raise Problem(400, '这不是订阅管家的备份文件') from None
        db.execute('BEGIN IMMEDIATE')
        added = 0
        for item in data['subs']:
            if not isinstance(item, dict):
                raise Problem(400, '备份文件已损坏')
            same = db.execute('SELECT 1 FROM subs WHERE user_id=? AND name=? AND plan=? AND account=? AND unit=? AND every=?', (
                user['id'], item.get('name'), item.get('plan'), item.get('account'), item.get('unit'), item.get('every'))).fetchone()
            if same:
                continue
            sub_id = store.save_sub(db, user['id'], {**item, 'id': None}, CATALOG['categories'])
            db.execute("DELETE FROM charges WHERE sub_id=?", (sub_id,))
            rolled = store.today_of(db, user['id'])
            fields = {'started': store.clean_day(item.get('started')).isoformat(), 'rolled': rolled.isoformat()}
            if item.get('status') == 'stopped' and item.get('ends'):
                fields.update(status='stopped', ends=store.clean_day(item['ends']).isoformat())
            store.update_sub(db, sub_id, **fields)
            for c in charges:
                if c.get('sub_id') == item.get('id') and type(c.get('amount')) is int and re.fullmatch('[A-Z]{3}', str(c.get('currency'))):
                    store.add_charge(db, user['id'], sub_id, dict(vendor=item.get('vendor') or '', name=item['name'], plan=str(c.get('plan') or '')[:30], amount=c['amount'], currency=c['currency'],
                                     date=store.clean_day(c.get('date')), unit='', every=1, account='', via='', prorated=0), 'estimate' if c.get('source') == 'estimate' else 'bill')
            added += 1
        self.state(db, user['id'], restored=added)

    def ingest(self):
        """给手机自动化用的写入口：只能写入，读不到任何数据。"""
        token = re.fullmatch(r'Bearer\s+([A-Za-z0-9_-]{32})', self.headers.get('Authorization', ''))
        with store.connect() as db:
            user = token and db.execute('SELECT * FROM users WHERE ingest_token=?', (token[1],)).fetchone()
            if not user:
                raise Problem(401, '密钥无效')
            self.limit(db, f"ingest:{user['id']}", 1200, 3600)
            raw = self.raw_body(64 * 1024).decode('utf-8', 'replace')
            try:
                body = json.loads(raw) if self.headers.get_content_type() == 'application/json' else {'text': raw}
                text, title = str(body.get('text') or ''), str(body.get('title') or '')
            except (ValueError, AttributeError):
                raise Problem(400, '请求格式错误') from None
            today = store.today_of(db, user['id'])
            events = recognize_note(text, today, title)
            names = self.digest_events(db, user['id'], events, 'note', 'note:' + digest(f'{today}{title}{text}')[:24]) if events else []
            db.commit()
        self.reply(200, {'recognized': len(events), 'names': names})

    # ── 推送 ──
    def push_subscribe(self, db, user, body):
        endpoint, keys = body.get('endpoint'), body.get('keys')
        if not isinstance(endpoint, str) or len(endpoint) > 1000 or not push.allowed(endpoint) or not isinstance(keys, dict):
            raise Problem(400, '这个浏览器的推送服务暂不支持')
        try:
            assert len(push.unb64(keys['p256dh'])) == 65 and len(push.unb64(keys['auth'])) == 16
        except Exception:
            raise Problem(400, '推送信息无效') from None
        db.execute('INSERT INTO push VALUES (?,?,?,?,?) ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id, session=excluded.session, p256dh=excluded.p256dh, auth=excluded.auth',
                   (endpoint, user['id'], self.session(), keys['p256dh'], keys['auth']))
        self.state(db, user['id'])

    def push_unsubscribe(self, db, user, body):
        db.execute('DELETE FROM push WHERE endpoint=? AND user_id=?', (str(body.get('endpoint')), user['id']))
        self.state(db, user['id'])

    def push_test(self, db, user, body):
        self.limit(db, f"push:{user['id']}", 10, 600)
        sent = jobs.deliver(db, user['id'], [dict(title='提醒已开启', body='扣费前会像这样通知你', tag='test', url='/')])
        if not sent:
            raise Problem(400, '没有发送成功，请关闭后重新开启提醒')
        self.reply(200, {'sent': sent})

    ROUTES = {
        '/api/logout': logout, '/api/change-password': change_password, '/api/settings': save_settings, '/api/rotate': rotate,
        '/api/subs/save': save_sub, '/api/subs/stop': stop_sub, '/api/subs/resume': resume_sub, '/api/subs/delete': delete_sub, '/api/subs/seen': seen,
        '/api/charges/delete': delete_charge, '/api/suggest/accept': accept, '/api/suggest/ignore': ignore, '/api/notices/dismiss': dismiss,
        '/api/paste': paste,
        '/api/push/subscribe': push_subscribe, '/api/push/unsubscribe': push_unsubscribe, '/api/push/test': push_test,
    }


def valid_zone(value):
    try:
        return isinstance(value, str) and len(value) < 64 and bool(ZoneInfo(value))
    except Exception:
        return False


if __name__ == '__main__':
    store.init_db()
    jobs.run()
    ThreadingHTTPServer(('127.0.0.1', int(os.environ.get('PORT', '4982'))), Handler).serve_forever()
