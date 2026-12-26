// searchTiming: debounce, and stale responses are ignored.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DEBOUNCE_MS, createSearchScheduler } from '../src/lib/searchTiming.js';

function fakeTimers() {
  const pending = new Map();
  let id = 0;
  return {
    setTimeout: (f) => (pending.set(++id, f), id),
    clearTimeout: (t) => pending.delete(t),
    fire: () => [...pending.entries()].forEach(([k, f]) => (pending.delete(k), f())),
    size: () => pending.size,
  };
}

function setup(search) {
  const timers = fakeTimers();
  const log = { results: [], errors: [], settled: 0 };
  const schedule = createSearchScheduler({
    search,
    onResult: (r) => log.results.push(r),
    onError: (e) => log.errors.push(e.message),
    onSettled: () => log.settled++,
    timers,
  });
  return { timers, log, schedule };
}

test('the pause is well under the 400 ms budget', () => {
  assert.ok(DEBOUNCE_MS <= 300);
});

test('a newer keystroke cancels the pending search', async () => {
  const calls = [];
  const { timers, schedule } = setup(async (t) => (calls.push(t), t));
  const cancel = schedule('mat');
  cancel();
  schedule('matrix');
  assert.equal(timers.size(), 1);
  timers.fire();
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(calls, ['matrix']);
});

test('a stale response is ignored', async () => {
  const releases = {};
  const { timers, log, schedule } = setup((t) => new Promise((r) => (releases[t] = r)));
  const cancelOld = schedule('mat');
  timers.fire();
  cancelOld();
  schedule('matrix');
  timers.fire();
  releases.mat(['old']);
  releases.matrix(['new']);
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(log.results, [['new']]);
  assert.equal(log.settled, 1);
});

test('a stale failure is ignored, a live one is reported', async () => {
  const { timers, log, schedule } = setup(async () => {
    throw new Error('down');
  });
  const cancel = schedule('a1');
  timers.fire();
  cancel();
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(log.errors, []);
  schedule('a2');
  timers.fire();
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(log.errors, ['down']);
});

test('the default timers work when called as the page does (no injected timers)', async () => {
  const seen = [];
  const schedule = createSearchScheduler({
    search: async (t) => t,
    onResult: (r) => seen.push(r),
    onError: () => {},
    onSettled: () => {},
    delay: 1,
  });
  schedule('har');
  const cancel = schedule('harbor');
  await new Promise((r) => setTimeout(r, 30));
  assert.deepEqual(seen, ['har', 'harbor']);
  cancel();
});
