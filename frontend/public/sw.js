// Minimal service worker: caches the app shell so the PWA installs and opens offline.
// It never caches /api/* (budgets, requests and sign-in must always be live).
const CACHE = 'spyglass-shell-v2';
const SHELL = ['/', '/manifest.webmanifest', '/icons/icon-192.png', '/icons/icon-512.png'];

function shouldCache(request) {
  if (request.method !== 'GET') return false;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return false;
  if (url.pathname === '/api' || url.pathname.startsWith('/api/')) return false;
  return true;
}

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

// Only Vite's build output under /assets/ has content-hashed names, so only it may be served from
// cache without asking the network. Everything else (manifest, icons, other files) can change in a release.
function isHashedAsset(request) {
  return new URL(request.url).pathname.startsWith('/assets/');
}

// Stores a copy of a good response under `key` in the background. A cache failure (for example
// quota exceeded) is ignored: it must never affect the response or become an unhandled rejection.
function storeCopy(key, res) {
  if (!res.ok) return;
  const copy = res.clone();
  caches
    .open(CACHE)
    .then((c) => c.put(key, copy))
    .catch(() => {});
}

// Network first, refresh the cached copy under `key`; fall back to the cache when offline.
// With nothing cached, rethrow so the browser shows its normal network error
// (respondWith(undefined) would throw a confusing error instead).
function networkFirst(request, key) {
  return fetch(request)
    .then((res) => {
      storeCopy(key, res);
      return res;
    })
    .catch((err) =>
      caches.match(key).then((hit) => {
        if (hit) return hit;
        throw err;
      }),
    );
}

// TV sticks are slow to start, so TV mode opens from the cached shell and refreshes it for next time (a
// release shows one launch later). Phones keep network first.
function isTvLaunch(url) {
  return /\bAFT/.test(self.navigator?.userAgent ?? '') || new URL(url).searchParams.get('tv') === '1';
}

// A cached shell is only good with every file it names still cached: an old one may be gone from the server.
async function cachedShell() {
  const hit = await caches.match('/');
  if (!hit) return null;
  const files = (await hit.clone().text()).match(/\/assets\/[^"'\s>]+/g) ?? [];
  const found = await Promise.all(files.map((file) => caches.match(file)));
  return found.every(Boolean) ? hit : null;
}

function shellFirst(event) {
  const fresh = () => networkFirst(event.request, '/');
  const cached = cachedShell().catch(() => null);
  // Refresh in the background; offline, the cached shell stays.
  event.waitUntil(cached.then((hit) => hit && fresh()).catch(() => {}));
  return cached.then((hit) => hit ?? fresh());
}

// Web Push: the server sends {title, body, url}. Shown as plain text; the url is a page of this app.
self.addEventListener('push', (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    // Not JSON: fall back to the defaults below.
  }
  const title = typeof data.title === 'string' && data.title ? data.title : 'Spyglass';
  event.waitUntil(
    self.registration.showNotification(title, {
      body: typeof data.body === 'string' ? data.body : '',
      icon: '/icons/icon-192.png',
      badge: '/icons/icon-192.png',
      data: { url: typeof data.url === 'string' ? data.url : '/' },
    }),
  );
});

// Tapping a notification focuses an open window of the app (on that page), or opens one.
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || '/', self.location.origin);
  if (target.origin !== self.location.origin) return;
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((wins) => {
      const win = wins.find((w) => new URL(w.url).origin === self.location.origin);
      if (win) return win.navigate(target.href).then((w) => (w || win).focus());
      return self.clients.openWindow(target.href);
    }),
  );
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (!shouldCache(request)) return; // Browser handles it normally, no cache involved.

  if (request.mode === 'navigate') {
    // Every page is the same single-page shell, cached under '/'.
    event.respondWith(isTvLaunch(request.url) ? shellFirst(event) : networkFirst(request, '/'));
    return;
  }

  if (!isHashedAsset(request)) {
    event.respondWith(networkFirst(request, request));
    return;
  }

  // Hashed assets never change under the same name: cache first, fill the cache on first use.
  event.respondWith(
    caches.match(request).then(
      (hit) =>
        hit ||
        fetch(request).then((res) => {
          // A file of an older release is gone: forget the shell, so the next load asks the network.
          if (res.status === 404) caches.open(CACHE).then((c) => c.delete('/')).catch(() => {});
          storeCopy(request, res);
          return res;
        }),
    ),
  );
});
