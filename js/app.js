import { icon } from './icons.js';
import { convert, cycleDays, cycleName, iso, make, money, monthDays, nextCharge, nextOn, parse, parts, perMonth, projected, toMinor } from './calc.js';

const VERSION = '2.0.0';
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const WEEK = '日一二三四五六';
const CURRENCIES = { CNY: '人民币', EUR: '欧元', USD: '美元', GBP: '英镑', HKD: '港币', JPY: '日元', TWD: '新台币', KRW: '韩元', SGD: '新加坡元', AUD: '澳元', CAD: '加元', CHF: '瑞士法郎' };
const POPULAR = 'claude openai cursor google-ai spotify netflix youtube icloud googleone notion figma github bilibili iqiyi netease ticktick obsidian ovh microsoft365 dropbox adobe disneyplus prime telegram'.split(' ');

let S = null; // 服务器返回的全部数据
let catalog = { categories: {}, services: {} };
const ui = { tab: 'home', y: 0, m: 0, day: null, sort: 'date', cat: 'all', bar: null, stopped: false };
let installPrompt = null;
let scale = Math.round(Number(document.documentElement.style.getPropertyValue('--page-scale') || 1) * 100);

// ── 接口 ────────────────────────────────────────────────
async function request(path, options = {}, timeout = 60000) {
  let res;
  try {
    res = await fetch(`/api/${path}`, { credentials: 'same-origin', cache: 'no-store', ...options, headers: { 'X-Sub-Request': '1', ...options.headers }, signal: AbortSignal.timeout(timeout) });
  } catch { throw new Error('网络连接失败，请重试'); }
  const body = await res.json().catch(() => ({ error: '服务器暂时没有响应，请稍后再试' }));
  if (!res.ok) {
    if (res.status === 401 && S) showAuth('登录已过期，请重新登录');
    throw Object.assign(new Error(body.error || '请求失败'), { status: res.status });
  }
  if (body.subs && 'ingestToken' in body) apply(body);
  return body;
}
const post = (path, body = {}) => request(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

function apply(body) {
  S = body;
  try { localStorage.setItem('sub:theme', S.settings.theme); } catch { /* 只是首屏缓存 */ }
  applyTheme();
}
function refresh() {
  if (!S) return;
  renderShell();
  render();
  const detail = sheetOf('detail');
  if (detail) sub(detail.dataset.id) ? renderDetail(detail) : closeSheets();
}
function applyTheme() {
  const t = S?.settings.theme ?? 'auto';
  const theme = t === 'auto' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : t;
  document.documentElement.dataset.theme = theme;
  $('meta[name="theme-color"]').content = theme === 'dark' ? '#000000' : '#ffffff';
}

// ── 计算 ────────────────────────────────────────────────
const today = () => parse(S.today);
const base = () => S.settings.currency;
const sub = (id) => S.subs.find((s) => s.id === id);
const label = (s) => `${s.name}${s.plan ? ` ${s.plan}` : ''}`;
const live = () => S.subs.filter((s) => s.status === 'active');
const conv = (amount, currency) => convert(amount, currency, base(), S.rates);
/** 加总并折算；没有汇率的币种单独列出 */
function total(items) {
  let sum = 0; const rest = {};
  for (const i of items) {
    const v = conv(i.amount, i.currency);
    if (v === null) rest[i.currency] = (rest[i.currency] || 0) + i.amount; else sum += v;
  }
  return { sum, rest: Object.entries(rest).map(([c, a]) => `另有 ${money(a, c)}`).join('，') };
}
/** 某段日期里的扣费：已发生的 + 预计的 */
function items(from, to) {
  const out = [];
  for (const c of S.charges) {
    const day = parse(c.date), s = sub(c.sub_id);
    if (s && day >= from && day <= to) out.push({ sub: s, day, amount: c.amount, currency: c.currency, plan: c.plan, state: c.source === 'estimate' ? 'estimate' : 'paid' });
  }
  for (const s of S.subs) for (const day of projected(s, from, to)) out.push({ sub: s, day, amount: s.amount, currency: s.currency, plan: s.plan, state: 'due' });
  return out.sort((a, b) => a.day - b.day || b.amount - a.amount);
}
const monthItems = (y, m) => items(make(y, m, 1), make(y, m, monthDays(y, m)));
const relDay = (n) => ({ 0: '今天', 1: '明天', 2: '后天', '-1': '昨天' })[n] ?? (n > 0 ? `${n} 天后` : `${-n} 天前`);
const md = (n) => { const p = parts(n); return `${p.m}月${p.d}日`; };
const ymd = (n) => { const p = parts(n); return p.y === parts(today()).y ? md(n) : `${p.y}年${p.m}月${p.d}日`; };
const mdw = (n) => `${md(n)} 周${WEEK[parts(n).w]}`;
const approx = (amount, currency) => { const v = currency === base() ? null : conv(amount, currency); return v === null ? '' : `约 ${money(v, base())}`; };

// ── 小部件 ───────────────────────────────────────────────
const TINTS = ['#4f6fe0', '#2f9470', '#c9743a', '#8a5fc7', '#c4506f', '#2f88a8', '#7a7f2f'];
const tint = (text) => TINTS[[...text].reduce((a, c) => (a * 31 + c.codePointAt(0)) % 9973, 7) % TINTS.length];
/** 早先手动填的名称可能不带服务编号，按名称再找一次 */
function brand(vendor, name) {
  if (catalog.services[vendor]) return vendor;
  const q = (name || '').trim().toLowerCase();
  return q ? Object.keys(catalog.services).find((k) => catalog.services[k].name.toLowerCase() === q || catalog.services[k].words.includes(q)) : undefined;
}
function logo(vendor, name, size = 44) {
  const key = brand(vendor, name), s = catalog.services[key];
  if (s?.icon) return `<img class="logo" style="--s:${size}px" src="icons/brands/${key}.svg?v=2" alt="" decoding="sync">`;
  const first = [...(name || '').replace(/^[^\p{L}\p{N}]+/u, '')][0];
  return `<span class="logo${first || s ? '' : ' blank'}" style="--c:${s?.color ?? (first ? tint(name) : 'var(--fill)')};--s:${size}px" aria-hidden="true">${first ? esc(first.toUpperCase()) : icon('plus', size / 2.2, 2)}</span>`;
}
const button = (act, text, cls = '', extra = '') => `<button type="button" class="btn ${cls}" data-act="${act}" ${extra}>${text}</button>`;
const seg = (act, value, options) => `<div class="seg" role="group">${options.map(([v, name]) => `<button type="button" class="${String(v) === String(value) ? 'active' : ''}" aria-pressed="${String(v) === String(value)}" data-act="${act}" data-v="${v}">${name}</button>`).join('')}</div>`;
const section = (title, right = '') => `<div class="section-title"><h2>${title}</h2>${right}</div>`;
const closeX = `<button type="button" class="close-x" data-act="close" aria-label="关闭">${icon('x', 18, 2)}</button>`;
const setRow = (act, ico, name, desc, right = icon('right', 16), extra = '') =>
  `<button type="button" class="set-row" data-act="${act}" ${extra}><span class="set-ico">${icon(ico, 20)}</span><span class="set-main"><span class="set-name">${name}</span>${desc ? `<span class="set-desc">${desc}</span>` : ''}</span>${right}</button>`;

const TABS = [['home', '日历', 'calendar'], ['subs', '订阅', 'list'], ['stats', '统计', 'chart'], ['settings', '设置', 'sliders']];
function renderShell() {
  const tabs = TABS.map(([id, name, ico]) => `<button type="button" class="tab${id === ui.tab ? ' active' : ''}" data-act="tab" data-v="${id}"${id === ui.tab ? ' aria-current="page"' : ''}>${icon(ico, 23)}<span>${name}</span></button>`);
  tabs.splice(2, 0, `<button type="button" class="fab" data-act="add" aria-label="添加订阅">${icon('plus', 24, 2.2)}</button>`);
  $('#tabbar').innerHTML = tabs.join('');
  for (const [id] of TABS) $(`#view-${id}`).classList.toggle('active', id === ui.tab);
}
const render = () => ({ home: renderHome, subs: renderSubs, stats: renderStats, settings: renderSettings })[ui.tab]();

/** 一行：名称独占左侧整列、可以换行，右侧只放短的金额 */
const row = (s, sub, amount, small = '', soon = false) => `<button type="button" class="item" data-act="open" data-id="${s.id}">${logo(s.vendor, s.name)}
  <span class="item-main"><span class="item-title">${esc(s.name)}</span><span class="item-sub${soon ? ' soon' : ''}">${sub}</span></span>
  <span class="item-side"><span class="item-amount">${amount}</span>${small ? `<span class="item-sub">${small}</span>` : ''}</span></button>`;

// ── 日历首页 ─────────────────────────────────────────────
function monthPage(y, m, list) {
  const t = today(), first = make(y, m, 1), days = monthDays(y, m), lead = (parts(first).w + 6) % 7;
  const byDay = new Map();
  for (const i of list) byDay.set(i.day, [...(byDay.get(i.day) ?? []), i]);
  const cells = [];
  for (let d = first - lead; d < first + days || cells.length % 7; d++) {
    const n = parts(d).d, on = byDay.get(d) ?? [];
    if (d < first || d >= first + days) cells.push(`<span class="day out">${n}</span>`);
    else if (!on.length) cells.push(`<span class="day${d === t ? ' today' : ''}"><b>${n}</b></span>`);
    else cells.push(`<button type="button" class="day has${d === t ? ' today' : ''}${d === ui.day ? ' sel' : ''}${on.every((i) => i.state !== 'due') ? ' done' : ''}" data-act="day" data-v="${d}" aria-pressed="${d === ui.day}" aria-label="${md(d)}，${esc(on.map((i) => i.sub.name).join('、'))}">
      <span class="pile">${on.slice(0, 3).reverse().map((i) => logo(i.sub.vendor, i.sub.name, 30)).join('')}</span><b>${n}</b></button>`);
  }
  return `<div class="cal-head"><h2>${m}月 <span>${y}</span></h2><div>${y === parts(t).y && m === parts(t).m ? '' : '<button type="button" class="pill" data-act="month" data-v="0">今天</button>'}
      <button type="button" class="arrow" data-act="month" data-v="-1" aria-label="上个月">${icon('left', 20, 2)}</button><button type="button" class="arrow" data-act="month" data-v="1" aria-label="下个月">${icon('right', 20, 2)}</button></div></div>
    <div class="cal-grid cal-week">${[...'一二三四五六日'].map((w) => `<span>${w}</span>`).join('')}</div><div class="cal-grid">${cells.join('')}</div>`;
}
function renderHome() {
  const t = today(), now = parts(t);
  if (!ui.y) Object.assign(ui, { y: now.y, m: now.m, day: null });
  const { y, m } = ui, month = monthItems(y, m), sum = total(month), due = month.filter((i) => i.state === 'due'), left = total(due).sum;
  const current = y === now.y && m === now.m, past = y * 12 + m < now.y * 12 + now.m;
  const caption = !month.length ? `${m}月没有扣费` : past ? `${m}月已扣` : !current ? `${m}月要扣` : !due.length ? `${m}月已经全部扣完` : left < sum.sum ? `${m}月合计，还剩 ${money(left, base())} 没扣` : `${m}月要扣`;
  let title = `${m}月明细`, list = month;
  if (ui.day !== null) { title = mdw(ui.day); list = month.filter((i) => i.day === ui.day); }
  else if (current) {
    const next = items(t - 5, t + 400).filter((i) => i.state === 'due'), soon = next.filter((i) => i.day <= t + 31);
    title = '接下来'; list = soon.length >= 4 ? soon : next.slice(0, 6);
  }
  if (ui.sort === 'amount') list = [...list].sort((a, b) => (conv(b.amount, b.currency) ?? 0) - (conv(a.amount, a.currency) ?? 0));
  const when = (i) => `${parts(i.day).y === y || current ? mdw(i.day) : ymd(i.day)} · ${i.state === 'due' ? i.sub.trial_end && parse(i.sub.trial_end) === i.day ? '试用到期' : i.day < t ? '等待扣费' : relDay(i.day - t) : '已扣'}`;
  $('#view-home').innerHTML = `
    <header class="hero"><p class="hero-amount">${money(sum.sum, base())}</p><p>${caption}${sum.rest ? `，${sum.rest}` : ''}</p></header>
    <div class="cal"><div class="rings" aria-hidden="true">${'<i></i>'.repeat(12)}</div><div class="cal-page">${monthPage(y, m, month)}</div></div>
    ${S.notices.map((n) => `<div class="notice ${n.kind}"><button type="button" class="notice-main" data-act="${n.sub_id ? 'open' : 'dismiss'}" data-id="${n.sub_id ?? n.id}"><strong>${esc(n.title)}</strong><span>${esc(n.body)}</span></button>
      <button type="button" class="notice-x" data-act="dismiss" data-id="${n.id}" aria-label="知道了">${icon('x', 16, 2)}</button></div>`).join('')}
    ${suggestionList()}
    ${S.subs.length ? `<div class="section-title big-title"><h2>${title}</h2>${ui.day !== null ? '<button type="button" class="pill" data-act="day" data-v="all">看全部</button>' : list.length > 1 ? `<button type="button" class="pill" data-act="sort">${ui.sort === 'date' ? '按日期' : '按金额'}${icon('down', 14, 2)}</button>` : ''}</div>
      ${list.length ? `<div class="list">${list.map((i) => row(i.sub, when(i), money(i.amount, i.currency), '', i.state === 'due' && i.day - t <= 3)).join('')}</div>` : '<p class="empty">没有扣费</p>'}` : welcome()}`;
}
const welcome = () => `<div class="welcome"><h2>记下第一个订阅</h2><p>填好金额和日期，之后每一笔都会出现在日历上。</p>
  <div class="starters">${POPULAR.slice(0, 5).map((k) => `<button type="button" data-act="add" data-v="${k}" aria-label="添加 ${esc(catalog.services[k].name)}">${logo(k, catalog.services[k].name, 48)}</button>`).join('')}</div>
  ${button('add', '添加订阅', 'btn-primary btn-lg')}</div>`;
const suggestionList = () => !S.suggestions.length ? '' : `<div class="section-title big-title"><h2>可能是订阅</h2></div><div class="list">${S.suggestions.map((g) => `<div class="item suggest">${logo(g.vendor, g.name)}
  <span class="item-main"><span class="item-title">${esc(g.name)}</span><span class="item-sub">${cycleName(g.unit, g.every)} ${money(g.amount, g.currency)}</span></span>
  <span class="suggest-btns"><button type="button" class="btn btn-sm" data-act="ignore" data-key="${esc(g.key)}">不是</button><button type="button" class="btn btn-sm btn-primary" data-act="accept" data-key="${esc(g.key)}">添加</button></span></div>`).join('')}</div>`;
/** 翻页：旧的一页绕着上方线圈翻走 */
function turn(delta) {
  const old = $('.cal-page').cloneNode(true);
  const n = delta ? ui.y * 12 + ui.m - 1 + delta : 0;
  if (delta) { ui.y = Math.floor(n / 12); ui.m = n % 12 + 1; } else ui.y = 0;
  const back = delta < 0;
  ui.day = null;
  render();
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const page = $('.cal-page'), flat = { transform: 'rotateX(0)', opacity: 1 }, up = { transform: 'rotateX(82deg)', opacity: 0 };
  old.classList.add('ghost');
  old.setAttribute('aria-hidden', 'true');
  page.parentNode.append(old);
  if (back) { old.classList.add('under'); page.animate([up, flat], { duration: 380, easing: 'cubic-bezier(.16,1,.3,1)' }).finished.finally(() => old.remove()); }
  else old.animate([flat, up], { duration: 380, easing: 'cubic-bezier(.5,0,.75,.4)' }).finished.finally(() => old.remove());
}
let touch = null;
document.addEventListener('touchstart', (e) => { touch = e.target.closest('.cal') && e.touches.length === 1 ? [e.touches[0].clientX, e.touches[0].clientY] : null; }, { passive: true });
document.addEventListener('touchend', (e) => {
  if (!touch) return;
  const dx = e.changedTouches[0].clientX - touch[0], dy = e.changedTouches[0].clientY - touch[1];
  touch = null;
  if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.5) turn(dx < 0 ? 1 : -1);
}, { passive: true });

// ── 订阅 ────────────────────────────────────────────────
const cost = (s) => conv(perMonth(s), s.currency) ?? 0;
function renderSubs() {
  const active = live(), stopped = S.subs.filter((s) => s.status !== 'active');
  const cats = Object.entries(catalog.categories).filter(([id]) => active.some((s) => s.category === id));
  if (ui.cat !== 'all' && !cats.some(([id]) => id === ui.cat)) ui.cat = 'all';
  const shown = active.filter((s) => ui.cat === 'all' || s.category === ui.cat).sort((a, b) => cost(b) - cost(a));
  const line = (s) => {
    const next = nextCharge(s), when = s.status !== 'active' ? parse(s.ends) > today() ? `可用到 ${ymd(parse(s.ends))}` : `${ymd(parse(s.ends))}停用` : next === null ? '' : `${next - today() < 330 ? md(next) : ymd(next)}${s.trial_end ? '试用到期' : ''}`;
    return row(s, `${s.plan ? `${esc(s.plan)} · ` : ''}<span class="nowrap">${when}</span>`, money(s.amount, s.currency), cycleName(s.unit, s.every));
  };
  $('#view-subs').innerHTML = `<header class="page-head"><h1>订阅</h1>${active.length ? `<span class="count">${active.length} 个在用</span>` : ''}</header>
    ${cats.length > 1 ? `<div class="chips scroll">${[['all', '全部'], ...cats].map(([id, name]) => `<button type="button" class="chip${ui.cat === id ? ' active' : ''}" aria-pressed="${ui.cat === id}" data-act="cat" data-v="${id}">${name}</button>`).join('')}</div>` : ''}
    ${shown.length ? `<div class="list">${shown.map(line).join('')}</div>` : welcome()}
    ${stopped.length ? `<div class="section-title big-title"><h2>已停用</h2><button type="button" class="pill" data-act="stopped">${ui.stopped ? '收起' : `${stopped.length} 个`}</button></div>${ui.stopped ? `<div class="list off">${stopped.map(line).join('')}</div>` : ''}` : ''}`;
}

// ── 统计 ────────────────────────────────────────────────
function renderStats() {
  const active = live(), p = parts(today()), months = Array.from({ length: 12 }, (_, i) => { const n = p.y * 12 + p.m - 1 - 11 + i; return { y: Math.floor(n / 12), m: n % 12 + 1 }; });
  for (const x of months) { const list = monthItems(x.y, x.m); x.paid = total(list.filter((i) => i.state !== 'due')).sum; x.due = total(list.filter((i) => i.state === 'due')).sum; }
  const max = Math.max(...months.map((x) => x.paid + x.due), 1), at = ui.bar ?? 11, pick = months[at], H = 132;
  const cats = Object.entries(catalog.categories).map(([id, name]) => { const on = active.filter((s) => s.category === id); return { name, sum: on.reduce((a, s) => a + cost(s), 0), n: on.length }; }).filter((c) => c.n).sort((a, b) => b.sum - a.sum);
  const top = Math.max(...cats.map((c) => c.sum), 1), all = cats.reduce((a, c) => a + c.sum, 0);
  $('#view-stats').innerHTML = `<header class="page-head"><h1>统计</h1></header>
    <div class="pair"><div><p>每月平均</p><strong>${money(all, base())}</strong></div><div><p>全年大约</p><strong>${money(all * 12, base(), true)}</strong></div></div>
    <div class="card pad"><p class="muted">${pick.y}年${pick.m}月</p><p class="big">${money(pick.paid + pick.due, base())}</p><p class="muted">${pick.due ? `其中 ${money(pick.due, base())} 还没扣` : pick.paid ? '已全部扣费' : '没有扣费记录'}</p>
      <div class="bars" style="--h:${H}px">${months.map((x, i) => `<button type="button" class="bar${i === at ? ' sel' : ''}" data-act="bar" data-v="${i}" aria-label="${x.y}年${x.m}月 ${money(x.paid + x.due, base())}">
        <span class="col">${x.due ? `<i class="due" style="height:${Math.max(3, x.due / max * H)}px"></i>` : ''}${x.paid ? `<i style="height:${Math.max(3, x.paid / max * H)}px"></i>` : ''}</span><span>${x.m}</span></button>`).join('')}</div>
      <div class="legend"><span><i></i>已扣</span><span><i class="due"></i>待扣</span></div></div>
    ${cats.length ? `<div class="section-title big-title"><h2>每月花在哪里</h2></div><div class="cats">${cats.map((c) => `<div class="cat"><span>${c.name}<small>${c.n} 个</small></span><span class="tabular">${money(c.sum, base())}<small>${all ? Math.round(c.sum / all * 100) : 0}%</small></span><div class="track"><i style="width:${Math.max(1, c.sum / top * 100)}%"></i></div></div>`).join('')}</div>` : ''}
    <p class="note">按年、按季付的已平摊到每个月。${S.ratesDate && S.subs.some((s) => s.currency !== base()) ? `外币按欧洲央行 ${md(parse(S.ratesDate))} 汇率折算。` : ''}</p>`;
}

// ── 设置 ────────────────────────────────────────────────
const pushable = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
let pushOn = false;
function renderSettings() {
  const s = S.settings, standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const select = (key, value, options) => `<select class="mini" data-change="${key}" aria-label="${key}">${options.map(([v, name]) => `<option value="${v}"${String(v) === String(value) ? ' selected' : ''}>${name}</option>`).join('')}</select>`;
  const line = (name, control, desc = '') => `<div class="set-row"><span class="set-main"><span class="set-name">${name}</span>${desc ? `<span class="set-desc">${desc}</span>` : ''}</span>${control}</div>`;
  $('#view-settings').innerHTML = `<header class="page-head"><h1>设置</h1></header>
        ${section('扣费提醒')}
    <div class="card">
      ${line('手机通知', `<button type="button" class="switch${pushOn ? ' on' : ''}" role="switch" aria-checked="${pushOn}" aria-label="手机通知" data-act="push"></button>`, pushable() ? '扣费前提醒你' : 'iPhone 请先添加到主屏幕，再从桌面打开')}
      ${line('月付提前', select('remindMonth', s.remindMonth, [[0, '当天'], [1, '1 天'], [2, '2 天'], [3, '3 天'], [7, '7 天'], [-1, '不提醒']]))}
      ${line('年付提前', select('remindYear', s.remindYear, [[1, '1 天'], [3, '3 天'], [7, '7 天'], [14, '14 天'], [30, '30 天'], [-1, '不提醒']]))}
      ${line('提醒时间', select('remindHour', s.remindHour, Array.from({ length: 24 }, (_, h) => [h, `${h}:00`])))}
      ${setRow('ics', 'calendar', '加到系统日历', '在手机日历里看到每个扣费日')}
    </div>
    ${section('偏好')}
    <div class="card">
      ${line('折算币种', select('currency', s.currency, Object.entries(CURRENCIES)))}
      <div class="set-row stack"><span class="set-name">外观</span>${seg('theme', s.theme, [['auto', '跟随系统'], ['light', '浅色'], ['dark', '深色']])}</div>
      ${line('页面缩放', `<span class="stepper"><button type="button" data-act="scale" data-v="-5" aria-label="缩小">−</button><output>${scale}%</output><button type="button" data-act="scale" data-v="5" aria-label="放大">+</button></span>`)}
    </div>
    ${section('账号与数据')}
    <div class="card">
      ${line(esc(S.username), button('logout', '退出登录', 'btn-sm'))}
      ${setRow('password', 'lock', '修改密码', '')}
      ${setRow('export', 'download', '导出备份', '')}
      ${setRow('import', 'upload', '从备份恢复', '')}
      ${setRow('bulk', 'file', '批量录入', '从账单文件或扣费通知里找订阅')}
      ${standalone ? '' : installPrompt ? setRow('install', 'phone', '安装到手机桌面', '') : '<div class="set-row"><span class="set-main"><span class="set-name">安装到手机桌面</span><span class="set-desc">在浏览器菜单里选「添加到主屏幕」</span></span></div>'}
    </div>
    <p class="about">订阅管家 ${VERSION}</p>`;
}

// ── 弹层（配合系统返回键）─────────────────────────────────
const sheets = [];
const sheetOf = (id) => sheets.findLast((w) => w.id === id);
function openSheet(id, html, cls = '') {
  const w = document.createElement('div');
  w.id = id;
  w.className = `sheet-wrap ${cls}`;
  w.innerHTML = `<div class="overlay" data-act="close"></div><div class="sheet" role="dialog" aria-modal="true">${html}</div>`;
  document.body.appendChild(w);
  w.offsetHeight;
  w.classList.add('show');
  sheets.push(w);
  history.pushState({ depth: sheets.length }, '');
  return w;
}
function closeSheets(n = 1) {
  n = Math.min(n, sheets.length);
  return n ? new Promise((resolve) => { addEventListener('popstate', () => resolve(), { once: true }); history.go(-n); }) : Promise.resolve();
}
addEventListener('popstate', (e) => {
  const depth = e.state?.depth || 0;
  while (sheets.length > depth) {
    const w = sheets.pop();
    w.classList.remove('show');
    w.style.pointerEvents = 'none';
    for (const el of [w, ...w.querySelectorAll('[id]')]) el.removeAttribute('id'); // 退场动画期间不和新弹层重名
    setTimeout(() => w.remove(), 380);
  }
});
addEventListener('keydown', (e) => { if (e.key === 'Escape' && sheets.length) closeSheets(); });
function toast(msg, type = 'success') {
  const el = document.createElement('div');
  el.className = `toast toast-${type}`;
  el.textContent = msg;
  $('#toasts').replaceChildren(el);
  el.offsetHeight;
  el.classList.add('show');
  setTimeout(() => { el.classList.remove('show'); setTimeout(() => el.remove(), 400); }, type === 'error' ? 4500 : 2600);
}
const head = (title) => `<div class="sheet-head"><h2>${title}</h2>${closeX}</div>`;
function confirmSheet({ title, text, act, ok, danger = true, extra = '', data = '' }) {
  openSheet('confirm', `<div class="confirm"><h2>${title}</h2><p>${text}</p>${extra}</div><div class="sheet-foot">${button('close', '取消', 'btn-lg')}${button(act, ok, `btn-lg ${danger ? 'btn-solid-danger' : 'btn-primary'}`, data)}</div>`, 'center');
}

// ── 详情 ────────────────────────────────────────────────
function openDetail(id) {
  if (!sub(id)) return;
  const w = openSheet('detail', '');
  w.dataset.id = id;
  renderDetail(w);
}
function renderDetail(w) {
  const s = sub(w.dataset.id), next = nextCharge(s), history = S.charges.filter((c) => c.sub_id === s.id), t = today();
  const real = total(history), rows = [
    ['扣费周期', cycleName(s.unit, s.every)],
    s.trial_end && ['试用到期', ymd(parse(s.trial_end))],
    ['平均每月', s.unit === 'month' && s.every === 1 ? '' : money(perMonth(s), s.currency)],
    ['订阅账号', s.account], ['付款方式', [s.payment, s.via && `通过 ${s.via}`].filter(Boolean).join('，')],
    ['开始时间', ymd(parse(s.started))], ['累计已付', history.length ? `${money(real.sum, base())}，${history.length} 次` : ''], ['备注', s.note],
  ].filter((r) => r && r[1]);
  $('.sheet', w).innerHTML = `<div class="sheet-head">${logo(s.vendor, s.name, 52)}<div class="head-main"><h2>${esc(s.name)}</h2><p class="muted">${esc([s.plan, catalog.categories[s.category]].filter(Boolean).join(' · '))}</p></div>${closeX}</div>
    <div class="sheet-body">
      <div class="next"><p class="big">${money(s.amount, s.currency)}</p><p class="muted">${approx(s.amount, s.currency)}</p>
      <p class="when">${s.status === 'active' ? next === null ? '' : `<strong>${mdw(next)}</strong>${s.trial_end ? '试用到期后扣费' : '扣费'}，${relDay(next - t)}` : parse(s.ends) > t ? `已取消，可以用到 <strong>${ymd(parse(s.ends))}</strong>` : `已在 ${ymd(parse(s.ends))}停止`}</p></div>
      <dl class="facts">${rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>
      ${s.url ? `<a class="btn btn-block" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${icon('link', 17)}打开订阅管理页</a>` : ''}
      ${history.length ? `${section('扣费记录')}<div class="history">${history.slice(0, 40).map((c) => `<div><span>${ymd(parse(c.date))}</span><span class="muted">${c.source === 'estimate' ? '预计' : c.prorated ? '补差价' : ''}</span><span class="tabular">${money(c.amount, c.currency)}</span><button type="button" class="notice-x" data-act="charge-delete" data-id="${c.id}" aria-label="删除 ${c.date} 的记录">${icon('x', 14, 2)}</button></div>`).join('')}</div>` : ''}
    </div>
    <div class="sheet-foot">${button('delete', '删除', 'btn-lg btn-danger narrow')}${s.status === 'active' ? button('stop', '停用', 'btn-lg') : button('resume', '恢复', 'btn-lg')}${button('edit', '编辑', 'btn-lg btn-primary')}</div>`;
}

// ── 添加与编辑 ─────────────────────────────────────────────
let draft = null;
const CYCLES = { 'month-1': '每月', 'year-1': '每年' };
const lastCurrency = () => S.subs.reduce((a, s) => (!a || s.created > a.created ? s : a), null)?.currency ?? base();
/** 一屏填完：名称、金额、周期、日期，备注可不填 */
function openEditor(source = {}) {
  const next = source.id ? nextCharge(source) : null;
  draft = { vendor: '', name: '', plan: '', currency: lastCurrency(), unit: 'month', every: 1, category: 'other', account: '', payment: '', note: '', url: '', trial_end: null, ...source };
  const d = draft;
  d.shown = d.id ? iso(next ?? parse(d.anchor)) : S.today;
  d.custom = !(`${d.unit}-${d.every}` in CYCLES);
  const line = (name, inner) => `<label class="line"><span>${name}</span>${inner}</label>`;
  const old = [['account', '账号', 80], ['payment', '付款方式', 40], ['note', '更多备注', 500]].filter(([k]) => d[k]); // 以前填过的才显示
  const w = openSheet('editor', `${head(d.id ? '编辑订阅' : '添加订阅')}<form class="sheet-body" id="editor-form" novalidate>
    <div class="who"><span id="ed-logo"></span><input id="ed-name" name="name" value="${esc(d.name)}" maxlength="40" placeholder="名称，例如 Claude" autocomplete="off" enterkeyhint="next" aria-label="名称"></div>
    ${d.id ? '' : '<div class="picks" id="ed-picks"></div>'}
    <div class="amount-box"><select name="currency" aria-label="币种">${[...new Set([...Object.keys(CURRENCIES), d.currency])].map((c) => `<option value="${c}"${c === d.currency ? ' selected' : ''}>${c}</option>`).join('')}</select><input name="amount" inputmode="decimal" placeholder="0" value="${d.amount == null ? '' : d.amount / 100}" autocomplete="off" aria-label="每次扣多少"></div>
    <div id="cycle"></div>
    <div class="lines">
      ${line('下次扣费日', `<input type="date" name="shown" value="${d.shown}" min="2000-01-01" max="2100-12-31">`)}
      ${line('备注', `<input name="plan" value="${esc(d.plan)}" maxlength="60" placeholder="套餐、账号，可不填" autocomplete="off">`)}
      ${old.map(([k, name, max]) => line(name, `<input name="${k}" value="${esc(d[k])}" maxlength="${max}" autocomplete="off">`)).join('')}
      ${d.trial_end ? line('这天试用到期', '<input type="checkbox" name="trial" checked>') : ''}
    </div>
    <div id="ed-hint" role="status"></div>
  </form><div class="sheet-foot"><button type="submit" form="editor-form" class="btn btn-lg btn-primary">${d.id ? '保存' : '添加'}</button></div>`);
  const form = $('#editor-form', w);
  form.addEventListener('submit', saveEditor);
  form.addEventListener('input', (e) => { if (e.target.name === 'name') { renderPicks(); renderWho(); } renderHint(); });
  renderWho(); renderPicks(); renderCycle(); renderHint();
}
const editor = () => $('#editor-form').elements;
/** 名称对得上目录就认作那个服务，图标、分类、管理页都自动带出 */
function known() {
  const name = editor().name.value.trim();
  return draft.vendor && draft.name === name ? draft.vendor : brand('', name) ?? '';
}
function renderWho() { $('#ed-logo').innerHTML = logo(known(), editor().name.value, 52); }
function renderPicks() {
  const box = $('#ed-picks');
  if (!box) return;
  const q = editor().name.value.trim().toLowerCase(), all = Object.entries(catalog.services);
  const keys = q ? all.filter(([, s]) => s.name.toLowerCase().includes(q) || s.words.some((x) => x.startsWith(q))).map(([k]) => k) : POPULAR;
  box.hidden = !keys.length || (keys.length === 1 && catalog.services[keys[0]].name === editor().name.value);
  box.innerHTML = keys.slice(0, 24).map((k) => `<button type="button" data-act="pick" data-v="${k}">${logo(k, catalog.services[k].name, 46)}<span>${esc(catalog.services[k].name)}</span></button>`).join('');
  box.scrollLeft = 0;
}
function renderCycle() {
  const d = draft, unit = { day: '天', week: '周', month: '个月', year: '年' };
  $('#cycle').innerHTML = seg('cycle', d.custom ? 'custom' : `${d.unit}-${d.every}`, [...Object.entries(CYCLES), ['custom', '其他']])
    + (d.custom ? `<div class="custom-cycle">每<input name="every" type="number" inputmode="numeric" min="1" max="60" value="${d.every}" aria-label="间隔"><select name="unit" aria-label="单位">${Object.entries(unit).map(([v, n]) => `<option value="${v}"${v === d.unit ? ' selected' : ''}>${n}</option>`).join('')}</select>扣一次</div>` : '');
}
function readCycle() {
  const f = editor();
  return draft.custom ? { unit: f.unit.value, every: Math.min(60, Math.max(1, Math.trunc(Number(f.every.value)) || 1)) } : { unit: draft.unit, every: draft.every };
}
/** 用一句话复述，顺便拦下“按月付、却填了半年后”这种常见笔误 */
function renderHint() {
  const f = editor(), { unit, every } = readCycle(), box = $('#ed-hint');
  if (!f.shown.value) { box.innerHTML = ''; return; }
  const day = parse(f.shown.value), gap = day - today(), p = parts(day), amount = toMinor(f.amount.value);
  if (gap > cycleDays(unit, every) + 15 && !f.trial?.checked && unit !== 'year') {
    box.innerHTML = `<div class="hint-warn"><span>选的是${cycleName(unit, every)}扣，但下次在 ${Math.round(gap / 30.4)} 个月后。是按年付吗？</span><button type="button" class="btn btn-sm btn-primary" data-act="cycle" data-v="year-1">改成每年</button></div>`;
    return;
  }
  const on = unit === 'month' ? `${cycleName(unit, every)} ${p.d} 日` : unit === 'year' ? `${cycleName(unit, every)} ${p.m}月${p.d}日` : cycleName(unit, every);
  const next = gap >= 0 ? day : nextOn(day, unit, every, today());
  box.innerHTML = `<p>${on}扣${amount ? ` ${money(amount, f.currency.value)}` : '费'}，下次是 ${ymd(next)}</p>`;
}
async function saveEditor(e) {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target)), d = draft, amount = toMinor(f.amount), name = f.name.trim(), { unit, every } = readCycle();
  if (!name) { editor().name.focus(); return toast('先填名称', 'error'); }
  if (amount === null) { editor().amount.focus(); return toast('请填写金额，例如 20 或 9.99', 'error'); }
  if (!f.shown) return toast('请选择下次扣费日', 'error');
  const vendor = known(), service = catalog.services[vendor];
  // 没改日期和周期就沿用原来的锚点，“每月 31 日”这类规律才不会丢
  const same = d.id && f.shown === d.shown && unit === d.unit && every === d.every;
  const body = { id: d.id, vendor, name, plan: f.plan, amount, currency: f.currency, unit, every, anchor: same ? d.anchor : f.shown, trial_end: f.trial ? f.shown : null,
    account: f.account ?? '', payment: f.payment ?? '', note: f.note ?? '',
    category: d.id && vendor === d.vendor ? d.category : service?.cat ?? d.category, url: d.id && vendor === d.vendor ? d.url : service?.url ?? '' };
  await busy(e.submitter, async () => {
    await post('subs/save', body);
    await closeSheets(1);
    refresh();
    toast(d.id ? '已保存' : `已添加 ${name}`);
  });
}

// ── 批量录入 ─────────────────────────────────────────────
function openBulk() {
  openSheet('bulk', `${head('批量录入')}<div class="sheet-body flush">${setRow('import', 'file', '导入账单文件', '支付宝、微信、PayPal、银行导出的 CSV 或 Excel')}
    ${setRow('paste', 'paste', '粘贴一段文字', '收据、扣费短信、支付通知')}${setRow('phone', 'phone', '转发手机扣费通知', '银行短信一到就自动记账')}</div>`);
}
function openPaste(text = '') {
  openSheet('paste', `${head('粘贴收据或扣费通知')}<div class="sheet-body"><textarea class="input" id="paste-text" rows="8" placeholder="例如：【招商银行】您尾号 1234 的信用卡 12月5日消费 148.00 元，商户 ANTHROPIC">${esc(text)}</textarea><p class="hint">邮件收据整封复制进来效果最好，会识别出套餐、周期和下次扣费日。</p></div>
    <div class="sheet-foot">${button('close', '取消', 'btn-lg')}${button('paste-go', '识别', 'btn-lg btn-primary')}</div>`);
}
function found(r) {
  if (r.restored !== undefined) return toast(r.restored ? `已恢复 ${r.restored} 个订阅` : '备份里的订阅都已存在');
  if (r.names.length) toast(`认出了 ${r.names.slice(0, 3).join('、')}${r.names.length > 3 ? ` 等 ${r.names.length} 个订阅` : ''}`);
  else if (S.suggestions.length && r.recognized) toast('找到可能的订阅，请在首页确认');
  else toast(r.total === undefined ? '没有认出扣费信息，可以手动添加' : `看过 ${r.total} 笔明细，没有发现订阅`, 'error');
}
const copyBox = (text, name) => `<div class="copy"><code>${esc(text)}</code><button type="button" class="btn btn-sm" data-act="copy" data-text="${esc(text)}" aria-label="复制${name}">复制</button></div>`;
const ingestURL = () => `${location.origin}/api/ingest`;
function openPhone() {
  openSheet('phone', `${head('转发手机扣费通知')}<div class="sheet-body guide"><p>让手机收到扣费短信或通知时，自动把文字发到这里。只需设置一次。</p>
    <h3>接收地址</h3>${copyBox(ingestURL(), '接收地址')}<h3>请求头 Authorization</h3>${copyBox(`Bearer ${S.ingestToken}`, '请求头')}
    <h3>iPhone</h3><ol class="steps"><li>快捷指令 → 自动化 → 新建 → 信息</li><li>信息包含填「扣款」或「消费」，选「立即运行」</li><li>添加操作「获取 URL 内容」，填上面的地址，方法选 POST，加上请求头</li><li>请求体选「文件」，内容选「快捷指令输入」</li></ol>
    <h3>安卓</h3><ol class="steps"><li>安装 MacroDroid 或 Tasker，新建触发器「收到通知」，应用选银行、短信或支付宝</li><li>动作选「HTTP 请求」，方法 POST，填地址和请求头</li><li>内容类型选 text/plain，正文放通知标题和通知文字</li></ol>
    <p class="hint">这个密钥只能写入，读不到你的数据。泄露了就换一个，旧的立即失效。</p>${button('rotate', '更换密钥', 'btn-block', 'data-v="ingest"')}</div>`);
}
function openIcs() {
  const url = `${location.host}/cal/${S.calendarToken}.ics`;
  openSheet('ics', `${head('加到系统日历')}<div class="sheet-body guide"><p>系统日历会定期更新，订阅有变化时不用重新添加。</p>
    <a class="btn btn-primary btn-lg btn-block" href="webcal://${url}">${icon('calendar', 18)}iPhone 直接订阅</a>
    <h3>安卓 / Google 日历</h3><ol class="steps"><li>复制下面的地址</li><li>电脑打开 <a href="https://calendar.google.com/calendar/u/0/r/settings/addbyurl" target="_blank" rel="noopener noreferrer">Google 日历的「通过网址添加」</a>，粘贴后添加</li></ol>${copyBox(`${location.protocol}//${url}`, '日历地址')}
    <p class="hint">有这个地址的人都能看到你的扣费日程，不要发给别人。</p>${button('rotate', '更换地址', 'btn-block', 'data-v="calendar"')}</div>`);
}
function openPassword() {
  const w = openSheet('password', `${head('修改密码')}<form class="sheet-body" id="password-form"><input type="text" name="username" autocomplete="username" value="${esc(S.username)}" hidden>
    <label class="field"><span class="field-label">旧密码</span><input class="input" name="oldPassword" type="password" autocomplete="current-password" minlength="8" maxlength="128" required></label>
    <label class="field"><span class="field-label">新密码</span><input class="input" name="newPassword" type="password" autocomplete="new-password" minlength="8" maxlength="128" required placeholder="至少 8 位"></label><p class="hint">修改后其他设备需要重新登录。</p></form>
    <div class="sheet-foot">${button('close', '取消', 'btn-lg')}<button type="submit" form="password-form" class="btn btn-lg btn-primary">修改密码</button></div>`);
  $('#password-form', w).addEventListener('submit', async (e) => {
    e.preventDefault();
    const { oldPassword, newPassword } = Object.fromEntries(new FormData(e.target));
    await busy(e.submitter, async () => { await post('change-password', { oldPassword, newPassword }); await closeSheets(); toast('密码已修改'); });
  });
}

// ── 推送 ────────────────────────────────────────────────
const keyBytes = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
async function syncPush() {
  if (!pushable() || Notification.permission !== 'granted') return;
  const current = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
  if (current) { await post('push/subscribe', current.toJSON()); pushOn = true; }
  if (ui.tab === 'settings' && !sheets.length) render();
}
async function togglePush() {
  if (!pushable()) return toast('当前浏览器不支持。iPhone 请先添加到主屏幕，再从桌面打开', 'error');
  const manager = (await navigator.serviceWorker.ready).pushManager;
  let current = await manager.getSubscription();
  if (pushOn && current) {
    await post('push/unsubscribe', { endpoint: current.endpoint });
    await current.unsubscribe();
    pushOn = false;
    return render();
  }
  if (await Notification.requestPermission() !== 'granted') return toast('通知权限被拒绝，请在系统设置里打开', 'error');
  try { current ??= await manager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(S.pushKey) }); }
  catch { return toast('浏览器没能开启推送，请稍后再试', 'error'); }
  await post('push/subscribe', current.toJSON());
  pushOn = true;
  render();
  await post('push/test');
  toast('已开启，刚发了一条测试通知');
}

// ── 操作 ────────────────────────────────────────────────
let working = false;
async function busy(el, fn, text) {
  if (working) return;
  working = true;
  const before = el?.innerHTML;
  if (el) { el.disabled = true; if (text) el.textContent = text; }
  try { await fn(); }
  catch (error) { toast(error.message || '出错了，请重试', 'error'); }
  finally { working = false; if (el?.isConnected) { el.disabled = false; if (text) el.innerHTML = before; } }
}
const act = (path, body, message) => async () => { await post(path, body); refresh(); if (message) toast(message); };
const settle = async (path, body, message, depth) => { await post(path, body); await closeSheets(depth); refresh(); toast(message); };
const ACTIONS = {
  close: () => closeSheets(),
  tab: (el) => {
    const v = el.dataset.v;
    if (v === ui.tab) { if (v === 'home') { ui.y = 0; render(); } return $(`#view-${v}`).scrollTo({ top: 0, behavior: 'smooth' }); }
    ui.tab = v; ui.bar = null; if (v === 'home') ui.y = 0;
    renderShell(); render();
  },
  open: (el) => openDetail(el.dataset.id),
  add: (el) => { const k = el.dataset.v; openEditor(k ? { vendor: k, name: catalog.services[k].name } : {}); },
  pick: (el) => { const k = el.dataset.v; draft.vendor = k; draft.name = editor().name.value = catalog.services[k].name; renderPicks(); renderWho(); renderHint(); if (!editor().amount.value) editor().amount.focus(); },
  cycle: (el) => {
    if (el.dataset.v === 'custom') Object.assign(draft, { custom: true, ...(draft.unit === 'month' && draft.every === 1 ? { every: 3 } : {}) });
    else { const [unit, every] = el.dataset.v.split('-'); Object.assign(draft, { unit, every: Number(every), custom: false }); }
    renderCycle(); renderHint();
  },
  edit: () => openEditor(sub(sheetOf('detail').dataset.id)),
  stop: () => {
    const s = sub(sheetOf('detail').dataset.id);
    confirmSheet({ title: `停用 ${esc(label(s))}？`, text: '这里只是停止记账和提醒，还需要在服务网站上取消才会停止扣费。', act: 'stop-go', ok: '停用', danger: false, extra: `<label class="field"><span class="field-label">可以用到哪天</span><input class="input" type="date" id="stop-date" value="${iso(nextCharge(s) ?? today())}"></label>` });
  },
  'stop-go': (el) => busy(el, () => settle('subs/stop', { id: sheetOf('detail').dataset.id, ends: $('#stop-date').value }, '已停用', 1)),
  resume: (el) => busy(el, act('subs/resume', { id: sheetOf('detail').dataset.id }, '已恢复')),
  delete: () => { const s = sub(sheetOf('detail').dataset.id); confirmSheet({ title: `删除 ${esc(label(s))}？`, text: `扣费记录会一起删除，无法恢复。${s.source !== 'manual' ? '以后也不会再自动识别它，需要时可以手动添加回来。' : ''}`, act: 'delete-go', ok: '删除' }); },
  'delete-go': (el) => busy(el, async () => { const id = sheetOf('detail').dataset.id; await post('subs/delete', { id }); await closeSheets(2); refresh(); toast('已删除'); }),
  'charge-delete': (el) => busy(el, act('charges/delete', { id: Number(el.dataset.id) }, '已删除这笔记录')),
  dismiss: (el) => busy(el, act('notices/dismiss', { id: Number(el.dataset.id) })),
  accept: (el) => busy(el, act('suggest/accept', { key: el.dataset.key }, '已添加')),
  ignore: (el) => busy(el, act('suggest/ignore', { key: el.dataset.key }, '以后不再提示')),
  month: (el) => turn(Number(el.dataset.v)),
  sort: () => { ui.sort = ui.sort === 'date' ? 'amount' : 'date'; render(); },
  day: (el) => { const v = el.dataset.v === 'all' ? null : Number(el.dataset.v); ui.day = v === ui.day ? null : v; render(); },
  cat: (el) => { ui.cat = el.dataset.v; const x = $('.chips.scroll').scrollLeft; render(); $('.chips.scroll').scrollLeft = x; },
  bar: (el) => { ui.bar = Number(el.dataset.v); render(); }, stopped: () => { ui.stopped = !ui.stopped; render(); },
  bulk: openBulk,
  import: () => $('#import-file').click(), paste: () => openPaste(), phone: openPhone, ics: openIcs, password: openPassword,
  'paste-go': (el) => busy(el, async () => { const r = await post('paste', { text: $('#paste-text').value }); if (r.recognized) { await closeSheets(sheets.length); ui.tab = 'home'; } refresh(); found(r); }),
  copy: async (el) => { try { await navigator.clipboard.writeText(el.dataset.text); toast('已复制'); } catch { toast('复制失败，请长按文字手动复制', 'error'); } },
  rotate: (el) => busy(el, async () => { await post('rotate', { kind: el.dataset.v }); await closeSheets(); (el.dataset.v === 'ingest' ? openPhone : openIcs)(); toast('已更换，旧的已失效'); }),
  push: (el) => busy(el, togglePush),
  theme: (el) => busy(null, act('settings', { theme: el.dataset.v })),
  scale: (el) => { scale = Math.max(50, Math.min(150, scale + Number(el.dataset.v))); document.documentElement.style.setProperty('--page-scale', scale / 100); try { localStorage.setItem('sub:scale', scale); } catch { /* 只影响下次打开 */ } render(); },
  export: (el) => busy(el, async () => {
    const data = await request('export'), a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], { type: 'application/json' }));
    a.download = `订阅管家-${S.today}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }),
  logout: (el) => busy(el, async () => { await post('logout'); showAuth(); }),
  install: async () => { installPrompt?.prompt(); installPrompt = null; },
};
document.addEventListener('click', (e) => {
  const el = e.target.closest('[data-act]');
  if (el && !el.disabled) ACTIONS[el.dataset.act]?.(el);
});
document.addEventListener('change', (e) => {
  const key = e.target.dataset?.change;
  if (key) busy(null, act('settings', { [key]: key === 'currency' ? e.target.value : Number(e.target.value) }));
});
$('#import-file').addEventListener('change', (e) => {
  const file = e.target.files[0];
  e.target.value = '';
  if (!file) return;
  if (file.size > 12 * 1024 * 1024) return toast('文件太大，请缩短导出的时间范围', 'error');
  toast('正在识别账单', 'info');
  busy(null, async () => { const r = await request('import', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file }, 120000); await closeSheets(sheets.length); ui.tab = 'home'; refresh(); found(r); });
});
addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); installPrompt = e; if (S && ui.tab === 'settings') render(); });
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyTheme);
document.addEventListener('visibilitychange', () => { if (!document.hidden && S && !working) request('data').then(refresh).catch(() => {}); });
addEventListener('hashchange', openLinked);
navigator.serviceWorker?.addEventListener('message', (e) => { if (e.data?.open) { location.hash = e.data.open; } });

// ── 启动 ────────────────────────────────────────────────
function openLinked() {
  const id = location.hash.match(/^#sub=([\w-]+)/)?.[1];
  if (!S || !location.hash) return;
  history.replaceState(history.state, '', location.pathname);
  if (id) openDetail(id);
}
function showAuth(message = '') {
  S = null;
  for (const w of sheets.splice(0)) w.remove();
  history.replaceState(null, '');
  for (const v of document.querySelectorAll('.view')) v.innerHTML = '';
  $('#app').hidden = true;
  $('#auth-screen').hidden = false;
  $('#auth-error').textContent = message;
}
async function enter() {
  if (!Object.keys(catalog.services).length) catalog = await fetch('catalog.json').then((r) => r.json());
  await request('data');
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (tz && tz !== S.settings.tz) await post('settings', { tz }).catch(() => {});
  ui.tab = 'home';
  refresh();
  $('#auth-screen').hidden = true;
  $('#app').hidden = false;
  $('#auth-form').reset();
  openLinked();
  syncPush().catch(() => {});
  if ('caches' in window) { // 从其他应用“分享”过来的文字
    const box = await caches.open('shared'), hit = await box.match('/shared');
    if (hit) { await box.delete('/shared'); openPaste(await hit.text()); }
  }
}
let register = false;
$('#auth-switch').addEventListener('click', () => {
  register = !register;
  $('#auth-heading').textContent = register ? '注册' : '登录';
  $('#auth-submit').textContent = register ? '注册并开始使用' : '登录';
  $('#auth-switch').textContent = register ? '已有账号？登录' : '还没有账号？注册';
  $('#auth-password').autocomplete = register ? 'new-password' : 'current-password';
  $('#auth-confirm-wrap').hidden = !register;
  $('#auth-confirm').required = register;
  $('#auth-error').textContent = '';
});
$('#auth-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const button = $('#auth-submit');
  if (register && $('#auth-password').value !== $('#auth-confirm').value) { $('#auth-error').textContent = '两次输入的密码不一致'; return; }
  button.disabled = true;
  $('#auth-error').textContent = '';
  try { await post(register ? 'register' : 'login', { username: $('#auth-username').value.trim(), password: $('#auth-password').value }); await enter(); }
  catch (error) { $('#auth-error').textContent = error.message; }
  finally { button.disabled = false; }
});
if (history.state?.depth) history.replaceState(null, '');
enter().catch((error) => showAuth(error.status === 401 ? '' : '暂时无法连接服务器，请稍后再试'));
if ('serviceWorker' in navigator) addEventListener('load', () => navigator.serviceWorker.register('sw.js').catch(() => {}));
