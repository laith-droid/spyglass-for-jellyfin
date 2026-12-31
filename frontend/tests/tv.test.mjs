// TV mode detection: Fire TV's user agent, or ?tv=1 / ?tv=0, remembered on the device.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { detectTv, isFireTv, TV_KEY, entryTabindex, tvOnly } from '../src/lib/tv.js';

const FIRE = 'Mozilla/5.0 (Linux; Android 9; AFTKA) AppleWebKit/537.36 (KHTML, like Gecko) Silk/120 Safari/537.36';
const PHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148';

function memory(start) {
  const map = new Map(start === undefined ? [] : [[TV_KEY, start]]);
  return { getItem: (k) => map.get(k) ?? null, setItem: (k, v) => map.set(k, v) };
}

test('Fire TV is recognised by AFT in the user agent', () => {
  assert.equal(isFireTv(FIRE), true);
  assert.equal(isFireTv(PHONE), false);
  assert.equal(isFireTv('Mozilla/5.0 CRAFT/1.0'), false);
  assert.equal(isFireTv(undefined), false);
  assert.equal(detectTv({ ua: FIRE, search: '', storage: memory() }), true);
  assert.equal(detectTv({ ua: PHONE, search: '', storage: memory() }), false);
});

test('?tv=1 and ?tv=0 win and are remembered', () => {
  const storage = memory();
  assert.equal(detectTv({ ua: PHONE, search: '?tv=1', storage }), true);
  assert.equal(detectTv({ ua: PHONE, search: '', storage }), true);
  assert.equal(detectTv({ ua: FIRE, search: '?tv=0', storage }), false);
  assert.equal(detectTv({ ua: FIRE, search: '', storage }), false);
});

test('other values are ignored, and storage that refuses does no harm', () => {
  assert.equal(detectTv({ ua: PHONE, search: '?tv=yes', storage: memory() }), false);
  const broken = {
    getItem: () => {
      throw new Error('no');
    },
    setItem: () => {
      throw new Error('no');
    },
  };
  assert.equal(detectTv({ ua: FIRE, search: '', storage: broken }), true);
  assert.equal(detectTv({ ua: PHONE, search: '?tv=1', storage: broken }), true);
  assert.equal(detectTv({ ua: PHONE, search: '', storage: null }), false);
});

test('on TV a Log entry takes focus, unless its link already does', () => {
  assert.equal(entryTabindex(true, null), 0);
  assert.equal(entryTabindex(true, '#/spyglass/series/1'), undefined);
  assert.equal(tvOnly(true), '');
});

test('off TV the Log gets no focus stops and no markers', () => {
  assert.equal(entryTabindex(false, null), undefined);
  assert.equal(entryTabindex(false, '#/spyglass/series/1'), undefined);
  assert.equal(tvOnly(false), undefined);
});
