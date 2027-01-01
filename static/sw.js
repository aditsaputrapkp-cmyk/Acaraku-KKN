self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));

// Keep authenticated requests, exports, and schedule data entirely on the network.
self.addEventListener('fetch', event => {
  const {request} = event;
  const url = new URL(request.url);
  if (request.mode !== 'navigate' || request.method !== 'GET' || url.origin !== self.location.origin || url.pathname !== '/') return;
  event.respondWith(fetch(request).catch(() => new Response(`<!doctype html>
    <html lang="id"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="color-scheme" content="dark"><title>AcaraKu KKN · Offline</title><main>
    <h1>Sambungkan ke internet</h1><p>AcaraKu KKN memerlukan koneksi untuk membuka jadwal terbaru.</p>
    <a href="/">Coba lagi</a></main></html>`, {
    status: 503,
    headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}
  })));
});
