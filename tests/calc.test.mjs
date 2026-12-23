import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { convert, cycleName, iso, money, nextCharge, nextOn, parse, projected, toMinor } from '../js/calc.js';

test('与服务器相同的周期用例', () => {
  for (const c of JSON.parse(readFileSync(new URL('./cycles.json', import.meta.url))))
    assert.equal(iso(nextOn(parse(c.anchor), c.unit, c.every, parse(c.from))), c.next, JSON.stringify(c));
});
const sub = { anchor: '2026-10-31', rolled: '2026-11-30', unit: 'month', every: 1, status: 'active', ends: null, trial_end: null };
test('预测从未记账的日子开始', () => {
  assert.deepEqual(projected(sub, parse('2026-11-01'), parse('2027-02-28')).map(iso), ['2026-12-31', '2027-01-31', '2027-02-28']);
  assert.equal(iso(nextCharge(sub)), '2026-12-31');
  assert.equal(iso(nextCharge({ ...sub, trial_end: '2027-01-10' })), '2027-01-31');
  assert.equal(nextCharge({ ...sub, status: 'stopped', ends: '2027-01-31' }), null);
  assert.equal(iso(nextCharge({ ...sub, unit: 'year', anchor: '2028-03-01', rolled: '2028-02-29' })), '2028-03-01');
});
test('金额', () => {
  assert.equal(toMinor('23,4'), 2340); assert.equal(toMinor('1,234.56'), 123456); assert.equal(toMinor('1,299'), 129900); assert.equal(toMinor('abc'), null);
  assert.equal(money(2440, 'USD'), '$24.40'); assert.equal(money(2000, 'EUR'), '€20'); assert.equal(cycleName('month', 3), '每季');
  assert.equal(convert(1000, 'EUR', 'CNY', { EUR: 1, CNY: 8 }), 8000); assert.equal(convert(1, 'TWD', 'CNY', { CNY: 8 }), null);
});
