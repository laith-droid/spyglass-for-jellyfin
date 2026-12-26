// Anchor states are read once per list, and the same title stays in step across posters.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BATCH_MAX, anchorChanged, createAnchorBatch, onAnchorChange } from '../src/lib/anchorBatch.js';

const state = (anchors) => ({ anchors, anchored: false, own: false });

/** A fake server that notes each read and answers every key with its place in that read. */
function server() {
  const reads = [];
  const fetchMany = async (keys) => {
    reads.push(keys);
    return Object.fromEntries(keys.map((key, i) => [key, state(i)]));
  };
  return { reads, fetchMany };
}

test('keys asked for together are one read, each title once', async () => {
  const { reads, fetchMany } = server();
  const load = createAnchorBatch(fetchMany);
  const got = await Promise.all([load('movie:1'), load('series:2'), load('movie:1')]);
  assert.deepEqual(reads, [['movie:1', 'series:2']]);
  assert.deepEqual(got, [state(0), state(1), state(0)]);
});

test('a later list is read again, so nothing goes stale', async () => {
  const { reads, fetchMany } = server();
  const load = createAnchorBatch(fetchMany);
  await load('movie:1');
  await load('movie:1');
  assert.equal(reads.length, 2);
});

test('a very long list is split at the server limit', async () => {
  const { reads, fetchMany } = server();
  const load = createAnchorBatch(fetchMany);
  await Promise.all(Array.from({ length: BATCH_MAX + 1 }, (_, i) => load(`movie:${i + 1}`)));
  assert.deepEqual(reads.map((keys) => keys.length), [BATCH_MAX, 1]);
});

test('a failed read fails every poster waiting for it, and the next one starts clean', async () => {
  let fail = true;
  const load = createAnchorBatch(async () => {
    if (fail) throw new Error('offline');
    return { 'movie:1': state(3) };
  });
  const got = await Promise.allSettled([load('movie:1'), load('movie:2')]);
  assert.deepEqual(got.map((r) => r.status), ['rejected', 'rejected']);
  fail = false;
  assert.deepEqual(await load('movie:1'), state(3));
});

test('a change reaches every listener until it stops listening', () => {
  const seen = [];
  const stopA = onAnchorChange((key, s) => seen.push(['a', key, s.anchors]));
  const stopB = onAnchorChange((key, s) => seen.push(['b', key, s.anchors]));
  anchorChanged('series:2', state(1));
  stopA();
  anchorChanged('series:2', state(2));
  stopB();
  anchorChanged('series:2', state(3));
  assert.deepEqual(seen, [['a', 'series:2', 1], ['b', 'series:2', 1], ['b', 'series:2', 2]]);
});
