import { icon } from './icons.js';
import { convert, cycleName, iso, make, money, monthDays, nextCharge, parse, parts, perMonth, projected, toMinor } from './calc.js';

const VERSION = '1.0.0';
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const WEEK = '日一二三四五六';
const CURRENCIES = { CNY: '人民币', EUR: '欧元', USD: '美元', GBP: '英镑', HKD: '港币', JPY: '日元', TWD: '新台币', KRW: '韩元', SGD: '新加坡元', AUD: '澳元', CAD: '加元', CHF: '瑞士法郎' };
const POPULAR = 'claude openai cursor google-ai copilot github perplexity notion netflix spotify youtube icloud googleone bilibili iqiyi netease microsoft365 cloudflare ovh'.split(' ');

let S = null; // 服务器返回的全部数据
let catalog = { categories: {}, services: {} };
const ui = { tab: 'home', y: 0, m: 0, day: null, seg: 'list', cat: 'all', bar: null, stopped: false, allUpcoming: false };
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

let poll = null;
function apply(body) {
  S = body;
  try { localStorage.setItem('sub:theme', S.settings.theme); } catch { /* 只是首屏缓存 */ }
  applyTheme();
  clearTimeout(poll);
  if (S.mailboxes.some((b) => b.progress)) poll = setTimeout(() => request('data').then(refresh).catch(() => {}), 2000);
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
  $('meta[name="theme-color"]').content = theme === 'dark' ? '#000000' : '#f5f5f7';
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
const hue = (text) => ['#596977', '#6b5b7b', '#4d6b5f', '#7a5c4a', '#4a6585'][[...text].reduce((a, c) => a + c.codePointAt(0), 0) % 5];
function logo(vendor, name, size = 40) {
  const s = catalog.services[vendor];
  const inner = s?.icon ? `<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="${s.icon}"/></svg>` : esc([...(name || '?').replace(/^[^\p{L}\p{N}]+/u, '') || '?'][0].toUpperCase());
  return `<span class="logo" style="--c:${s?.color ?? hue(name || '')};--s:${size}px" aria-hidden="true">${inner}</span>`;
}
const button = (act, text, cls = '', extra = '') => `<button type="button" class="btn ${cls}" data-act="${act}" ${extra}>${text}</button>`;
const seg = (act, value, options) => `<div class="seg" role="group">${options.map(([v, name]) => `<button type="button" class="${String(v) === String(value) ? 'active' : ''}" aria-pressed="${String(v) === String(value)}" data-act="${act}" data-v="${v}">${name}</button>`).join('')}</div>`;
const section = (title, right = '') => `<div class="section-title"><h2>${title}</h2>${right}</div>`;
const closeX = `<button type="button" class="close-x" data-act="close" aria-label="关闭">${icon('x', 18, 2)}</button>`;
const setRow = (act, ico, name, desc, right = icon('right', 16), extra = '') =>
  `<button type="button" class="set-row" data-act="${act}" ${extra}><span class="set-ico">${icon(ico, 20)}</span><span class="set-main"><span class="set-name">${name}</span>${desc ? `<span class="set-desc">${desc}</span>` : ''}</span>${right}</button>`;

const TABS = [['home', '概览', 'home'], ['calendar', '日历', 'calendar'], ['subs', '订阅', 'list'], ['settings', '设置', 'sliders']];
function renderShell() {
  const tabs = TABS.map(([id, name, ico]) => `<button type="button" class="tab${id === ui.tab ? ' active' : ''}" data-act="tab" data-v="${id}"${id === ui.tab ? ' aria-current="page"' : ''}>${icon(ico, 23)}<span>${name}</span></button>`);
  tabs.splice(2, 0, `<button type="button" class="fab" data-act="add" aria-label="添加订阅">${icon('plus', 24, 2.2)}</button>`);
  $('#tabbar').innerHTML = tabs.join('');
  for (const [id] of TABS) $(`#view-${id}`).classList.toggle('active', id === ui.tab);
}
const render = () => ({ home: renderHome, calendar: renderCalendar, subs: renderSubs, settings: renderSettings })[ui.tab]();

function chargeRow(i, right) {
  const s = i.sub, days = i.day - today();
  const how = [i.plan || s.plan, s.account].filter(Boolean).join(' · ');
  return `<button type="button" class="item" data-act="open" data-id="${s.id}">${logo(s.vendor, s.name)}
    <span class="item-main"><span class="item-title">${esc(s.name)}</span><span class="item-sub">${esc(how || cycleName(s.unit, s.every))}</span></span>
    <span class="item-side"><span class="item-amount">${money(i.amount, i.currency)}</span><span class="item-sub${i.state === 'due' && days >= 0 && days <= 3 ? ' soon' : ''}">${right ?? `${md(i.day)} · ${s.trial_end && parse(s.trial_end) === i.day ? '试用到期' : relDay(days)}`}</span></span></button>`;
}

// ── 概览 ────────────────────────────────────────────────
function scanning() {
  const boxes = S.mailboxes.filter((b) => b.progress);
  if (!boxes.length) return '';
  const done = boxes.reduce((a, b) => a + b.progress.done, 0), all = boxes.reduce((a, b) => a + b.progress.total, 0);
  return `<div class="card pad scan" role="status"><div class="spinner"></div><div><strong>正在翻找邮箱里的收据</strong><p>${all ? `${Math.min(99, Math.round(done / all * 100))}%，` : ''}首次扫描近 14 个月，可以先离开</p></div></div>`;
}
function renderHome() {
  const t = today(), p = parts(t);
  const month = monthItems(p.y, p.m);
  const paid = month.filter((i) => i.state !== 'due'), due = month.filter((i) => i.state === 'due');
  const a = total(paid), b = total(due), all = a.sum + b.sum;
  const upcoming = items(t - 5, t + 366).filter((i) => i.state === 'due');
  const near = upcoming.filter((i) => i.day <= t + 31), shown = ui.allUpcoming ? upcoming.slice(0, 60) : near.length ? near : upcoming.slice(0, 5);
  const yearly = total(live().map((s) => ({ amount: perMonth(s) * 12, currency: s.currency })));
  const fresh = S.subs.filter((s) => s.fresh && s.status === 'active');

  $('#view-home').innerHTML = `
    <header class="page-head"><h1>概览</h1>${S.mailboxes.length ? `<button type="button" class="icon-btn" data-act="scan" aria-label="重新扫描邮箱">${icon('refresh', 19)}</button>` : ''}</header>
    ${scanning()}
    ${S.subs.length ? `<div class="card pad summary">
      <p class="label">${p.m}月还要付</p>
      <p class="big">${money(b.sum, base())}</p>
      <div class="meter" role="img" aria-label="本月已付 ${all ? Math.round(a.sum / all * 100) : 0}%"><span style="width:${all ? a.sum / all * 100 : 0}%"></span></div>
      <p class="muted">${a.sum ? `已付 ${money(a.sum, base())}，` : ''}${due.length ? `还有 ${due.length} 笔` : '本月已经付完'}${[a.rest, b.rest].filter(Boolean).map((x) => `，${x}`).join('')}</p>
      <div class="pair"><div><p class="label">每月平均</p><p>${money(yearly.sum / 12, base())}</p></div><div><p class="label">全年大约</p><p>${money(yearly.sum, base(), true)}</p></div></div>
    </div>` : welcome()}
    ${S.notices.map((n) => `<div class="card notice ${n.kind}"><button type="button" class="notice-main" data-act="${n.sub_id ? 'open' : 'tab'}" data-id="${n.sub_id ?? ''}" data-v="settings"><strong>${esc(n.title)}</strong><span>${esc(n.body)}</span></button>
      <button type="button" class="notice-x" data-act="dismiss" data-id="${n.id}" aria-label="知道了">${icon('x', 16, 2)}</button></div>`).join('')}
    ${fresh.length ? `<div class="card pad fresh"><div class="fresh-logos">${fresh.slice(0, 6).map((s) => logo(s.vendor, s.name, 34)).join('')}</div>
      <p><strong>自动识别到 ${fresh.length} 个订阅</strong></p><p class="muted">${esc(fresh.slice(0, 4).map((s) => s.name).join('、'))}${fresh.length > 4 ? '等' : ''}。不对的可以点进去修改或删除。</p>
      <div class="row-btns">${button('fresh-view', '查看')}${button('fresh-ok', '没问题', 'btn-primary')}</div></div>` : ''}
    ${suggestionList()}
    ${shown.length ? `${section('接下来', upcoming.length > shown.length || ui.allUpcoming ? `<button type="button" class="link" data-act="more-upcoming">${ui.allUpcoming ? '收起' : '看一整年'}</button>` : '')}<div class="card list">${shown.map((i) => chargeRow(i)).join('')}</div>` : ''}
    ${S.subs.length && S.ratesDate && S.subs.some((s) => s.currency !== base()) ? `<p class="note">外币按欧洲央行 ${md(parse(S.ratesDate))} 汇率折算，实际扣款以银行为准。</p>` : ''}`;
}
const welcome = () => `<div class="card pad welcome"><h2>先找出你的订阅</h2><p class="muted">连接收账单的邮箱，Claude、ChatGPT、Apple、Netflix 这些收据会自动变成订阅，以后也会自己更新。</p>
  ${button('mail-add', `${icon('mail', 18)}连接邮箱`, 'btn-primary btn-lg btn-block')}
  <div class="row-btns">${button('import', '导入账单')}${button('add', '手动添加')}</div></div>`;
const suggestionList = () => !S.suggestions.length ? '' : `${section('可能是订阅')}<div class="card list">${S.suggestions.map((g) => `<div class="item suggest">${logo(g.vendor, g.name)}
  <span class="item-main"><span class="item-title">${esc(g.name)}</span><span class="item-sub">${money(g.amount, g.currency)} · ${g.count > 1 ? `扣过 ${g.count} 次` : `${md(parse(g.date))}扣过`} · ${cycleName(g.unit, g.every)}</span></span>
  <button type="button" class="btn btn-sm" data-act="ignore" data-key="${esc(g.key)}">不是</button><button type="button" class="btn btn-sm btn-primary" data-act="accept" data-key="${esc(g.key)}">添加</button></div>`).join('')}</div>`;

// ── 日历 ────────────────────────────────────────────────
function renderCalendar() {
  if (!ui.y) { const p = parts(today()); Object.assign(ui, { y: p.y, m: p.m, day: null }); }
  const { y, m } = ui, first = make(y, m, 1), list = monthItems(y, m), t = today();
  const lead = (parts(first).w + 6) % 7, byDay = Map.groupBy ? Map.groupBy(list, (i) => i.day) : list.reduce((map, i) => map.set(i.day, [...(map.get(i.day) || []), i]), new Map());
  const cells = Array.from({ length: lead }, () => '<span></span>');
  for (let d = first; d < first + monthDays(y, m); d++) {
    const on = byDay.get(d) || [];
    cells.push(`<button type="button" class="day${d === t ? ' today' : ''}${d === ui.day ? ' sel' : ''}" data-act="day" data-v="${d}" aria-label="${md(d)}${on.length ? `，${on.length} 笔扣费` : ''}" aria-pressed="${d === ui.day}">
      <span class="num">${parts(d).d}</span><span class="dots">${on.slice(0, on.length > 2 ? 1 : 2).map((i) => logo(i.sub.vendor, i.sub.name, 20)).join('')}${on.length > 2 ? `<i>+${on.length - 1}</i>` : ''}</span></button>`);
  }
  const sum = total(list), picked = ui.day === null ? list : byDay.get(ui.day) || [];
  const state = (i) => ({ paid: '已扣费', estimate: '按预计记账', due: i.day < t ? '等待收据' : relDay(i.day - t) })[i.state];
  $('#view-calendar').innerHTML = `
    <header class="page-head"><h1>${y === parts(t).y ? '' : `${y}年`}${m}月</h1><div class="nav-btns">
      ${y === parts(t).y && m === parts(t).m ? '' : button('month', '本月', 'btn-sm', 'data-v="0"')}
      <button type="button" class="icon-btn" data-act="month" data-v="-1" aria-label="上个月">${icon('left', 20, 2)}</button><button type="button" class="icon-btn" data-act="month" data-v="1" aria-label="下个月">${icon('right', 20, 2)}</button></div></header>
    <p class="cal-sum">${list.length ? `${list.length} 笔，共 ${money(sum.sum, base())}${sum.rest ? `，${sum.rest}` : ''}` : '这个月没有扣费'}</p>
    <div class="card cal"><div class="cal-grid cal-week">${[...'一二三四五六日'].map((w) => `<span>${w}</span>`).join('')}</div><div class="cal-grid">${cells.join('')}</div></div>
    ${section(ui.day === null ? '全部扣费' : mdw(ui.day), ui.day === null ? '' : '<button type="button" class="link" data-act="day" data-v="all">看整月</button>')}
    ${picked.length ? `<div class="card list">${picked.map((i) => chargeRow(i, `${ui.day === null ? `${md(i.day)} · ` : ''}${state(i)}`)).join('')}</div>` : `<div class="empty">${ui.day === null ? '没有扣费' : '这天没有扣费'}</div>`}`;
}

// ── 订阅 ────────────────────────────────────────────────
function renderSubs() {
  const active = live(), stopped = S.subs.filter((s) => s.status !== 'active');
  const cost = (s) => conv(perMonth(s), s.currency) ?? 0;
  const cats = Object.entries(catalog.categories).filter(([id]) => active.some((s) => s.category === id));
  if (ui.cat !== 'all' && !cats.some(([id]) => id === ui.cat)) ui.cat = 'all';
  const shown = active.filter((s) => ui.cat === 'all' || s.category === ui.cat).sort((a, b) => cost(b) - cost(a));
  const row = (s) => {
    const next = nextCharge(s), when = s.status === 'active' ? next === null ? '' : `${ymd(next)}${s.trial_end ? '试用到期' : ''}` : parse(s.ends) > today() ? `可用到 ${md(parse(s.ends))}` : `${ymd(parse(s.ends))}停止`;
    return `<button type="button" class="item" data-act="open" data-id="${s.id}">${logo(s.vendor, s.name)}<span class="item-main"><span class="item-title">${esc(s.name)}</span><span class="item-sub">${esc([s.plan, s.account].filter(Boolean).join(' · ') || cycleName(s.unit, s.every))}</span></span>
      <span class="item-side"><span class="item-amount">${money(s.amount, s.currency)}<small>/${cycleName(s.unit, s.every).replace('每', '').trim()}</small></span><span class="item-sub">${when}</span></span></button>`;
  };
  $('#view-subs').innerHTML = `<header class="page-head"><h1>订阅</h1></header>
    ${seg('seg', ui.seg, [['list', `在用 ${active.length}`], ['stats', '花费统计']])}
    ${ui.seg === 'stats' ? stats(active, cost) : `
      ${cats.length > 1 ? `<div class="chips scroll">${[['all', '全部'], ...cats].map(([id, name]) => `<button type="button" class="chip${ui.cat === id ? ' active' : ''}" aria-pressed="${ui.cat === id}" data-act="cat" data-v="${id}">${name}</button>`).join('')}</div>` : '<div class="gap"></div>'}
      ${shown.length ? `<div class="card list">${shown.map(row).join('')}</div>` : `<div class="empty">还没有在用的订阅</div>`}
      ${stopped.length ? `${section(`已停止 ${stopped.length}`, `<button type="button" class="link" data-act="stopped">${ui.stopped ? '收起' : '展开'}</button>`)}${ui.stopped ? `<div class="card list off">${stopped.map(row).join('')}</div>` : ''}` : ''}`}`;
}
function stats(active, cost) {
  const p = parts(today()), months = Array.from({ length: 12 }, (_, i) => { const n = p.y * 12 + p.m - 1 - 11 + i; return { y: Math.floor(n / 12), m: n % 12 + 1 }; });
  for (const x of months) { const list = monthItems(x.y, x.m); x.paid = total(list.filter((i) => i.state !== 'due')).sum; x.due = total(list.filter((i) => i.state === 'due')).sum; }
  const max = Math.max(...months.map((x) => x.paid + x.due), 1), pick = months[ui.bar ?? 11], H = 132;
  const cats = Object.entries(catalog.categories).map(([id, name]) => ({ name, sum: active.filter((s) => s.category === id).reduce((a, s) => a + cost(s), 0), n: active.filter((s) => s.category === id).length })).filter((c) => c.n).sort((a, b) => b.sum - a.sum);
  const top = Math.max(...cats.map((c) => c.sum), 1), all = cats.reduce((a, c) => a + c.sum, 0);
  const year = months.reduce((a, x) => a + x.paid, 0);
  return `<div class="gap"></div><div class="card pad">
      <p class="label">${pick.y}年${pick.m}月</p><p class="big">${money(pick.paid + pick.due, base())}</p><p class="muted">${pick.due ? `其中 ${money(pick.due, base())} 还没扣` : '已全部扣费'}</p>
      <div class="bars" style="--h:${H}px">${months.map((x, i) => `<button type="button" class="bar${i === (ui.bar ?? 11) ? ' sel' : ''}" data-act="bar" data-v="${i}" aria-label="${x.y}年${x.m}月 ${money(x.paid + x.due, base())}">
        <span class="col">${x.due ? `<i class="due" style="height:${Math.max(3, x.due / max * H)}px"></i>` : ''}${x.paid ? `<i style="height:${Math.max(3, x.paid / max * H)}px"></i>` : ''}</span><span>${x.m}</span></button>`).join('')}</div>
      <div class="legend"><span><i></i>已扣</span><span><i class="due"></i>待扣</span><span class="legend-sum">近 12 个月 ${money(year, base(), true)}</span></div></div>
    ${cats.length ? `${section('每月花在哪里', `<span class="muted">合计 ${money(all, base())}</span>`)}<div class="card pad cats">${cats.map((c) => `<div class="cat"><span>${c.name}<small>${c.n} 个</small></span><span class="tabular">${money(c.sum, base())}<small>${all ? Math.round(c.sum / all * 100) : 0}%</small></span><div class="track"><i style="width:${Math.max(1, c.sum / top * 100)}%"></i></div></div>`).join('')}</div><p class="note">年付、季付已平摊到每个月。</p>` : ''}`;
}

// ── 设置 ────────────────────────────────────────────────
function ago(stamp) {
  const min = Math.round((Date.now() / 1000 - stamp) / 60);
  return min < 2 ? '刚刚' : min < 60 ? `${min} 分钟前` : min < 1440 ? `${Math.round(min / 60)} 小时前` : `${Math.round(min / 1440)} 天前`;
}
const pushable = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
let pushOn = false;
function renderSettings() {
  const s = S.settings, standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const select = (key, value, options) => `<select class="mini" data-change="${key}" aria-label="${key}">${options.map(([v, name]) => `<option value="${v}"${String(v) === String(value) ? ' selected' : ''}>${name}</option>`).join('')}</select>`;
  const line = (name, control, desc = '') => `<div class="set-row"><span class="set-main"><span class="set-name">${name}</span>${desc ? `<span class="set-desc">${desc}</span>` : ''}</span>${control}</div>`;
  $('#view-settings').innerHTML = `<header class="page-head"><h1>设置</h1></header>
    ${section('自动识别', S.mailboxes.length ? `<button type="button" class="link" data-act="scan">立即扫描</button>` : '')}
    <div class="card">
      ${S.mailboxes.map((b) => `<div class="set-row"><span class="set-ico">${icon('mail', 20)}</span><span class="set-main"><span class="set-name">${esc(b.email)}</span><span class="set-desc${b.error ? ' bad' : ''}">${b.progress ? '正在扫描…' : b.error ? esc(b.error) : b.scanned ? `${ago(b.scanned)}扫描过，认出 ${b.found} 封账单` : '等待扫描'}</span></span><button type="button" class="link quiet" data-act="mail-delete" data-id="${b.id}">断开</button></div>`).join('')}
      ${setRow('mail-add', 'plus', S.mailboxes.length ? '再连接一个邮箱' : '连接邮箱', S.mailboxes.length ? '' : '收据自动变成订阅，每 3 小时更新一次')}
      ${setRow('import', 'file', '导入账单文件', '支付宝、微信、PayPal、银行导出的 CSV 或 Excel')}
      ${setRow('paste', 'paste', '粘贴一段文字', '收据、扣费短信、支付通知')}
      ${setRow('phone', 'phone', '转发手机扣费通知', '银行短信一到就自动记账')}
      ${setRow('script', 'code', '用 Google 脚本同步 Gmail', '不想把授权码交给本站时用')}
    </div>
    ${section('扣费提醒')}
    <div class="card">
      ${line('手机通知', `<button type="button" class="switch${pushOn ? ' on' : ''}" role="switch" aria-checked="${pushOn}" aria-label="手机通知" data-act="push"></button>`, pushable() ? '扣费、涨价、扣款失败时通知' : 'iPhone 请先添加到主屏幕，再从桌面打开')}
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
      ${standalone ? '' : installPrompt ? setRow('install', 'phone', '安装到手机桌面', '') : '<div class="set-row"><span class="set-main"><span class="set-name">安装到手机桌面</span><span class="set-desc">在浏览器菜单里选「添加到主屏幕」</span></span></div>'}
    </div>
    <p class="note">授权码加密后存在服务器上，只用来只读查找收据。邮件原文不保存，只留下商家、金额和日期。</p>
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
  $('.sheet', w).innerHTML = `<div class="sheet-head">${logo(s.vendor, s.name, 48)}<div class="head-main"><h2>${esc(s.name)}</h2><p class="muted">${esc([s.plan, catalog.categories[s.category]].filter(Boolean).join(' · '))}</p></div>${closeX}</div>
    <div class="sheet-body">
      <div class="next"><p class="big">${money(s.amount, s.currency)}</p><p class="muted">${approx(s.amount, s.currency)}</p>
      <p class="when">${s.status === 'active' ? next === null ? '' : `<strong>${mdw(next)}</strong>${s.trial_end ? '试用到期后扣费' : '扣费'}，${relDay(next - t)}` : parse(s.ends) > t ? `已取消，可以用到 <strong>${ymd(parse(s.ends))}</strong>` : `已在 ${ymd(parse(s.ends))}停止`}</p></div>
      <dl class="facts">${rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>
      ${s.url ? `<a class="btn btn-block" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${icon('link', 17)}打开订阅管理页</a>` : ''}
      ${history.length ? `${section('扣费记录')}<div class="history">${history.slice(0, 40).map((c) => `<div><span>${ymd(parse(c.date))}</span><span class="muted">${c.source === 'estimate' ? '预计' : c.prorated ? '补差价' : ''}</span><span class="tabular">${money(c.amount, c.currency)}</span><button type="button" class="notice-x" data-act="charge-delete" data-id="${c.id}" aria-label="删除 ${c.date} 的记录">${icon('x', 14, 2)}</button></div>`).join('')}</div>` : ''}
    </div>
    <div class="sheet-foot">${button('delete', '删除', 'btn-lg btn-danger narrow')}${s.status === 'active' ? button('stop', '已取消订阅', 'btn-lg') : button('resume', '恢复订阅', 'btn-lg')}${button('edit', '编辑', 'btn-lg btn-primary')}</div>`;
}

// ── 添加与编辑 ─────────────────────────────────────────────
function openPicker() {
  const w = openSheet('picker', `${head('添加订阅')}<div class="sheet-body tall">
    <label class="search">${icon('search', 18)}<input id="pick-q" type="search" placeholder="搜索服务，或直接输入名称" autocomplete="off" enterkeyhint="done"></label>
    <div id="pick-list"></div></div>`);
  $('#pick-q', w).addEventListener('input', renderPicker);
  $('#pick-q', w).addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.value.trim()) $('#pick-list .grid button', w)?.click(); });
  renderPicker();
}
function renderPicker() {
  const w = sheetOf('picker'), q = $('#pick-q', w).value.trim().toLowerCase(), all = Object.entries(catalog.services);
  const hit = q ? all.filter(([, s]) => s.name.toLowerCase().includes(q) || s.words.some((x) => x.includes(q))) : [...POPULAR.filter((k) => catalog.services[k]).map((k) => [k, catalog.services[k]]), ...all.filter(([k]) => !POPULAR.includes(k))];
  $('#pick-list', w).innerHTML = `${q ? '' : `<div class="quick">${button('mail-add', `${icon('mail', 17)}连接邮箱自动找`)}${button('paste', `${icon('paste', 17)}粘贴收据`)}</div>`}
    <div class="grid">${hit.slice(0, 120).map(([k, s]) => `<button type="button" data-act="pick" data-v="${k}">${logo(k, s.name, 44)}<span>${esc(s.name)}</span></button>`).join('')}
    <button type="button" data-act="pick" data-name="${q ? esc($('#pick-q', w).value.trim()) : ''}"><span class="logo plain" style="--s:44px">${icon('plus', 20, 2)}</span><span>${q ? `添加「${esc($('#pick-q', w).value.trim())}」` : '其他'}</span></button></div>`;
}
let draft = null;
const CYCLES = [['month', 1], ['year', 1], ['month', 3], ['week', 1]];
function openEditor(source) {
  const next = source.id ? nextCharge(source) : null;
  draft = { vendor: '', name: '', plan: '', currency: base(), unit: 'month', every: 1, category: 'other', account: '', payment: '', note: '', url: '', trial_end: null, ...source };
  draft.shown = source.id ? iso(next ?? parse(source.anchor)) : S.today;
  draft.custom = !CYCLES.some(([u, e]) => u === draft.unit && e === draft.every);
  const plans = catalog.services[draft.vendor]?.plans ?? [], d = draft;
  const field = (name, inner, hint = '') => `<label class="field"><span class="field-label">${name}</span>${inner}${hint ? `<span class="hint">${hint}</span>` : ''}</label>`;
  const text = (key, max, placeholder = '', extra = '') => `<input class="input" name="${key}" value="${esc(d[key])}" maxlength="${max}" placeholder="${placeholder}" autocomplete="off" ${extra}>`;
  const w = openSheet('editor', `${head(d.id ? '编辑订阅' : '添加订阅')}<form class="sheet-body" id="editor-form">
    <div class="name-row">${logo(d.vendor, d.name || '新', 48)}${text('name', 40, '名称', 'required aria-label="名称"')}</div>
    ${plans.length && !d.id ? `<div class="field"><span class="field-label">套餐参考价</span><div class="chips">${plans.map((p, i) => `<button type="button" class="chip" data-act="plan" data-v="${i}">${esc(p.name)} ${money(p.amount, p.currency)}</button>`).join('')}</div></div>` : ''}
    <div class="field"><span class="field-label">每次扣多少</span><div class="two"><input class="input" name="amount" inputmode="decimal" required placeholder="0.00" value="${d.amount == null ? '' : d.amount / 100}" aria-label="金额">
      <select class="input" name="currency" aria-label="币种">${[...new Set([...Object.keys(CURRENCIES), d.currency])].map((c) => `<option value="${c}"${c === d.currency ? ' selected' : ''}>${CURRENCIES[c] ?? ''} ${c}</option>`).join('')}</select></div></div>
    <div class="field"><span class="field-label">多久扣一次</span><div id="cycle"></div></div>
    ${field('下次扣费日', `<input class="input" type="date" name="shown" required value="${d.shown}" min="2000-01-01" max="2100-12-31">`, d.id ? '' : '填最近一次扣费的日子也可以，之后的会自动推算')}
    <div class="field check"><label><input type="checkbox" name="trial" ${d.trial_end ? 'checked' : ''}>现在是免费试用，到这天才开始扣费</label></div>
    ${field('套餐', text('plan', 30, '例如 Pro、家庭版'))}
    ${field('订阅账号', text('account', 80, '用哪个邮箱或手机号开的', 'autocapitalize="none"'))}
    ${field('付款方式', text('payment', 40, '例如 招行信用卡 1234、PayPal'))}
    ${field('分类', `<select class="input" name="category">${Object.entries(catalog.categories).map(([k, n]) => `<option value="${k}"${k === d.category ? ' selected' : ''}>${n}</option>`).join('')}</select>`)}
    ${field('管理页链接', text('url', 300, 'https://', 'type="url" inputmode="url"'))}
    ${field('备注', `<textarea class="input" name="note" maxlength="500">${esc(d.note)}</textarea>`)}
  </form><div class="sheet-foot">${button('close', '取消', 'btn-lg')}<button type="submit" form="editor-form" class="btn btn-lg btn-primary">保存</button></div>`);
  renderCycle();
  $('#editor-form', w).addEventListener('submit', saveEditor);
}
function renderCycle() {
  const d = draft, w = sheetOf('editor');
  $('#cycle', w).innerHTML = seg('cycle', d.custom ? 'custom' : `${d.unit}-${d.every}`, [['month-1', '每月'], ['year-1', '每年'], ['month-3', '每季'], ['week-1', '每周'], ['custom', '其他']])
    + (d.custom ? `<div class="two custom-cycle"><input class="input" name="every" type="number" inputmode="numeric" min="1" max="60" value="${d.every}" aria-label="间隔"><select class="input" name="unit" aria-label="单位">${[['day', '天'], ['week', '周'], ['month', '个月'], ['year', '年']].map(([v, n]) => `<option value="${v}"${v === d.unit ? ' selected' : ''}>${n}一次</option>`).join('')}</select></div>` : '');
}
async function saveEditor(e) {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target)), d = draft, amount = toMinor(f.amount);
  if (amount === null) { e.target.elements.amount.focus(); return toast('请填写正确的金额，例如 20 或 9.99', 'error'); }
  const unit = d.custom ? f.unit : d.unit, every = d.custom ? Number(f.every) : d.every;
  // 没改日期和周期就沿用原来的锚点，“每月 31 日”这类规律才不会丢
  const same = d.id && f.shown === d.shown && unit === d.unit && every === d.every;
  const body = { id: d.id, vendor: d.vendor, name: f.name.trim(), plan: f.plan, amount, currency: f.currency, unit, every, anchor: same ? d.anchor : f.shown, trial_end: f.trial ? f.shown : null, account: f.account, payment: f.payment, category: f.category, note: f.note, url: f.url.trim() };
  if (d.vendor && !d.id && catalog.services[d.vendor]?.name !== body.name && !body.name.includes(catalog.services[d.vendor]?.name.split(' ')[0])) body.vendor = '';
  await busy(e.submitter, async () => {
    await post('subs/save', body);
    await closeSheets(d.id ? 1 : sheets.length);
    refresh();
    toast(d.id ? '已保存' : `已添加 ${body.name}`);
  });
}

// ── 自动识别 ─────────────────────────────────────────────
const MAILS = {
  gmail: ['Gmail', 'imap.gmail.com', '应用专用密码', `<li>先为 Google 账号打开<a href="https://myaccount.google.com/signinoptions/two-step-verification" target="_blank" rel="noopener noreferrer">两步验证</a></li><li>打开<a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener noreferrer">应用专用密码</a>，名称随意填，点创建</li><li>把得到的 16 位密码粘贴到下面</li>`],
  qq: ['QQ 邮箱', 'imap.qq.com', '授权码', '<li>电脑打开 <a href="https://mail.qq.com" target="_blank" rel="noopener noreferrer">mail.qq.com</a>，进入设置里的「账号」</li><li>开启 IMAP/SMTP 服务，按提示发短信</li><li>把生成的授权码粘贴到下面</li>'],
  netease: ['163 / 126', 'imap.163.com', '授权码', '<li>电脑打开网易邮箱，进入「设置 → POP3/SMTP/IMAP」</li><li>开启 IMAP/SMTP 服务，按提示验证</li><li>把授权密码粘贴到下面</li>'],
  icloud: ['iCloud', 'imap.mail.me.com', 'App 专用密码', '<li>打开<a href="https://account.apple.com/account/manage" target="_blank" rel="noopener noreferrer">Apple 账户</a>，进入「App 专用密码」</li><li>生成一个密码，粘贴到下面</li>'],
  other: ['其他', '', '授权码', '<li>在邮箱设置里开启 IMAP</li><li>生成授权码或应用专用密码，粘贴到下面</li>'],
};
const HOSTS = [['imap.gmail.com', 'Google Workspace'], ['imap.exmail.qq.com', '腾讯企业邮箱'], ['imap.qiye.aliyun.com', '阿里企业邮箱'], ['imap.aliyun.com', '阿里云邮箱'], ['imap.sina.com', '新浪邮箱'], ['imap.mail.yahoo.com', 'Yahoo'], ['imapmail.libero.it', 'Libero'], ['imap.gmx.com', 'GMX'], ['imap.fastmail.com', 'Fastmail'], ['imap.zoho.com', 'Zoho'], ['imap.zoho.eu', 'Zoho EU']];
let mailKind = 'gmail';
function openMail() {
  mailKind = 'gmail';
  const w = openSheet('mail', `${head('连接邮箱')}<form class="sheet-body" id="mail-form"><div id="mail-kind"></div>
    <label class="field"><span class="field-label">邮箱地址</span><input class="input" name="email" type="email" inputmode="email" autocomplete="off" autocapitalize="none" required placeholder="收账单的那个邮箱"></label>
    <label class="field"><span class="field-label" id="mail-secret"></span><input class="input" name="secret" type="password" autocomplete="new-password" required placeholder="不是邮箱的登录密码"></label>
    <div id="mail-host"></div>
    <p class="hint">只读取像收据的邮件，不会发送、删除或标记任何邮件。随时可以断开，也可以在邮箱那边撤销授权码。</p></form>
    <div class="sheet-foot">${button('close', '取消', 'btn-lg')}<button type="submit" form="mail-form" class="btn btn-lg btn-primary">连接并扫描</button></div>`);
  renderMailKind();
  $('#mail-form', w).addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    await busy(e.submitter, async () => {
      await post('mailbox/add', { email: f.get('email'), password: f.get('secret'), host: f.get('host') || MAILS[mailKind][1] });
      await closeSheets(sheets.length);
      ui.tab = 'home';
      refresh();
      toast('已连接，正在查找收据');
    }, '正在连接…');
  });
}
function renderMailKind() {
  const [, , secret, steps] = MAILS[mailKind];
  $('#mail-kind').innerHTML = `<div class="chips">${Object.entries(MAILS).map(([k, m]) => `<button type="button" class="chip${k === mailKind ? ' active' : ''}" aria-pressed="${k === mailKind}" data-act="mail-kind" data-v="${k}">${m[0]}</button>`).join('')}</div><ol class="steps">${steps}</ol>`;
  $('#mail-secret').textContent = secret;
  $('#mail-host').innerHTML = mailKind === 'other' ? `<label class="field"><span class="field-label">服务商</span><select class="input" name="host">${HOSTS.map(([v, n]) => `<option value="${v}">${n}</option>`).join('')}</select></label><p class="hint">Outlook、Hotmail 已停用授权码登录，可以设置自动转发到 Gmail 或 QQ 邮箱后再连接。</p>` : '';
}
function openPaste(text = '') {
  openSheet('paste', `${head('粘贴收据或扣费通知')}<div class="sheet-body"><textarea class="input" id="paste-text" rows="8" placeholder="例如：【招商银行】您尾号 1234 的信用卡 12月5日消费 148.00 元，商户 ANTHROPIC">${esc(text)}</textarea><p class="hint">邮件收据整封复制进来效果最好，会识别出套餐、周期和下次扣费日。</p></div>
    <div class="sheet-foot">${button('close', '取消', 'btn-lg')}${button('paste-go', '识别', 'btn-lg btn-primary')}</div>`);
}
function found(r) {
  if (r.restored !== undefined) return toast(r.restored ? `已恢复 ${r.restored} 个订阅` : '备份里的订阅都已存在');
  if (r.names.length) toast(`认出了 ${r.names.slice(0, 3).join('、')}${r.names.length > 3 ? ` 等 ${r.names.length} 个订阅` : ''}`);
  else if (S.suggestions.length && r.recognized) toast('找到可能的订阅，请在概览里确认');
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
const scriptText = () => `// 订阅管家：把 Gmail 里的收据同步过去，只读，不会改动邮件
const URL_ = '${ingestURL()}';
const KEY = '${S.ingestToken}';

function sync() {
  const store = PropertiesService.getScriptProperties();
  const range = store.getProperty('done') ? '4d' : '430d';
  const words = 'receipt invoice payment renew subscription billing 收据 发票 账单 扣费 扣款 续费 订阅 会员 ricevuta fattura pagamento abbonamento';
  const query = 'newer_than:' + range + ' {' + words.split(' ').map(w => 'subject:' + w).join(' ') + '}';
  const since = Date.now() - parseInt(range) * 86400000, mails = [];
  for (let i = 0; i < 1500; i += 100) {
    const threads = GmailApp.search(query, i, 100);
    if (!threads.length) break;
    GmailApp.getMessagesForThreads(threads).forEach(list => list.forEach(m => { if (m.getDate() >= since) mails.push(m); }));
  }
  mails.sort((a, b) => a.getDate() - b.getDate());
  for (let i = 0; i < mails.length; i += 25) {
    const body = mails.slice(i, i + 25).map(m => ({ id: m.getId(), from: m.getFrom(), to: Session.getActiveUser().getEmail() || m.getTo(), subject: m.getSubject(), date: m.getDate().toISOString(), text: m.getPlainBody().slice(0, 20000) }));
    UrlFetchApp.fetch(URL_, { method: 'post', contentType: 'application/json', headers: { Authorization: 'Bearer ' + KEY }, payload: JSON.stringify({ mails: body }) });
  }
  store.setProperty('done', '1');
  if (!ScriptApp.getProjectTriggers().length) ScriptApp.newTrigger('sync').timeBased().everyHours(6).create();
}
`;
function openScript() {
  openSheet('script', `${head('用 Google 脚本同步')}<div class="sheet-body guide"><p>脚本在你自己的 Google 账号里运行，每 6 小时把新收据发过来，本站拿不到 Gmail 的密码。建议用电脑操作。</p>
    <ol class="steps"><li>复制下面的脚本</li><li>打开 <a href="https://script.google.com/create" target="_blank" rel="noopener noreferrer">script.google.com</a>，删掉原有内容后粘贴，保存</li><li>点「运行」，按提示授权。之后会自动定时运行</li></ol>
    ${button('copy', '复制脚本', 'btn-primary btn-block btn-lg', `data-text="${esc(scriptText())}"`)}<pre>${esc(scriptText().replace(S.ingestToken, '••••••'))}</pre></div>`);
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
    if (v === ui.tab) { if (v === 'calendar') { ui.y = 0; render(); } return $(`#view-${v}`).scrollTo({ top: 0, behavior: 'smooth' }); }
    ui.tab = v; ui.bar = null; if (v === 'calendar') ui.y = 0;
    renderShell(); render();
  },
  open: (el) => openDetail(el.dataset.id),
  add: () => openPicker(),
  pick: (el) => {
    const key = el.dataset.v, s = catalog.services[key];
    openEditor(s ? { vendor: key, name: s.name, category: s.cat, url: s.url, ...(s.plans[0] ? { currency: s.plans[0].currency } : {}) } : { name: el.dataset.name || '' });
  },
  plan: (el) => {
    const p = catalog.services[draft.vendor].plans[el.dataset.v], f = $('#editor-form').elements;
    f.amount.value = p.amount / 100; f.currency.value = p.currency; f.plan.value = p.name.replace(' 年付', '');
    Object.assign(draft, { unit: p.unit, every: 1, custom: false });
    renderCycle();
    for (const c of el.parentNode.children) c.classList.toggle('active', c === el);
  },
  cycle: (el) => {
    if (el.dataset.v === 'custom') draft.custom = true;
    else { const [unit, every] = el.dataset.v.split('-'); Object.assign(draft, { unit, every: Number(every), custom: false }); }
    renderCycle();
  },
  edit: () => openEditor(sub(sheetOf('detail').dataset.id)),
  stop: () => {
    const s = sub(sheetOf('detail').dataset.id);
    confirmSheet({ title: `${esc(label(s))} 已经取消了？`, text: '这里只是停止记账和提醒，还需要在服务网站上取消才会停止扣费。', act: 'stop-go', ok: '停止记账', danger: false, extra: `<label class="field"><span class="field-label">可以用到哪天</span><input class="input" type="date" id="stop-date" value="${iso(nextCharge(s) ?? today())}"></label>` });
  },
  'stop-go': (el) => busy(el, () => settle('subs/stop', { id: sheetOf('detail').dataset.id, ends: $('#stop-date').value }, '已停止', 1)),
  resume: (el) => busy(el, act('subs/resume', { id: sheetOf('detail').dataset.id }, '已恢复')),
  delete: () => { const s = sub(sheetOf('detail').dataset.id); confirmSheet({ title: `删除 ${esc(label(s))}？`, text: `扣费记录会一起删除，无法恢复。${s.source !== 'manual' || S.mailboxes.length ? '以后也不会再自动识别它，需要时可以手动添加回来。' : ''}`, act: 'delete-go', ok: '删除' }); },
  'delete-go': (el) => busy(el, async () => { const id = sheetOf('detail').dataset.id; await post('subs/delete', { id }); await closeSheets(2); refresh(); toast('已删除'); }),
  'charge-delete': (el) => busy(el, act('charges/delete', { id: Number(el.dataset.id) }, '已删除这笔记录')),
  dismiss: (el) => busy(el, act('notices/dismiss', { id: Number(el.dataset.id) })),
  accept: (el) => busy(el, act('suggest/accept', { key: el.dataset.key }, '已添加')),
  ignore: (el) => busy(el, act('suggest/ignore', { key: el.dataset.key }, '以后不再提示')),
  'fresh-ok': (el) => busy(el, act('subs/seen')),
  'fresh-view': () => { ui.tab = 'subs'; ui.seg = 'list'; renderShell(); render(); },
  'more-upcoming': () => { ui.allUpcoming = !ui.allUpcoming; render(); },
  month: (el) => { const v = Number(el.dataset.v); ui.day = null; if (!v) ui.y = 0; else { const n = ui.y * 12 + ui.m - 1 + v; ui.y = Math.floor(n / 12); ui.m = n % 12 + 1; } render(); },
  day: (el) => { const v = el.dataset.v === 'all' ? null : Number(el.dataset.v); ui.day = v === ui.day ? null : v; render(); },
  seg: (el) => { ui.seg = el.dataset.v; render(); }, cat: (el) => { ui.cat = el.dataset.v; const x = $('.chips.scroll').scrollLeft; render(); $('.chips.scroll').scrollLeft = x; },
  bar: (el) => { ui.bar = Number(el.dataset.v); render(); }, stopped: () => { ui.stopped = !ui.stopped; render(); },
  scan: (el) => busy(el, async () => { await post('mailbox/scan'); refresh(); toast('正在扫描邮箱'); }),
  'mail-add': () => openMail(), 'mail-kind': (el) => { mailKind = el.dataset.v; renderMailKind(); },
  'mail-delete': (el) => { const b = S.mailboxes.find((x) => x.id === Number(el.dataset.id)); confirmSheet({ title: '断开这个邮箱？', text: `${esc(b.email)} 的授权码会被删除，已经识别到的订阅会保留。`, act: 'mail-delete-go', ok: '断开', data: `data-id="${b.id}"` }); },
  'mail-delete-go': (el) => busy(el, () => settle('mailbox/delete', { id: Number(el.dataset.id) }, '已断开', 1)),
  import: () => $('#import-file').click(), paste: () => openPaste(), phone: openPhone, script: openScript, ics: openIcs, password: openPassword,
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
  clearTimeout(poll);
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
