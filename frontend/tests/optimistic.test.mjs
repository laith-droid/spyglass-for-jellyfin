// optimistic: a request flips the card at once and rolls back with a message if it fails.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { FAILED_REQUEST, requestOptimistically } from '../src/lib/optimistic.js';

test('the state flips before the server answers', async () => {
  const card = { state: 'request' };
  const mirror = { state: 'request' };
  let release;
  const pending = requestOptimistically([card, mirror], () => new Promise((r) => (release = r)));
  assert.equal(card.state, 'added');
  assert.equal(mirror.state, 'added');
  release({ ok: true });
  assert.deepEqual(await pending, { ok: true });
  assert.equal(card.state, 'added');
});

test('a refusal restores every state and keeps the server reason', async () => {
  const card = { state: 'request' };
  const mirror = { state: 'request' };
  await assert.rejects(
    requestOptimistically([card, mirror], async () => {
      assert.equal(card.state, 'added');
      throw new Error('Not enough room in your quarters.');
    }),
    /Not enough room/,
  );
  assert.equal(card.state, 'request');
  assert.equal(mirror.state, 'request');
});

test('a failure without a message still says what happened', async () => {
  const card = { state: 'request' };
  await assert.rejects(requestOptimistically([card], () => Promise.reject('boom')), new Error(FAILED_REQUEST));
  assert.equal(card.state, 'request');
});
