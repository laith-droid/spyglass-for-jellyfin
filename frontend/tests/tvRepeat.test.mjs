import test from 'node:test';
import assert from 'node:assert/strict';
import { createRepeat, REPEAT_GAP, SETTLE } from '../src/tv/tvRepeat.js';

test('a lone press is not fast', () => {
  const r = createRepeat();
  assert.equal(r.press(1000), false);
  assert.equal(r.press(1000 + REPEAT_GAP), false);
});

test('the event.repeat flag makes a press fast at once', () => {
  assert.equal(createRepeat().press(1000, true), true);
});

test('presses closer than the gap are fast, a pause starts over', () => {
  const r = createRepeat();
  assert.equal(r.press(0), false);
  const fast = Array.from({ length: 15 }, (_, i) => r.press(50 * (i + 1)));
  assert.ok(fast.every(Boolean));
  assert.equal(r.press(50 * 15 + SETTLE + 1), false);
});

test('settle is longer than the repeat gap', () => {
  assert.ok(SETTLE > REPEAT_GAP);
});
