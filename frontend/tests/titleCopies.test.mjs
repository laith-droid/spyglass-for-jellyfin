// titleCopies: a request or ask reaches every copy of a title, and a refusal puts them all back.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { titleCopies } from '../src/lib/titleCopies.js';
import { requestOptimistically } from '../src/lib/optimistic.js';

const movie = (tmdb_id, state = 'request') => ({ kind: 'movie', tmdb_id, tvdb_id: null, state, seasons: [] });
const show = (tvdb_id, state = 'request', seasons = ['request', 'request']) => ({
  kind: 'series',
  tmdb_id: null,
  tvdb_id,
  state,
  seasons: seasons.map((s, i) => ({ number: i + 1, state: s })),
});

test('every copy of a movie, and nothing else', () => {
  const a = movie(1);
  const b = movie(1);
  const { items, shows } = titleCopies([a, movie(2), b, show(1), movie(1, 'play')], a, null);
  assert.deepEqual(items, [a, b]);
  assert.deepEqual(shows, []);
});

test('a season request covers that season and the show in every copy', () => {
  const a = show(7);
  const b = show(7, 'play', ['play', 'request']);
  const { items, shows } = titleCopies([a, b, show(8)], a, 2);
  assert.deepEqual(items, [a.seasons[1], b.seasons[1]]);
  assert.deepEqual(shows, [a]);
});

test('a show matches on its TMDB id when one copy has no TVDB id', () => {
  const listed = { ...show(null), tmdb_id: 5 };
  const { shows } = titleCopies([listed], { kind: 'series', tmdb_id: 5, tvdb_id: 7 }, 1);
  assert.deepEqual(shows, [listed]);
  // Two missing ids are not a match.
  assert.deepEqual(titleCopies([show(null)], { kind: 'series', tmdb_id: null, tvdb_id: null }, 1).shows, []);
});

test('a refused request puts every copy back', async () => {
  const copies = [movie(1), movie(1), movie(1)];
  const { items } = titleCopies(copies, copies[0], null);
  await assert.rejects(requestOptimistically(items, () => Promise.reject(new Error('No room.'))));
  assert.deepEqual(copies.map((c) => c.state), ['request', 'request', 'request']);
});
