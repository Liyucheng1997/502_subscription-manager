"""手机端界面走查：python tests/ui_smoke.py（需要 playwright；CHROMIUM 可指定浏览器路径）。"""
from datetime import timedelta
import os
from pathlib import Path
import sys

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import TODAY, AppTest as App, cycles, event, store

OUT = Path(__file__).resolve().parent.parent / 'test-results'
OUT.mkdir(exist_ok=True)
RATES = {'EUR': 1, 'USD': 1.17, 'CNY': 8.2, 'GBP': 0.84, 'HKD': 9.1}


def seed(name):
    with store.connect() as db:
        store.set_meta(db, 'rates', RATES)
        store.set_meta(db, 'rates_date', TODAY.isoformat())
        uid = db.execute('SELECT id FROM users WHERE username=?', (name,)).fetchone()[0]
        plans = [('claude', 'Max 5x', 12200, 'USD', 'month', 6, 25), ('openai', 'Plus', 2300, 'EUR', 'month', 7, 11), ('icloud', '200GB', 299, 'EUR', 'month', 11, 3),
                 ('netflix', 'Standard', 1399, 'EUR', 'month', 11, 28), ('spotify', '', 1199, 'EUR', 'month', 9, 16), ('ovh', 'example.dev', 1440, 'EUR', 'year', 1, 200), ('iqiyi', '', 2500, 'CNY', 'month', 5, 25)]
        for vendor, plan, amount, cur, unit, count, back in plans:
            last = TODAY - timedelta(days=back)
            for i in reversed(range(count)):
                store.absorb(db, uid, event('charge', vendor, '', cycles.add_months(last, -i * (12 if unit == 'year' else 1)), plan=plan, amount=amount if i or vendor != 'netflix' else 1599, currency=cur, unit=unit, account='me@example.com'), 'mail')
        for i in (3, 2, 1):
            store.absorb(db, uid, event('charge', 'm:mcfit', 'McFIT Milano', cycles.add_months(TODAY, -i), amount=2990, currency='EUR'), 'bill')


def main():
    App.setUpClass()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM') or None)
        errors = []

        def page(width=390, dark=False):
            p = browser.new_context(viewport=dict(width=width, height=844), device_scale_factor=2, color_scheme='dark' if dark else 'light', reduced_motion='reduce', locale='zh-CN', service_workers='block').new_page()
            p.on('pageerror', lambda e: errors.append(str(e)))
            p.on('console', lambda m: errors.append(m.text) if m.type == 'error' and '401' not in m.text else None)
            p.set_default_timeout(5000)
            p.goto(App.origin)
            return p

        def sign(p, mode, name):
            p.wait_for_selector('#auth-form')
            if mode == 'register':
                p.click('#auth-switch')
                p.fill('#auth-confirm', 'test-1234567')
            p.fill('#auth-username', name)
            p.fill('#auth-password', 'test-1234567')
            p.click('#auth-submit')
            try:
                p.wait_for_selector('#app:not([hidden])')
            except Exception:
                print('sign failed:', p.inner_text('#auth-error'), errors)
                raise

        def shot(p, name):
            p.wait_for_timeout(60)
            wide = p.evaluate('document.documentElement.scrollWidth > innerWidth || [...document.querySelectorAll(".view.active, .sheet-wrap.show .sheet-body")].some(e => e.scrollWidth > e.clientWidth + 1)')
            assert not wide, f'{name}: 横向溢出'
            p.screenshot(path=OUT / f'{name}.png')

        act = lambda p, a, scope='.sheet-wrap.show': p.locator(f'{scope} [data-act="{a}"]:visible').last.click()

        p = page()
        shot(p, '01-auth')
        sign(p, 'register', 'ui_test')
        shot(p, '02-empty')
        # 手动添加
        p.click('.fab')
        shot(p, '03-picker')
        p.fill('.sheet-wrap.show #pick-q', 'claude')
        p.locator('.sheet-wrap.show .grid button').first.click()
        p.get_by_role('button', name='Max 5x $100').click()
        shot(p, '04-editor')
        p.locator('.sheet-wrap.show button[type=submit]').click()
        expect(p.locator('#view-home .item-title').first).to_have_text('Claude')
        # 自定义周期、非法金额
        p.click('.fab')
        p.fill('.sheet-wrap.show #pick-q', '保洁阿姨')
        p.locator('.sheet-wrap.show .grid button').last.click()
        p.fill('.sheet-wrap.show [name=amount]', 'abc')
        p.locator('.sheet-wrap.show button[type=submit]').click()
        expect(p.locator('.toast-error')).to_be_visible()
        p.fill('.sheet-wrap.show [name=amount]', '35,5')
        p.locator('#cycle [data-v=custom]').click()
        p.fill('.sheet-wrap.show [name=every]', '10')
        p.select_option('[name=unit]', 'day')
        p.locator('.sheet-wrap.show button[type=submit]').click()
        p.click('[data-act=tab][data-v=subs]')
        p.locator('#view-subs .item', has_text='保洁阿姨').click()
        expect(p.locator('#detail')).to_contain_text('每 10 天')
        act(p, 'edit')
        p.fill('#editor [name=plan]', '两小时')
        p.locator('.sheet-wrap.show button[type=submit]').click()
        expect(p.locator('#editor.show')).to_have_count(0)
        expect(p.locator('#detail')).to_contain_text('两小时')
        act(p, 'delete')
        shot(p, '05-confirm')
        act(p, 'delete-go')
        expect(p.locator('#view-subs .item')).to_have_count(1)
        # 粘贴收据
        p.click('[data-act=tab][data-v=settings]')
        shot(p, '06-settings')
        act(p, 'paste', '#view-settings')
        p.fill('#paste-text', '支付宝自动扣款成功 爱奇艺连续包月会员 扣款金额 25.00元')
        act(p, 'paste-go')
        expect(p.locator('.toast', has_text='爱奇艺')).to_be_visible()
        p.click('[data-act=tab][data-v=settings]')
        for name in ('mail-add', 'phone', 'script', 'ics', 'password'):
            act(p, name, '#view-settings')
            shot(p, f'07-{name}')
            if name == 'mail-add':
                p.get_by_role('button', name='其他').click()
                expect(p.locator('#mail-host select')).to_be_visible()
            p.go_back()
            expect(p.locator('.sheet-wrap.show')).to_have_count(0)
        p.locator('[data-change=currency]').select_option('EUR')
        p.wait_for_timeout(300)
        p.reload()
        p.wait_for_selector('#app:not([hidden])')
        assert p.evaluate("fetch('/api/data').then(r=>r.json()).then(d=>d.settings.currency)") == 'EUR'
        p.click('[data-act=tab][data-v=settings]')
        act(p, 'logout', '#view-settings')
        p.wait_for_selector('#auth-screen:not([hidden])')

        # 有大量数据的账号
        p = page()
        sign(p, 'register', 'rich')
        seed('rich')
        for dark in (False, True):
            q = page(dark=dark)
            sign(q, 'login', 'rich')
            tag = '-dark' if dark else ''
            shot(q, f'10-home{tag}')
            q.locator('#view-home').evaluate('e => e.scrollTo(0, 620)')
            shot(q, f'11-home-more{tag}')
            q.click('[data-act=tab][data-v=calendar]')
            shot(q, f'12-calendar{tag}')
            q.locator('[data-act=month][data-v="1"]').click()
            q.locator('.day:has(.logo)').first.click()
            shot(q, f'13-next-month{tag}')
            q.click('[data-act=tab][data-v=subs]')
            shot(q, f'14-subs{tag}')
            q.locator('[data-act=seg][data-v=stats]').click()
            shot(q, f'15-stats{tag}')
            q.locator('[data-act=seg][data-v=list]').click()
            q.locator('#view-subs .item').first.click()
            shot(q, f'16-detail{tag}')
        q = page(width=320)
        sign(q, 'login', 'rich')
        for tab in ('home', 'calendar', 'subs', 'settings'):
            q.click(f'[data-act=tab][data-v={tab}]')
            shot(q, f'20-narrow-{tab}')
        q.click('[data-act=tab][data-v=home]')
        q.locator('[data-act=accept]').click()
        expect(q.locator('.suggest')).to_have_count(0)
        q.locator('[data-act=dismiss]').first.click()
        q.locator('[data-act=fresh-ok]').click()
        expect(q.locator('.fresh')).to_have_count(0)
        browser.close()
        assert not errors, errors
        print('UI OK')
    App.tearDownClass()


if __name__ == '__main__':
    main()
