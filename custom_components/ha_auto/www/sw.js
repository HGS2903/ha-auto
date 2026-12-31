/* HA Auto – Service Worker: App-Hülle offline verfügbar, Daten immer frisch aus HA */
const CACHE = 'ha-auto-v11';
const HUELLE = ['./', 'index.html', 'app.css', 'ha.js', 'daten.js', 'export.js', 'ui.js', 'tab-fahrten.js', 'tab-laden.js',
  'tab-verbrauch.js', 'tab-reichweite.js', 'tab-route.js', 'tab-fahrzeug.js', 'beleg.js', 'beleg.js', 'einstellungen.js', 'tarife.json', 'start.js', 'logo.svg', 'icon-192.png', 'icon-512.png', 'manifest.webmanifest'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(HUELLE)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(k => Promise.all(k.filter(n => n !== CACHE).map(n => caches.delete(n)))).then(() => self.clients.claim())); });
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || !u.pathname.startsWith('/ha_auto/')) return;
  /* zuerst Netz (immer neueste Version), sonst Cache */
  e.respondWith(fetch(e.request).then(r => { const k = r.clone(); caches.open(CACHE).then(c => c.put(e.request, k)); return r; })
    .catch(() => caches.match(e.request)));
});
