// TV mode's hero: what a poster tells it, the one rating, and the small lookup cache.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHeroCache, heroData, heroRating, heroSlim, parseHero, rowIndexOf } from '../src/tv/tvHero.js';

test('a poster with a title page carries what the list knows', () => {
  assert.deepEqual(parseHero(heroData('#/spyglass/series/42', 'Deep', { year: 2020, by: 'ana' })), {
    kind: 'series',
    id: 42,
    title: 'Deep',
    year: 2020,
    by: 'ana',
    overview: '',
  });
  assert.equal(heroData('', 'No page'), undefined);
  assert.equal(parseHero(undefined), null);
  assert.equal(parseHero('not json'), null);
});

test('the first known rating is the one shown', () => {
  assert.equal(heroRating([{ source: 'imdb', value: 8 }, { source: 'tmdb', value: 7 }]), 'IMDb 8.0');
  assert.equal(heroRating([]), null);
  assert.equal(heroRating(undefined), null);
});

test('the cache drops the oldest title', () => {
  const cache = createHeroCache(2);
  cache.set('a', 1);
  cache.set('b', 2);
  cache.set('a', 1);
  cache.set('c', 3);
  assert.deepEqual([cache.get('a'), cache.get('b'), cache.get('c')], [1, undefined, 3]);
});

test('the hero is full size in the first row and slim from the second', () => {
  const row = (...els) => ({ contains: (el) => els.includes(el) });
  const rows = [row('a', 'b'), row('c'), row('d')];
  assert.equal(rowIndexOf(rows, 'b'), 0);
  assert.equal(rowIndexOf(rows, 'd'), 2);
  assert.equal(rowIndexOf(rows, 'porthole'), -1);
  assert.deepEqual([-1, 0, 1, 2, 5].map(heroSlim), [false, false, true, true, true]);
});
