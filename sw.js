// Service worker: app shell works offline; /api/* is network-first with a cached fallback.
const CACHE = 'weather-v3';
const SHELL = ['/', '/static/icon-192.png', '/static/icon-512.png'];
const offlineJson = () => new Response(JSON.stringify({ error: 'Offline' }), { status: 503, headers: { 'Content-Type': 'application/json' } });

self.addEventListener('install', (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL))); self.skipWaiting(); });
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const req = e.request, url = new URL(req.url);
  const fonts = /(^|\.)fonts\.(googleapis|gstatic)\.com$/.test(url.hostname);
  if (req.method !== 'GET' || (url.origin !== location.origin && !fonts) || url.pathname.startsWith('/chart/')) return;
  const put = (res) => { if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(req, copy)); } return res; };
  if (url.pathname.startsWith('/api/')) {
    e.respondWith(fetch(req).then(put).catch(() => caches.match(req).then((m) => m || offlineJson())));
  } else if (req.mode === 'navigate') {
    e.respondWith(fetch(req).then(put).catch(() => caches.match(req).then((m) => m || caches.match('/'))));
  } else {
    e.respondWith(caches.match(req).then((m) => m || fetch(req).then(put)));
  }
});

// Web Push: show the notification even when the app is closed
self.addEventListener('push', (e) => {
  let d = {}; try { d = e.data ? e.data.json() : {}; } catch (err) {}
  e.waitUntil(self.registration.showNotification(d.title || 'Weather', { body: d.body || '', icon: '/static/icon-192.png', badge: '/static/icon-192.png', data: { url: d.url || '/' } }));
});
self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => (list.length ? list[0].focus() : self.clients.openWindow((e.notification.data && e.notification.data.url) || '/'))));
});
