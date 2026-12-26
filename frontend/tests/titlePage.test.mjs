// titlePage: the title page's address and the words for its facts (unknown facts are left out).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { entryLink, episodeWords, factsLine, parseTitlePath, ratingWords, runtimeWords, titlePath } from '../src/lib/titlePage.js';

test('a linked Log entry goes to its title page; an unlinked one goes nowhere', () => {
  const link = '#/spyglass/series/400';
  assert.equal(entryLink({ link }), link);
  assert.deepEqual(parseTitlePath(entryLink({ link })), { kind: 'series', id: 400 });
  for (const bad of [null, undefined, '', '#/log', 'https://example.com/', 'javascript:alert(1)']) {
    assert.equal(entryLink({ link: bad }), null, String(bad));
  }
  // The page renders an anchor only for a usable link.
  const log = readFileSync(new URL('../src/pages/Log.svelte', import.meta.url), 'utf8');
  assert.match(log, /\{#if link\}<a class="open" href=\{link\}>\{a\.title\}<\/a>\{:else\}\{a\.title\}\{\/if\}/);
});

test('the address goes there and back', () => {
  assert.equal(titlePath('movie', 438631), '#/spyglass/movie/438631');
  assert.deepEqual(parseTitlePath('#/spyglass/movie/438631'), { kind: 'movie', id: 438631 });
  assert.deepEqual(parseTitlePath('#/spyglass/series/400/'), { kind: 'series', id: 400 });
});

test('the search itself and malformed addresses are not a title', () => {
  for (const hash of ['', '#/spyglass', '#/spyglass/', '#/spyglass/book/1', '#/spyglass/movie/0',
    '#/spyglass/movie/01', '#/spyglass/movie/-1', '#/spyglass/movie/1.5', '#/spyglass/movie/abc',
    '#/spyglass/movie/1/x', '#/quarters/movie/1', '#/spyglass/movie/99999999999', null, undefined]) {
    assert.equal(parseTitlePath(hash), null, String(hash));
  }
});

test('only checked ids make an address', () => {
  assert.equal(titlePath('movie', null), null);
  assert.equal(titlePath('movie', 0), null);
  assert.equal(titlePath('movie', 1.5), null);
  assert.equal(titlePath('book', 1), null);
});

test('runtime in hours and minutes', () => {
  assert.equal(runtimeWords(155), '2 h 35 min');
  assert.equal(runtimeWords(120), '2 h');
  assert.equal(runtimeWords(45), '45 min');
  assert.equal(runtimeWords(0), null);
  assert.equal(runtimeWords(null), null);
});

const MOVIE = { kind: 'movie', year: 2021, certification: 'PG-13', runtime: 155, genres: ['Drama', 'War'], studio: 'Legendary', running: null, seasons: [] };

test('facts for a movie, in order', () => {
  assert.deepEqual(factsLine(MOVIE), ['2021', 'PG-13', '2 h 35 min', 'Drama, War', 'Legendary']);
});

test('facts for a show count seasons and say whether it still runs', () => {
  const show = { kind: 'series', year: 2024, certification: null, runtime: null, genres: [], studio: 'HBO', running: true, seasons: [{}, {}] };
  assert.deepEqual(factsLine(show), ['2024', '2 seasons', 'HBO', 'Still running']);
  assert.deepEqual(factsLine({ ...show, running: false, seasons: [{}] }), ['2024', '1 season', 'HBO', 'Ended']);
});

test('unknown facts leave no empty labels', () => {
  const bare = { kind: 'series', year: 0, certification: null, runtime: null, genres: [], studio: null, running: null, seasons: [] };
  assert.deepEqual(factsLine(bare), []);
  assert.deepEqual(factsLine({ ...MOVIE, year: 0, certification: null, runtime: null, genres: [], studio: null }), []);
});

test('ratings are named, and missing or zero ones are hidden', () => {
  const words = ratingWords([
    { source: 'imdb', value: 8 },
    { source: 'tmdb', value: 7.78 },
    { source: 'rottenTomatoes', value: 83 },
    { source: 'metacritic', value: 0 },
    { source: 'trakt', value: 9 },
  ]);
  assert.deepEqual(words.map((w) => `${w.name} ${w.value}`), ['IMDb 8.0', 'TMDB 7.8', 'Rotten Tomatoes 83%']);
  assert.equal(words[0].label, 'IMDb 8.0 out of 10');
  assert.equal(words[2].label, 'Rotten Tomatoes 83 percent');
  assert.deepEqual(words.map((w) => w.short), ['IMDb', 'TMDB', 'RT']);
  assert.deepEqual(ratingWords(null), []);
});

test('episode counts only when really known', () => {
  assert.equal(episodeWords({ episodes: 8, guessed: false }), '8 episodes');
  assert.equal(episodeWords({ episodes: 1, guessed: false }), '1 episode');
  assert.equal(episodeWords({ episodes: 10, guessed: true }), null);
  assert.equal(episodeWords({ episodes: 0, guessed: false }), null);
});
