self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));

// Keep authenticated requests, exports, and schedule data entirely on the network.
self.addEventListener('fetch', event => {
  const {request} = event;
  const url = new URL(request.url);
  if (request.mode !== 'navigate' || request.method !== 'GET' || url.origin !== self.location.origin || url.pathname !== '/') return;
  event.respondWith(fetch(request).catch(() => new Response(`<!doctype html>
    <html lang="id"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="color-scheme" content="light dark"><title>AcaraKu KKN · Offline</title>
    <style>
      body{margin:0;display:grid;place-items:center;min-height:100svh;background:#fbfaf6;color:#123e32;font:16px/1.6 system-ui,sans-serif}
      main{padding:24px;max-width:26rem}h1{font:600 2rem/1.1 Georgia,serif}a{color:inherit;font-weight:700}
      @media(prefers-color-scheme:dark){body{background:#0e1e1a;color:#eef5ef}}
    </style><main>
    <h1>Sambungkan ke internet</h1><p>AcaraKu KKN memerlukan koneksi untuk membuka jadwal terbaru.</p>
    <a href="/">Coba lagi</a></main></html>`, {
    status: 503,
    headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}
  })));
});
