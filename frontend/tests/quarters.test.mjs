// Quarters' one list: requests and owned titles joined, each title once.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { quarterRows, removeWords, sizeNow, sizeWords, tileWords } from '../src/lib/quarters.js';

const GB = 1e9;
const request = (id, state, extra = {}) => ({
  id, media_type: 'movie', title: `M${id}`, tmdb_id: id, tvdb_id: null, season_number: null, state,
  progress: null, estimate: 5 * GB, play_url: null, app_url: null, poster_url: null, ...extra,
});
const item = (id, tmdb_id, size, extra = {}) => ({
  id, kind: 'movie', title: `M${tmdb_id}`, tmdb_id, tvdb_id: null, season_number: null, size,
  play_url: null, app_url: null, poster_url: null, poster: `/p/${tmdb_id}`, ...extra,
});

test('a requested and owned title is one row with its state, size and what Remove takes', () => {
  const rows = quarterRows([request(1, 'ready', { play_url: '/play', poster_url: '/thumb' })], [item(70, 1, 9 * GB)]);
  assert.equal(rows.length, 1);
  const [r] = rows;
  assert.deepEqual([r.state, r.size, r.owned_id, r.play_url], ['ready', 9 * GB, 70, '/play']);
  assert.deepEqual([r.thumb, r.poster], ['/thumb', '/p/1']);
});

test('seasons of one show stay apart, and never match a movie with the same number', () => {
  const season = (n) => ({ media_type: 'season', tmdb_id: null, tvdb_id: 1, season_number: n });
  const owned = { kind: 'season', tmdb_id: null, tvdb_id: 1, season_number: 2 };
  const rows = quarterRows([request(1, 'ready'), request(2, 'ready', season(1)), request(3, 'ready', season(2))], [item(70, 0, GB, owned)]);
  assert.deepEqual(rows.map((r) => r.owned_id), [null, null, 70]);
  assert.equal(new Set(rows.map((r) => r.key)).size, 3);
});

test('moving first, then waiting, looking, failed and ready; newest first within a state', () => {
  const states = ['ready', 'failed', 'queued', 'waiting', 'downloading', 'ready'];
  const rows = quarterRows(states.map((s, i) => request(10 - i, s)), []);
  assert.deepEqual(rows.map((r) => r.state), ['downloading', 'waiting', 'queued', 'failed', 'ready', 'ready']);
  assert.deepEqual(rows.slice(4).map((r) => r.tmdb_id), [10, 5]);
});

test('owned titles without a request are kept, newest first', () => {
  const rows = quarterRows([], [item(1, 11, GB), item(2, 12, GB), item(3, 13, 0)]);
  assert.deepEqual(rows.map((r) => [r.tmdb_id, r.state]), [[13, 'queued'], [12, 'ready'], [11, 'ready']]);
});

test('one list alone still makes rows', () => {
  assert.equal(quarterRows([request(1, 'failed')], null)[0].owned_id, null);
  assert.equal(quarterRows(null, [item(1, 11, GB)]).length, 1);
  assert.deepEqual(quarterRows(null, null), []);
});

test('the size is what is on disk, else about what was set aside while it is coming', () => {
  assert.equal(sizeWords({ size: 9.1 * GB, estimate: 5 * GB, state: 'ready' }), '9 GB');
  assert.equal(sizeWords({ size: 0, estimate: 5 * GB, state: 'downloading' }), 'about 5 GB');
  assert.equal(sizeWords({ size: 0, estimate: 5 * GB, state: 'failed' }), '');
  assert.equal(sizeWords({ size: 0, estimate: 0, state: 'queued' }), '');
});

test('a TV poster only says something until it is ready', () => {
  assert.equal(tileWords({ state: 'downloading', progress: 42 }), 'Downloading 42%');
  assert.equal(tileWords({ state: 'downloading', progress: null }), 'Downloading');
  assert.equal(tileWords({ state: 'ready', progress: null }), '');
});

test('two requests for one title make one row, the newest', () => {
  const rows = quarterRows([request(1, 'queued'), request(1, 'failed')], [item(70, 1, 0)]);
  assert.deepEqual(rows.map((r) => [r.key, r.state, r.owned_id]), [['movie:1', 'queued', 70]]);
});

test('Remove says files are deleted when they arrived after the page loaded', async () => {
  const season = { media_type: 'season', tmdb_id: null, tvdb_id: 1, season_number: 2 };
  const owned = (size) => item(70, 0, size, { kind: 'season', tmdb_id: null, tvdb_id: 1, season_number: 2 });
  const [row] = quarterRows([request(1, 'downloading', season)], [owned(0)]);
  assert.equal(row.size, 0);
  const size = await sizeNow(async () => [owned(2 * GB)], row.owned_id);
  assert.equal(size, 2 * GB);
  assert.match(removeWords(size), /files are deleted .* 2 GB comes back/);
  assert.doesNotMatch(removeWords(size), /cancels/);
});

test('Remove says it cancels the request only when the server has nothing on disk', async () => {
  assert.match(removeWords(await sizeNow(async () => [item(70, 1, 0)], 70)), /^This cancels the request/);
});

test('a size that cannot be read claims neither that nothing is deleted nor that the request is cancelled', async () => {
  const down = async () => {
    throw new Error('502');
  };
  for (const locker of [down, async () => []]) {
    const size = await sizeNow(locker, 70);
    assert.equal(size, null);
    assert.match(removeWords(size), /Could not check .* Any files of this title are deleted/);
    assert.doesNotMatch(removeWords(size), /cancels/);
  }
  assert.match(removeWords(undefined), /Checking/);
});
