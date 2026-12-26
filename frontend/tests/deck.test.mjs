// The Deck's card wording: who added it and how long ago.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { addedLine, agoWords, anchorFailed, anchorTarget, anchorWords } from '../src/lib/deck.js';

const NOW = Date.parse('2026-12-13T12:00:00Z');
const ago = (ms) => new Date(NOW - ms).toISOString();
const MIN = 60_000;
const HOUR = 60 * MIN;
const DAY = 24 * HOUR;

test('relative times step from minutes to weeks', () => {
  assert.equal(agoWords(ago(10_000), NOW), 'just now');
  assert.equal(agoWords(ago(5 * MIN), NOW), '5 min ago');
  assert.equal(agoWords(ago(3 * HOUR), NOW), '3 h ago');
  assert.equal(agoWords(ago(30 * HOUR), NOW), 'yesterday');
  assert.equal(agoWords(ago(4 * DAY), NOW), '4 days ago');
  assert.equal(agoWords(ago(21 * DAY), NOW), '3 weeks ago');
});

test('an unreadable or future time never breaks the line', () => {
  assert.equal(agoWords('nonsense', NOW), '');
  assert.equal(agoWords(ago(-HOUR), NOW), 'just now');
});

test('a title nobody requested says so, without a name', () => {
  assert.equal(addedLine({ added_by: 'Ana', added_at: ago(3 * HOUR) }, NOW), 'Added by Ana · 3 h ago');
  assert.equal(addedLine({ added_by: null, added_at: ago(3 * HOUR) }, NOW), 'New on the server · 3 h ago');
});

test('Quarters anchors only what is on the server, a season as its show', () => {
  assert.deepEqual(anchorTarget(true, true, 11, null), { kind: 'movie', id: 11 });
  assert.deepEqual(anchorTarget(true, false, null, 22), { kind: 'series', id: 22 });
  assert.equal(anchorTarget(false, true, 11, null), null);
  assert.equal(anchorTarget(true, false, 11, null), null);
});

test('anchor counts read naturally', () => {
  assert.equal(anchorWords(1), '1 anchor');
  assert.equal(anchorWords(0), '0 anchors');
  assert.equal(anchorWords(7), '7 anchors');
});

test('a failed save says which way it failed, then why', () => {
  assert.equal(anchorFailed(true, 'Try again.'), 'Your anchor was not saved. Try again.');
  assert.equal(anchorFailed(false, ''), 'Your anchor was not taken back.');
});
