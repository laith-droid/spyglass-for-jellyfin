// pollWhileVisible: at most every 30 s, and nothing at all while the page is hidden.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { pollWhileVisible, MIN_INTERVAL_MS } from '../src/lib/poller.js';

/** A fake document and clock: `advance(ms)` fires due timers in order. */
function fakeWorld(visibility = 'visible') {
  let time = 0;
  let nextId = 1;
  /** @type {Map<number, {at: number, cb: () => void}>} */
  const timers = new Map();
  /** @type {Set<() => void>} */
  const listeners = new Set();
  const doc = {
    visibilityState: visibility,
    addEventListener: (_type, cb) => listeners.add(cb),
    removeEventListener: (_type, cb) => listeners.delete(cb),
  };
  const flush = () => new Promise((r) => setImmediate(r));
  return {
    doc,
    listeners,
    timers,
    opts: {
      doc,
      now: () => time,
      setTimer: (cb, ms) => {
        const id = nextId++;
        timers.set(id, { at: time + ms, cb });
        return id;
      },
      clearTimer: (id) => timers.delete(id),
    },
    async advance(ms) {
      const end = time + ms;
      for (;;) {
        await flush();
        const due = [...timers.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at);
        if (!due.length) break;
        const [id, t] = due[0];
        timers.delete(id);
        time = t.at;
        t.cb();
      }
      time = end;
      await flush();
    },
    async setVisibility(state) {
      doc.visibilityState = state;
      for (const cb of listeners) cb();
      await flush();
    },
  };
}

test('polls at once, then every 30 seconds while visible', async () => {
  const w = fakeWorld();
  let calls = 0;
  pollWhileVisible(() => calls++, w.opts);
  await w.advance(0);
  assert.equal(calls, 1);
  await w.advance(MIN_INTERVAL_MS - 1);
  assert.equal(calls, 1);
  await w.advance(1);
  assert.equal(calls, 2);
  await w.advance(MIN_INTERVAL_MS * 3);
  assert.equal(calls, 5);
});

test('never faster than 30 seconds, even when asked', async () => {
  const w = fakeWorld();
  let calls = 0;
  pollWhileVisible(() => calls++, { ...w.opts, intervalMs: 1000 });
  await w.advance(MIN_INTERVAL_MS - 1);
  assert.equal(calls, 1);
});

test('no polling while the page is hidden', async () => {
  const w = fakeWorld();
  let calls = 0;
  pollWhileVisible(() => calls++, w.opts);
  await w.advance(0);
  await w.setVisibility('hidden');
  assert.equal(w.timers.size, 0);
  await w.advance(MIN_INTERVAL_MS * 10);
  assert.equal(calls, 1);
});

test('a page opened hidden does not poll until it is shown', async () => {
  const w = fakeWorld('hidden');
  let calls = 0;
  pollWhileVisible(() => calls++, w.opts);
  await w.advance(MIN_INTERVAL_MS * 2);
  assert.equal(calls, 0);
  await w.setVisibility('visible');
  await w.advance(0);
  assert.equal(calls, 1);
});

test('showing the page again soon after a poll waits out the interval', async () => {
  const w = fakeWorld();
  let calls = 0;
  pollWhileVisible(() => calls++, w.opts);
  await w.advance(0);
  await w.setVisibility('hidden');
  await w.advance(5000);
  await w.setVisibility('visible');
  await w.advance(0);
  assert.equal(calls, 1);
  await w.advance(MIN_INTERVAL_MS - 5000);
  assert.equal(calls, 2);
});

test('a failing poll keeps polling; stop ends it', async () => {
  const w = fakeWorld();
  let calls = 0;
  const stop = pollWhileVisible(() => {
    calls++;
    throw new Error('offline');
  }, w.opts);
  await w.advance(MIN_INTERVAL_MS);
  assert.equal(calls, 2);
  stop();
  assert.equal(w.listeners.size, 0);
  await w.advance(MIN_INTERVAL_MS * 5);
  assert.equal(calls, 2);
});
