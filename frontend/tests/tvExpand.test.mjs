// TV mode's title page grows out of its poster: the mask and the growing copy.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { growTo, insetOf } from '../src/tv/tvExpand.js';

const poster = { left: 200, top: 600, right: 400, bottom: 900 };

test('the mask leaves only the poster', () => {
  assert.equal(insetOf(poster, 1920, 1080), 'inset(600px 1520px 180px 200px round 12px)');
  // A poster partly off the screen never gives a negative inset.
  assert.equal(insetOf({ ...poster, left: -40, bottom: 1200 }, 1920, 1080), 'inset(600px 1520px 0px 0px round 12px)');
});

test('the copy grows from the poster to the middle of the screen', () => {
  assert.equal(growTo(poster, 1920, 1080), 'translate(660px, -210px) scale(3.6)');
});
