// Guest drive offline: the store flips with /api/health, the request buttons get a reason, and
// coming back online clears it on the next check (no reload).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get, writable } from 'svelte/store';
import { HEALTH_INTERVAL_MS, OFFLINE_REASON, requestBlockedReason, watchDrive } from '../src/lib/driveHealth.js';

/** A fake poller: records the interval and lets the test run one check at a time. */
function fakePoll() {
  const state = { fn: /** @type {null | (() => Promise<unknown>)} */ (null), intervalMs: 0, stopped: false };
  const poll = (fn, opts) => {
    state.fn = fn;
    state.intervalMs = opts.intervalMs;
    return () => (state.stopped = true);
  };
  return { state, poll, tick: () => state.fn() };
}

test('checks health every minute', () => {
  const p = fakePoll();
  watchDrive({ getHealth: async () => ({ guest_drive_online: true }), store: writable(null), poll: p.poll });
  assert.equal(p.state.intervalMs, HEALTH_INTERVAL_MS);
  assert.equal(HEALTH_INTERVAL_MS, 60_000);
});

test('offline shows the reason, back online clears it without a reload', async () => {
  let online = true;
  const store = writable(/** @type {boolean | null} */ (null));
  const p = fakePoll();
  const stop = watchDrive({ getHealth: async () => ({ ok: true, guest_drive_online: online }), store, poll: p.poll });

  assert.equal(get(store), null);
  assert.equal(requestBlockedReason(get(store)), '', 'nothing disabled before the first answer');

  await p.tick();
  assert.equal(get(store), true);
  assert.equal(requestBlockedReason(get(store)), '');

  online = false;
  await p.tick();
  assert.equal(get(store), false);
  assert.equal(requestBlockedReason(get(store)), OFFLINE_REASON);

  online = true;
  await p.tick();
  assert.equal(get(store), true);
  assert.equal(requestBlockedReason(get(store)), '');

  stop();
  assert.ok(p.state.stopped);
});

test('a failed health check keeps the last known state', async () => {
  const store = writable(/** @type {boolean | null} */ (false));
  const p = fakePoll();
  watchDrive({ getHealth: async () => { throw new Error('unreachable'); }, store, poll: p.poll });
  await assert.rejects(p.tick());
  assert.equal(get(store), false);
});
