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
        # 一屏录入：点图标 → 金额 → 添加
        p.locator('.starters button').first.click()
        expect(p.locator('#ed-name')).to_have_value('Claude')
        p.fill('.show [name=amount]', '109,8')
        shot(p, '03-editor')
        p.locator('.show button[type=submit]').click()
        expect(p.locator('#view-home .item-title').first).to_have_text('Claude')
        # 必填项、自定义周期、按月付却填到半年后的提醒
        p.click('.fab')
        shot(p, '04-blank')
        p.locator('.show button[type=submit]').click()
        expect(p.locator('.toast')).to_have_text('先填名称')
        p.fill('.show #ed-name', '滴答')
        expect(p.locator('.show .picks button')).to_have_count(1)
        p.fill('.show #ed-name', 'Neat Reader 阅读器高级会员')
        p.fill('.show [name=amount]', 'abc')
        p.locator('.show button[type=submit]').click()
        expect(p.locator('.toast')).to_contain_text('请填写金额')
        p.fill('.show [name=amount]', '78')
        p.fill('.show [name=shown]', (TODAY + timedelta(days=216)).isoformat())
        expect(p.locator('.show .hint-warn')).to_be_visible()
        shot(p, '05-hint')
        p.locator('.show .hint-warn button').click()
        expect(p.locator('.show #ed-hint')).to_contain_text('每年')
        p.locator('.show #cycle [data-v=custom]').click()
        p.fill('.show [name=every]', '2')
        shot(p, '06-custom')
        p.locator('.show button[type=submit]').click()
        p.click('[data-act=tab][data-v=subs]')
        p.locator('#view-subs .item', has_text='Neat Reader').click()
        expect(p.locator('#detail')).to_contain_text('每 2 年')
        act(p, 'edit')
        expect(p.locator('#editor .picks')).to_have_count(0)
        p.fill('#editor [name=plan]', '高级会员')
        p.locator('.show button[type=submit]').click()
        expect(p.locator('#editor.show')).to_have_count(0)
        expect(p.locator('#detail')).to_contain_text('高级会员')
        act(p, 'stop')
        shot(p, '07-stop')
        p.go_back()
        act(p, 'delete')
        act(p, 'delete-go')
        expect(p.locator('#view-subs .item')).to_have_count(1)
        # 设置和批量录入
        p.click('[data-act=tab][data-v=settings]')
        shot(p, '08-settings')
        act(p, 'bulk', '#view-settings')
        shot(p, '09-bulk')
        act(p, 'paste')
        p.fill('#paste-text', '支付宝自动扣款成功 爱奇艺连续包月会员 扣款金额 25.00元')
        act(p, 'paste-go')
        expect(p.locator('.toast', has_text='爱奇艺')).to_be_visible()
        p.click('[data-act=tab][data-v=settings]')
        for name in ('ics', 'password'):
            act(p, name, '#view-settings')
            shot(p, f'09-{name}')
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
            q = page(width=360, dark=dark)
            sign(q, 'login', 'rich')
            tag = '-dark' if dark else ''
            shot(q, f'10-home{tag}')
            q.locator('.arrow').last.click()
            shot(q, f'11-next{tag}')
            q.locator('.day.has').last.click()
            shot(q, f'12-day{tag}')
            q.click('[data-act=tab][data-v=subs]')
            shot(q, f'13-subs{tag}')
            q.locator('#view-subs .item').first.click()
            shot(q, f'14-detail{tag}')
            q.go_back()
            q.click('[data-act=tab][data-v=stats]')
            shot(q, f'15-stats{tag}')
        # 用户手机的有效宽度约 300px：名称一个字都不能被截断
        for width in (300, 280):
            q = page(width=width)
            sign(q, 'login', 'rich')
            for tab in ('home', 'subs', 'stats', 'settings'):
                q.click(f'[data-act=tab][data-v={tab}]')
                shot(q, f'20-w{width}-{tab}')
                cut = q.evaluate("[...document.querySelectorAll('.view.active .item-title, .view.active .item-sub, .view.active .item-amount, .view.active .set-name')].filter(e => e.scrollWidth > e.clientWidth + 1 || getComputedStyle(e).textOverflow === 'ellipsis').map(e => e.textContent)")
                assert not cut, f'{width}px 文字被截断：{cut}'
                spill = q.evaluate("[...document.querySelectorAll('.view.active .notice, .view.active .item')].filter(e => [...e.querySelectorAll('span,strong')].some(x => x.getBoundingClientRect().bottom > e.getBoundingClientRect().bottom + 1)).map(e => e.textContent)")
                assert not spill, f'{width}px 文字超出边框：{spill}'
            q.click('.fab')
            shot(q, f'21-w{width}-editor')
            q.go_back()
        q.click('[data-act=tab][data-v=home]')
        q.locator('[data-act=sort]').click()
        q.locator('[data-act=accept]').click()
        expect(q.locator('.suggest')).to_have_count(0)
        q.locator('[data-act=dismiss]').last.click()
        # 长名称、两年一付、免费试用等不规则数据
        q = page(width=300)
        sign(q, 'register', 'manual')
        far = lambda n: (TODAY + timedelta(days=n)).isoformat()
        for name, plan, amount, cur, unit, every, day, trial in (
                ('Claude', 'Max 5x', 10980, 'EUR', 'month', 1, far(6), None), ('ChatGPT / Codex', 'Plus', 2300, 'EUR', 'month', 1, far(12), None), ('滴答清单', '', 13900, 'CNY', 'year', 1, far(272), None),
                ('Neat Reader 阅读器高级会员', '', 7800, 'CNY', 'year', 1, far(247), None), ('GitHub Copilot', '', 0, 'USD', 'year', 2, far(728), far(728)), ('OVHcloud', '', 548, 'EUR', 'month', 1, far(9), None)):
            ok = q.evaluate("b => fetch('/api/subs/save', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Sub-Request': '1'}, body: JSON.stringify(b)}).then(r => r.status)",
                            dict(name=name, plan=plan, amount=amount, currency=cur, unit=unit, every=every, anchor=day, trial_end=trial, category='other'))
            assert ok == 200, name
        q.reload()
        q.wait_for_selector('#app:not([hidden])')
        shot(q, '30-manual-home')
        q.click('[data-act=tab][data-v=subs]')
        shot(q, '31-manual-subs')
        assert q.locator('#view-subs img.logo').count() == 5, '手动填的名称应当能对上图标'
        # 翻页动画结束后不留残页
        q = browser.new_context(viewport=dict(width=360, height=800), service_workers='block').new_page()
        q.goto(App.origin)
        sign(q, 'login', 'rich')
        head = q.inner_text('.cal-head h2')
        q.locator('.arrow').last.click()
        q.locator('.arrow').first.click()
        q.wait_for_timeout(700)
        assert q.locator('.cal-page').count() == 1 and q.inner_text('.cal-head h2') == head
        browser.close()
        assert not errors, errors
        print('UI OK')
    App.tearDownClass()


if __name__ == '__main__':
    main()
