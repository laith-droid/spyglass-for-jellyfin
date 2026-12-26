// filters: the query the API takes, the badge count, and the person page's address.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { NO_FILTERS, activeCount, filterQuery, parsePersonPath, personPath } from '../src/lib/filters.js';

test('no filters make no query', () => {
  assert.equal(filterQuery(NO_FILTERS), '');
  assert.equal(activeCount(NO_FILTERS), 0);
});

test('the Actors type is sent as person', () => {
  assert.equal(filterQuery({ ...NO_FILTERS, type: 'person' }), 'type=person');
});

test('sci-fi 1990-2000 rated 7+ maps to the API names', () => {
  const f = { ...NO_FILTERS, genre: 'scifi', yearFrom: '1990', yearTo: '2000', minRating: '7' };
  const q = new URLSearchParams(filterQuery(f));
  assert.deepEqual(Object.fromEntries(q), { genre: 'scifi', year_from: '1990', year_to: '2000', min_rating: '7' });
  assert.equal(activeCount(f), 3);
});

test('runtime, language, type and availability', () => {
  const q = new URLSearchParams(
    filterQuery({ ...NO_FILTERS, type: 'tv', runtime: 'medium', language: 'ja', availability: 'request' }),
  );
  assert.deepEqual(Object.fromEntries(q), {
    type: 'tv',
    runtime_min: '90',
    runtime_max: '120',
    language: 'ja',
    availability: 'request',
  });
  assert.equal(new URLSearchParams(filterQuery({ ...NO_FILTERS, runtime: 'long' })).has('runtime_max'), false);
});

test('unusable values are left out and a back-to-front year range is turned around', () => {
  const junk = { ...NO_FILTERS, yearFrom: 'abc', yearTo: '3000', minRating: '99', language: 'EN!', availability: 'x' };
  assert.equal(filterQuery(junk), '');
  const q = new URLSearchParams(filterQuery({ ...NO_FILTERS, yearFrom: '2000', yearTo: '1990' }));
  assert.equal(q.get('year_from'), '1990');
  assert.equal(q.get('year_to'), '2000');
});

test('person addresses round-trip and refuse junk', () => {
  assert.equal(personPath(6384), '#/spyglass/person/6384');
  assert.equal(parsePersonPath('#/spyglass/person/6384'), 6384);
  assert.equal(personPath(0), null);
  assert.equal(personPath(1.5), null);
  for (const bad of ['#/spyglass/person/0', '#/spyglass/person/abc', '#/spyglass/movie/5', '#/spyglass/person/99999999999', null]) {
    assert.equal(parsePersonPath(bad), null);
  }
});
