// Runs public/sw.js in a sandbox with fake service-worker globals (node --test, no extra deps).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const ORIGIN = 'https://locker.example';
const source = readFileSync(new URL('../public/sw.js', import.meta.url), 'utf8');

// By default the cache and network fakes fail the test when touched. Pass `match` and `put` to
// allow cache use, and `offline: true` to make fetch reject. `calls` records the order of events.
function load({ match, put, offline = false } = {}) {
  const listeners = {};
  const calls = [];
  const cache = {
    put: put ?? (() => assert.fail('cache.put must not be called')),
    addAll: async () => {},
  };
  const fetched = [];
  const ctx = {
    URL,
    Promise,
    self: {
      location: { origin: ORIGIN },
      addEventListener: (type, fn) => (listeners[type] = fn),
      skipWaiting: async () => {},
      clients: { claim: async () => {} },
    },
    caches: {
      open: async () => cache,
      match: async (key) => {
        calls.push('cache');
        if (!match) assert.fail('caches.match must not be called');
        return match(key);
      },
      keys: async () => [],
    },
    fetch: async (r) => {
      calls.push('network');
      fetched.push(r);
      if (offline) throw new TypeError('offline');
      return { ok: true, from: 'network', clone: () => ({ from: 'network' }) };
    },
  };
  vm.runInNewContext(source, ctx);
  return { ctx, listeners, fetched, calls };
}

// Dispatches a fetch event and returns the response the worker answered with.
async function respond(listeners, request) {
  let answer;
  listeners.fetch({ request, respondWith: (p) => (answer = p) });
  assert.ok(answer, `${request.url} should be answered by the worker`);
  return answer;
}

const settle = () => new Promise((r) => setImmediate(r));

const req = (path, init = {}) => ({ url: ORIGIN + path, method: 'GET', mode: 'cors', ...init });

test('never caches /api responses', () => {
  const { ctx, listeners } = load();
  for (const path of ['/api/me', '/api/login', '/api/health?x=1', '/api']) {
    for (const mode of ['cors', 'navigate']) {
      assert.equal(ctx.shouldCache(req(path, { mode })), false, path);
      let responded = false;
      listeners.fetch({ request: req(path, { mode }), respondWith: () => (responded = true) });
      assert.equal(responded, false, `${path} must go straight to the network`);
    }
  }
});

test('never caches non-GET or cross-origin requests', () => {
  const { ctx } = load();
  assert.equal(ctx.shouldCache(req('/', { method: 'POST' })), false);
  assert.equal(ctx.shouldCache({ url: 'https://elsewhere.example/a.js', method: 'GET' }), false);
});

test('caches the app shell and assets', () => {
  const { ctx } = load();
  assert.equal(ctx.shouldCache(req('/')), true);
  assert.equal(ctx.shouldCache(req('/assets/index-abc123.js')), true);
  assert.equal(ctx.shouldCache(req('/apidocs.html')), true);
});

test('hashed /assets/ files are served from the cache without the network', async () => {
  const { listeners, calls } = load({ match: async () => ({ from: 'cache' }) });
  const res = await respond(listeners, req('/assets/index-abc123.js'));
  assert.equal(res.from, 'cache');
  assert.deepEqual(calls, ['cache']);
});

test('manifest, icons and other files go to the network first and refresh the cache', async () => {
  for (const path of ['/manifest.webmanifest', '/icons/icon-192.png', '/docs']) {
    const stored = [];
    const { listeners, calls } = load({ put: async (key) => stored.push(key) });
    const request = req(path);
    const res = await respond(listeners, request);
    await settle();
    assert.equal(res.from, 'network', path);
    assert.deepEqual(calls, ['network'], `${path} must not be answered from cache while online`);
    assert.deepEqual(stored, [request], `${path} cached copy is refreshed`);
  }
});

test('manifest and icons fall back to the cache when offline', async () => {
  const { listeners, calls } = load({ offline: true, match: async () => ({ from: 'cache' }) });
  const res = await respond(listeners, req('/manifest.webmanifest'));
  assert.equal(res.from, 'cache');
  assert.deepEqual(calls, ['network', 'cache']);
});

test('offline with nothing cached gives the network error, not an empty answer', async () => {
  for (const mode of ['cors', 'navigate']) {
    const { listeners, calls } = load({ offline: true, match: async () => undefined });
    // respond() resolves to what the worker answered, so it rejects with the worker's error.
    await assert.rejects(respond(listeners, req('/icons/icon-192.png', { mode })), {
      name: 'TypeError',
      message: 'offline',
    });
    assert.deepEqual(calls, ['network', 'cache'], mode);
  }
});

test('a failing cache write never affects the response or goes unhandled', async () => {
  const unhandled = [];
  const onUnhandled = (reason) => unhandled.push(reason);
  process.on('unhandledRejection', onUnhandled);
  try {
    const put = async () => {
      throw new Error('quota exceeded');
    };
    // A network-first file, then a hashed asset that is not cached yet (fetched, then stored).
    for (const [path, match] of [
      ['/manifest.webmanifest', undefined],
      ['/assets/index-abc123.js', async () => undefined],
    ]) {
      const { listeners } = load({ put, match });
      const res = await respond(listeners, req(path));
      assert.equal(res.from, 'network', path);
    }
    await settle();
    assert.deepEqual(unhandled, []);
  } finally {
    process.off('unhandledRejection', onUnhandled);
  }
});

// Push: dispatches an event whose handler calls waitUntil, and waits for that promise.
async function dispatch(listeners, type, event) {
  let pending;
  listeners[type]({ ...event, waitUntil: (p) => (pending = p) });
  await pending;
}

function recordNotifications(ctx) {
  const shown = [];
  ctx.self.registration = { showNotification: async (title, options) => shown.push({ title, options }) };
  return shown;
}

test('a push shows its title, body and page as a notification', async () => {
  const { ctx, listeners } = load();
  const shown = recordNotifications(ctx);
  const payload = { title: 'Dune is ready', body: 'It is in your quarters now.', url: '/#/quarters' };
  await dispatch(listeners, 'push', { data: { json: () => payload } });
  assert.equal(shown.length, 1);
  assert.equal(shown[0].title, 'Dune is ready');
  assert.equal(shown[0].options.body, 'It is in your quarters now.');
  assert.equal(shown[0].options.data.url, '/#/quarters');
});

test('a push that is not JSON still shows a notification', async () => {
  const { ctx, listeners } = load();
  const shown = recordNotifications(ctx);
  const notJson = () => {
    throw new SyntaxError('not json');
  };
  await dispatch(listeners, 'push', { data: { json: notJson } });
  assert.equal(shown[0].title, 'Spyglass');
  assert.equal(shown[0].options.data.url, '/');
});

function clickEvent(url) {
  return { notification: { data: { url }, close: () => {} } };
}

test('tapping a notification opens its page when no window is open', async () => {
  const { ctx, listeners } = load();
  const opened = [];
  ctx.self.clients.matchAll = async () => [];
  ctx.self.clients.openWindow = async (url) => opened.push(url);
  await dispatch(listeners, 'notificationclick', clickEvent('/#/news'));
  assert.deepEqual(opened, [ORIGIN + '/#/news']);
});

test('tapping a notification reuses an open window', async () => {
  const { ctx, listeners } = load();
  const visits = [];
  let focused = false;
  const win = {
    url: ORIGIN + '/#/search',
    navigate: async (url) => {
      visits.push(url);
      return win;
    },
    focus: async () => (focused = true),
  };
  ctx.self.clients.matchAll = async () => [win];
  ctx.self.clients.openWindow = async () => assert.fail('must reuse the open window');
  await dispatch(listeners, 'notificationclick', clickEvent('/#/help'));
  assert.deepEqual(visits, [ORIGIN + '/#/help']);
  assert.ok(focused);
});

test('a notification never opens another site', () => {
  const { ctx, listeners } = load();
  ctx.self.clients.matchAll = async () => assert.fail('must not look for windows');
  ctx.self.clients.openWindow = async () => assert.fail('must not open another site');
  let waited = false;
  listeners.notificationclick({ ...clickEvent('https://evil.example/'), waitUntil: () => (waited = true) });
  assert.equal(waited, false);
});

const shell = () => {
  const html = '<script src="/assets/index-abc.js"></script><link href="/assets/index-abc.css">';
  return { from: 'cache', clone: () => ({ text: async () => html }) };
};

async function navigate(listeners, path) {
  let answer;
  let background;
  listeners.fetch({
    request: req(path, { mode: 'navigate' }),
    respondWith: (p) => (answer = p),
    waitUntil: (p) => (background = p),
  });
  const res = await answer;
  await background;
  await settle();
  return res;
}

test('TV opens from the cached shell and refreshes it; phones still ask the network first', async () => {
  const stored = [];
  const tv = load({ match: async (key) => (key === '/' ? shell() : {}), put: async (key) => stored.push(key) });
  assert.equal((await navigate(tv.listeners, '/?tv=1')).from, 'cache');
  assert.deepEqual(stored, ['/']);

  const fire = load({ match: async (key) => (key === '/' ? shell() : {}), put: async () => {} });
  fire.ctx.self.navigator = { userAgent: 'Mozilla/5.0 (Linux; Android 9; AFTSS)' };
  assert.equal((await navigate(fire.listeners, '/')).from, 'cache');

  const phone = load({ put: async () => {} });
  assert.equal((await navigate(phone.listeners, '/')).from, 'network');
});

test('TV asks the network when a file of the cached shell is missing', async () => {
  const { listeners } = load({
    match: async (key) => (key === '/' ? shell() : key.endsWith('.js') ? {} : undefined),
    put: async () => {},
  });
  assert.equal((await navigate(listeners, '/?tv=1')).from, 'network');
});
