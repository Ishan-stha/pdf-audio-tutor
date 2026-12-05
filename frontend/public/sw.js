/* Service worker: makes the app installable and lets the interface load without a network.
 *
 * - /api/* is never touched: books, page scripts and audio always come from the local server.
 * - Page loads: network first, so a new version shows up at once; the cached shell is the fallback.
 * - Built files under /assets/ have content hashes in their names, so they are cached forever.
 * - Fonts: cached after first use.
 * Only good responses are cached: a script served with the wrong type (as Windows Python once did
 * for pdf.js's .mjs worker) would otherwise be stuck in the cache for good.
 * Bump VERSION to drop old caches.
 */
const VERSION = 'v2';
const SHELL = `shell-${VERSION}`;
const ASSETS = `assets-${VERSION}`;
const PRECACHE = ['/', '/manifest.webmanifest', '/favicon.svg', '/icons/icon-192.png', '/icons/icon-512.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(SHELL).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== SHELL && k !== ASSETS).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

function cacheable(request, res) {
  if (res.type === 'opaque') return true; // cross-origin fonts: status is hidden, but fine to keep
  if (!res.ok) return false;
  if (/\.m?js$/.test(new URL(request.url).pathname)) {
    return /javascript/.test(res.headers.get('content-type') || '');
  }
  return true;
}

async function cacheFirst(request) {
  const hit = await caches.match(request);
  if (hit) return hit;
  const res = await fetch(request);
  if (cacheable(request, res)) (await caches.open(ASSETS)).put(request, res.clone());
  return res;
}

async function networkFirst(request) {
  try {
    const res = await fetch(request);
    if (res.ok) (await caches.open(SHELL)).put('/', res.clone());
    return res;
  } catch {
    return (await caches.match('/')) || Response.error();
  }
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin === self.location.origin) {
    if (url.pathname.startsWith('/api/')) return;
    if (request.mode === 'navigate') return event.respondWith(networkFirst(request));
    if (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/icons/')) {
      return event.respondWith(cacheFirst(request));
    }
    return;
  }
  if (url.hostname === 'fonts.googleapis.com' || url.hostname === 'fonts.gstatic.com') {
    event.respondWith(cacheFirst(request));
  }
});
