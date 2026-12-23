// 有网时取最新版本并更新缓存，没网或网络太慢时用缓存。改动应用文件后把版本号加一。
const CACHE = 'sub-v2.0.0';
const ASSETS = ['./', './css/app.css', './js/app.js', './js/calc.js', './js/icons.js', './catalog.json', './manifest.webmanifest', './icons/icon-192.png', './icons/apple-touch-icon.png'];

self.addEventListener('install', (e) => e.waitUntil(caches.open(CACHE).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting())));
self.addEventListener('activate', (e) => e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE && k !== 'shared').map((k) => caches.delete(k)))).then(() => self.clients.claim())));

self.addEventListener('fetch', (e) => {
  const req = e.request, url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (req.method === 'POST' && url.pathname === '/share') { // 安卓“分享到订阅管家”
    e.respondWith((async () => {
      const form = await req.formData();
      const text = ['title', 'text', 'url'].map((k) => form.get(k)).filter(Boolean).join('\n');
      await (await caches.open('shared')).put('/shared', new Response(text));
      return Response.redirect('/', 303);
    })());
    return;
  }
  if (req.method !== 'GET' || url.pathname.startsWith('/api/') || url.pathname.startsWith('/cal/')) return;
  if (url.pathname.startsWith('/icons/brands/')) { // 品牌图标不会变，先用缓存，切换页面时不闪
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((res) => { if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(req, copy)); } return res; })));
    return;
  }
  const cached = () => caches.match(req, { ignoreSearch: true }).then((r) => r || (req.mode === 'navigate' ? caches.match('./') : undefined));
  const fresh = fetch(req.mode === 'navigate' ? url.href : req, { cache: 'no-cache' }).then((res) => {
    if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(url.pathname, copy)); }
    return res;
  });
  e.respondWith(Promise.race([fresh, new Promise((r) => setTimeout(r, 2500)).then(cached).then((r) => r || fresh)]).catch(() => cached().then((r) => r || Response.error())));
});

self.addEventListener('push', (e) => {
  const m = e.data?.json() ?? { title: '订阅管家' };
  e.waitUntil(self.registration.showNotification(m.title, { body: m.body, tag: m.tag, icon: 'icons/icon-192.png', data: m.url || '/' }));
});
self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  e.waitUntil((async () => {
    const [open] = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    if (!open) return self.clients.openWindow(e.notification.data);
    await open.focus();
    const hash = e.notification.data.split('#')[1];
    if (hash) open.postMessage({ open: `#${hash}` });
  })());
});
