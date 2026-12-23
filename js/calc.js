// 日期与金额计算。周期算法与 cycles.py 相同，两边共用 tests/cycles.json 用例。
const DAY = 86400000;
export const parse = (s) => { const [y, m, d] = s.split('-').map(Number); return Date.UTC(y, m - 1, d) / DAY; };
export const parts = (n) => { const t = new Date(n * DAY); return { y: t.getUTCFullYear(), m: t.getUTCMonth() + 1, d: t.getUTCDate(), w: t.getUTCDay() }; };
export const iso = (n) => new Date(n * DAY).toISOString().slice(0, 10);
export const make = (y, m, d) => Date.UTC(y, m - 1, d) / DAY;
export const monthDays = (y, m) => new Date(Date.UTC(y, m, 0)).getUTCDate();
export function addMonths(n, count) {
  const { y, m, d } = parts(n), index = y * 12 + m - 1 + count;
  const Y = Math.floor(index / 12), M = index - Y * 12 + 1;
  return make(Y, M, Math.min(d, monthDays(Y, M)));
}
const LENGTH = { day: 1, week: 7, month: 30.4, year: 365 };
export const cycleDays = (unit, every) => LENGTH[unit] * every;
export function occurrence(anchor, unit, every, k) {
  if (unit === 'day' || unit === 'week') return anchor + k * every * (unit === 'week' ? 7 : 1);
  return addMonths(anchor, k * every * (unit === 'year' ? 12 : 1));
}
export function nextOn(anchor, unit, every, day) {
  let k = Math.max(0, Math.trunc((day - anchor) / cycleDays(unit, every)) - 1);
  while (occurrence(anchor, unit, every, k) < day) k++;
  return occurrence(anchor, unit, every, k);
}

/** 还没记账的扣费日，落在 [from, to] 之间 */
export function projected(sub, from, to) {
  const anchor = parse(sub.anchor), out = [];
  let start = Math.max(from, parse(sub.rolled) + 1, anchor);
  if (sub.trial_end) start = Math.max(start, parse(sub.trial_end));
  const end = sub.ends ? Math.min(to, parse(sub.ends) - 1) : sub.status === 'active' ? to : -Infinity;
  for (let day = start <= end ? nextOn(anchor, sub.unit, sub.every, start) : Infinity; day <= end; day = nextOn(anchor, sub.unit, sub.every, day + 1)) out.push(day);
  return out;
}
export function nextCharge(sub) {
  if (sub.status !== 'active') return null;
  return projected(sub, 0, Math.max(parse(sub.rolled), parse(sub.anchor), sub.trial_end ? parse(sub.trial_end) : 0) + cycleDays(sub.unit, sub.every) * 1.1 + 40)[0] ?? null;
}

/** 折算到目标币种；没有汇率时返回 null */
export function convert(amount, from, to, rates) {
  if (from === to) return amount;
  return rates[from] && rates[to] ? amount / rates[from] * rates[to] : null;
}
export const perMonth = (sub) => sub.amount * { day: 30.4375, week: 4.348, month: 1, year: 1 / 12 }[sub.unit] / sub.every;

const SIGN = { CNY: '¥', USD: '$', EUR: '€', GBP: '£', HKD: 'HK$', JPY: 'JP¥', TWD: 'NT$', KRW: '₩', SGD: 'S$', AUD: 'A$', CAD: 'C$', CHF: 'CHF ' };
export function money(amount, currency, round = false) {
  const digits = round || amount % 100 === 0 ? 0 : 2;
  return (SIGN[currency] ?? `${currency} `) + (amount / 100).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
export function cycleName(unit, every) {
  if (unit === 'month') return { 1: '每月', 3: '每季', 6: '每半年', 12: '每年' }[every] ?? `每 ${every} 个月`;
  return { day: every === 1 ? '每天' : `每 ${every} 天`, week: every === 1 ? '每周' : `每 ${every} 周`, year: every === 1 ? '每年' : `每 ${every} 年` }[unit];
}
/** "23,40" / "1,234.5" → 分 */
export function toMinor(text) {
  const s = String(text).trim().replace(/[\s¥$€£]/g, '');
  if (!/^\d[\d.,]*$/.test(s)) return null;
  const tail = s.match(/[.,](\d{1,2})$/);
  const whole = (tail ? s.slice(0, tail.index) : s).replace(/[.,]/g, '');
  return Number(whole) * 100 + (tail ? Number(tail[1].padEnd(2, '0')) : 0);
}
