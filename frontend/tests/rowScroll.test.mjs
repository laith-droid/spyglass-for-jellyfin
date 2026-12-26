import test from 'node:test';
import assert from 'node:assert/strict';
import { trackOffset } from '../src/tv/rowScroll.js';

const row = { viewWidth: 1000, itemWidth: 200, pad: 16 };
const at = (i, x) => trackOffset({ ...row, x, itemLeft: i * 220, contentWidth: 30 * 220, first: i === 0 });

test('first item sits at the start', () => assert.equal(at(0, 500), 0));
test('an item already in view does not move the track', () => assert.equal(at(2, 0), 0));
test('an item past the right edge brings itself into view', () => assert.equal(at(5, 0), 5 * 220 + 200 + 16 - 1000));
test('going back left reveals the item with its padding', () => assert.equal(at(3, 700), 3 * 220 - 16));
test('the track never passes its end', () => {
  assert.equal(trackOffset({ ...row, x: 0, itemLeft: 6400, contentWidth: 6600 }), 5600);
});
test('15 fast ArrowRight presses end with the 16th poster fully in view', () => {
  let x = 0;
  for (let i = 1; i <= 15; i += 1) x = at(i, x);
  const left = 15 * 220;
  assert.ok(left >= x && left + 200 <= x + 1000);
  assert.equal(x, 15 * 220 + 200 + 16 - 1000);
});
test('a row that fits stays at zero', () => {
  assert.equal(trackOffset({ ...row, x: 0, itemLeft: 440, contentWidth: 900 }), 0);
});
