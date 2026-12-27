// TV mode's saved Home rows and shared title lookups.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createTitleCache, forgetHomes, loadHome, saveHome } from '../src/tv/tvCache.js';

function storage() {
  const map = new Map();
  return {
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
    key: (i) => [...map.keys()][i] ?? null,
    get length() {
      return map.size;
    },
  };
}

const home = { rows: { trending: [{ title: 'A' }], movies: [], shows: [] }, serviceRows: [] };

test('rows are kept per account, and forgetting drops them all but nothing else', () => {
  const s = storage();
  s.setItem('spyglass.tv', '1');
  saveHome(s, 'one', home);
  saveHome(s, 'two', home);
  assert.equal(loadHome(s, 'one').rows.trending[0].title, 'A');
  assert.equal(loadHome(s, 'three'), null);
  forgetHomes(s);
  assert.equal(loadHome(s, 'one'), null);
  assert.equal(loadHome(s, 'two'), null);
  assert.equal(s.getItem('spyglass.tv'), '1');
});

test('unreadable or refusing storage is just nothing saved', () => {
  const s = storage();
  s.setItem('spyglass.home.one', '{"version":1,"rows":{}}');
  assert.equal(loadHome(s, 'one'), null);
  s.setItem('spyglass.home.one', 'not json');
  assert.equal(loadHome(s, 'one'), null);
  assert.equal(loadHome(null, 'one'), null);
  const full = {
    setItem: () => {
      throw new Error('quota');
    },
  };
  assert.doesNotThrow(() => saveHome(full, 'one', home));
});

test('a title is asked once while fresh, again when stale, and failures are not kept', async () => {
  let time = 0;
  let calls = 0;
  let fail = false;
  const cache = createTitleCache(
    async () => {
      calls += 1;
      if (fail) throw new Error('down');
      return calls;
    },
    { freshMs: 100, now: () => time },
  );
  const [a, b] = await Promise.all([cache.load('movie:1'), cache.load('movie:1')]);
  assert.deepEqual([a, b, calls], [1, 1, 1]);
  assert.equal(await cache.load('movie:1'), 1);
  time = 200;
  assert.equal(cache.peek('movie:1'), 1);
  assert.equal(await cache.load('movie:1'), 2);
  fail = true;
  await assert.rejects(cache.load('movie:2'));
  assert.equal(cache.peek('movie:2'), undefined);
});

test('past max the oldest title is dropped, and a reloaded one counts as newest', async () => {
  let time = 0;
  const cache = createTitleCache(async (key) => key, { max: 2, freshMs: 100, now: () => time });
  await cache.load('movie:1');
  await cache.load('movie:2');
  time = 200;
  await cache.load('movie:1');
  await cache.load('movie:3');
  assert.equal(cache.peek('movie:2'), undefined);
  assert.equal(cache.peek('movie:1'), 'movie:1');
  assert.equal(cache.peek('movie:3'), 'movie:3');
});

test('after a removal, done or failed, the next open reads the title again', async () => {
  let calls = 0;
  const cache = createTitleCache(async () => ++calls);
  await cache.load('movie:1');
  await cache.clearAfter(Promise.resolve());
  assert.equal(cache.peek('movie:1'), undefined);
  assert.equal(await cache.load('movie:1'), 2);
  // A failure may still have deleted files, and the caller still hears about it.
  await assert.rejects(cache.clearAfter(Promise.reject(new Error('down'))), /down/);
  assert.equal(await cache.load('movie:1'), 3);
});
