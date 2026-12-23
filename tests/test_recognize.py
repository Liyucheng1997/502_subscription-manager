from datetime import date
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cycles
from recognize import html_text, minor, pick_amount, recognize_mail, recognize_note, recognize_paste

DAY = date(2026, 12, 5)
ANTHROPIC = '"Anthropic, PBC" <invoice+statements@mail.anthropic.com>'
STRIPE = '''Receipt from Anthropic, PBC
$24.40
Paid December 5, 2026
Receipt number 2847-1234
Payment method Visa - 4242
Dec 5, 2026 – Jan 5, 2027
Claude Max plan - 5x
Qty 1
$20.00
Total excluding tax $20.00
VAT - Italy (22%) $4.40
Total $24.40
Amount paid $24.40'''


class Recognize(unittest.TestCase):
    def one(self, events, **want):
        self.assertEqual(len(events), 1, events)
        self.assertEqual({k: events[0][k] for k in want}, want)

    def test_cycles(self):
        for case in json.loads((Path(__file__).parent / 'cycles.json').read_text()):
            with self.subTest(case):
                self.assertEqual(cycles.next_on(date.fromisoformat(case['anchor']), case['unit'], case['every'], date.fromisoformat(case['from'])).isoformat(), case['next'])

    def test_amounts(self):
        for text, want in {'1.234,56': 123456, '1,234.56': 123456, '20': 2000, '9.9': 990, '1,299': 129900}.items():
            self.assertEqual(minor(text), want)
        self.assertEqual(pick_amount('Subtotal €10.00\nTotal €12.20'), (1220, 'EUR'))
        self.assertEqual(pick_amount('$200.00 USD'), (20000, 'USD'))
        self.assertEqual(pick_amount('Totale 21,96 €'), (2196, 'EUR'))
        self.assertIsNone(pick_amount('order 12345, no price'))

    def test_claude(self):
        self.one(recognize_mail(ANTHROPIC, 'Your receipt from Anthropic, PBC #2847-1234', STRIPE, DAY, 'me@example.com'),
                 kind='charge', vendor='claude', plan='Max 5x', amount=2440, currency='USD', unit='month', every=1, next=date(2027, 1, 5), account='me@example.com')

    def test_one_off_credits_are_not_subscriptions(self):
        body = 'Receipt from Anthropic\n$10.00\nPaid December 5, 2026\nOne-time credit purchase\nTotal $10.00\nAmount paid $10.00'
        self.assertEqual(recognize_mail(ANTHROPIC, 'Your receipt from Anthropic, PBC #1', body, DAY), [])

    def test_chatgpt(self):
        body = 'Order number: 123\nYour plan ChatGPT Plus Subscription\n€18.85\nVAT €4.15\nTotal €23.00\nYour subscription renews monthly. Your next billing date is Jan 5, 2027. You can cancel your subscription at any time.'
        self.one(recognize_mail('OpenAI <noreply@tm.openai.com>', 'ChatGPT - Your new plan', body, DAY), kind='charge', vendor='openai', plan='Plus', amount=2300, currency='EUR', unit='month')

    def test_apple_multiple_items(self):
        body = '''Receipt\nAPPLE ACCOUNT me@example.com\nApp Store\nDuolingo: Language Lessons\nSuper Duolingo (Annual)\nRenews December 5, 2027\nReport a Problem\n€59,99
iCloud+\niCloud+ with 200 GB (Monthly)\nRenews January 5, 2027\n€2,99\nSubtotal €60,00\nTotal €62,98'''
        events = recognize_mail('Apple <no_reply@email.apple.com>', 'Your receipt from Apple.', body, DAY)
        self.assertEqual([(e['vendor'], e['amount'], e['unit'], e['via']) for e in events], [('duolingo', 5999, 'year', 'Apple'), ('icloud', 299, 'month', 'Apple')])

    def test_apple_chinese(self):
        self.one(recognize_mail('Apple <no_reply@email.apple.com>', 'Apple 提供的收据', '收据\n订阅\niCloud+\niCloud+ 200GB (每月)\n续订日期 2027年1月5日\n¥21.00\n总计 ¥21.00', DAY),
                 vendor='icloud', amount=2100, currency='CNY', unit='month')

    def test_google_play(self):
        self.one(recognize_mail('Google Play <googleplay-noreply@google.com>', 'Your Google Play Order Receipt from Dec 5, 2026',
                                'Order number: GPA.1\nItem Price\nTelegram Premium (Telegram) $4.99/month\nAuto-renewing subscription\nTotal: $4.99 /month', DAY), vendor='telegram', amount=499, unit='month', via='Google Play')

    def test_paypal_and_italian(self):
        self.one(recognize_mail('<service@paypal.it>', 'Ricevuta del pagamento a Spotify AB', 'Hai pagato €10,99 EUR a Spotify AB\nTotale €10,99 EUR', DAY), vendor='spotify', amount=1099, via='PayPal')
        self.one(recognize_mail('Netflix <info@account.netflix.com>', 'La tua fattura Netflix', 'Periodo 05/12/2026 - 04/01/2027\n13,99 €\nTotale 13,99 €', DAY), vendor='netflix', amount=1399, unit='month')

    def test_other_kinds(self):
        openai = 'OpenAI <noreply@tm.openai.com>'
        self.one(recognize_mail(openai, 'Your ChatGPT Plus subscription has been canceled', 'You will have access until January 5, 2027.', DAY), kind='cancel', next=date(2027, 1, 5))
        self.one(recognize_mail(ANTHROPIC, 'Your payment was unsuccessful', 'We could not charge $20.00', DAY), kind='failed', vendor='claude')
        self.one(recognize_mail('Notion <team@notion.so>', 'Your subscription will renew soon', 'Notion Plus renews on December 19, 2026 for $96.00 per year', DAY), kind='upcoming', next=date(2026, 12, 19), amount=9600)
        self.one(recognize_mail('Perplexity <team@perplexity.ai>', 'Your free trial has started', 'Your trial ends on December 12, 2026. Then $20 per month.', DAY), kind='trial', next=date(2026, 12, 12))
        self.assertEqual(recognize_mail(ANTHROPIC, 'Your refund from Anthropic', 'Refund $20.00', DAY), [])

    def test_ignores_marketing_and_chatter(self):
        self.assertEqual(recognize_mail('Canva <mkt@canva.com>', 'Get 50% off Canva Pro this week', 'Only $6/month', DAY), [])
        self.assertEqual(recognize_mail('Claude <no-reply@claude.com>', "What's new in Claude Pro", 'Plans start at $20 per month', DAY), [])
        self.assertEqual(recognize_mail('A <friend@example.com>', 'dinner on friday?', 'I paid $20', DAY), [])

    def test_domain_registrar_uses_domain_as_plan(self):
        self.one(recognize_mail('Porkbun <support@porkbun.com>', 'porkbun.com order confirmation', 'Order ID: 12\nRenewal example.dev 1 year $12.87\nTotal $12.87', DAY), vendor='porkbun', plan='example.dev', unit='year')

    def test_bank_notes(self):
        self.one(recognize_note('【招商银行】您尾号1234的信用卡12月4日10:21消费人民币148.00元，商户ANTHROPIC', DAY), vendor='claude', amount=14800, currency='CNY', date=date(2026, 12, 4))
        self.one(recognize_note('Hai pagato 21,96 € presso OPENAI *CHATGPT SUBSCR', DAY), vendor='openai', amount=2196)
        self.one(recognize_note('You paid €29.90 at McFIT Milano on Dec 5', DAY), name='McFIT Milano', amount=2990)
        self.assertEqual(recognize_note('您的验证码是 123456，支付 20.00元', DAY), [])

    def test_paste_whole_receipt(self):
        self.one(recognize_paste(STRIPE, DAY), vendor='claude', plan='Max 5x', amount=2440, date=DAY)

    def test_html(self):
        self.assertEqual(html_text('<style>x{}</style><table><tr><td>Total</td><td>$20.00</td></tr></table>&nbsp;<p>Paid</p>'), 'Total $20.00\nPaid')


if __name__ == '__main__':
    unittest.main()
