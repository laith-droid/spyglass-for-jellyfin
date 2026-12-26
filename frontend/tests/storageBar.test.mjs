// StorageBar maths: segments fill the bar but never overflow it (node --test, no extra deps).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { barSegments, formatGB } from '../src/lib/storageBar.js';

const GB = 1e9;
const near = (actual, expected) =>
  assert.ok(Math.abs(actual - expected) < 1e-9, `expected ${expected}, got ${actual}`);

test('under budget: segments are a share of the budget', () => {
  const s = barSegments(20 * GB, 30 * GB, 0, 100 * GB);
  near(s.movies, 20);
  near(s.tv, 30);
  near(s.pending, 0);
  assert.equal(s.over, false);
  assert.equal(s.wouldExceed, false);
  assert.equal(s.overBy, 0);
});

test('ghost segment adds to the bar while under budget', () => {
  const s = barSegments(20 * GB, 30 * GB, 10 * GB, 100 * GB);
  near(s.pending, 10);
  assert.equal(s.wouldExceed, false);
});

test('over budget: bar is exactly full and flagged', () => {
  const s = barSegments(100 * GB, 50 * GB, 0, 100 * GB);
  near(s.movies + s.tv, 100);
  assert.equal(s.over, true);
  assert.equal(s.overBy, 50 * GB);
});

test('a request that would exceed the budget keeps the bar full, not overflowing', () => {
  const s = barSegments(60 * GB, 30 * GB, 30 * GB, 100 * GB);
  near(s.movies + s.tv + s.pending, 100);
  assert.equal(s.over, false);
  assert.equal(s.wouldExceed, true);
});

test('requests on their way count as used and get their own segment', () => {
  // Budget 8, nothing on disk, 5 on its way: another 5 does not fit.
  const s = barSegments(0, 0, 5 * GB, 8 * GB, 5 * GB);
  near(s.reserved + s.pending, 100);
  assert.equal(s.over, false);
  assert.equal(s.wouldExceed, true);
  const under = barSegments(10 * GB, 0, 0, 100 * GB, 20 * GB);
  near(under.reserved, 20);
  assert.equal(under.wouldExceed, false);
});

test('a title landing at its reserved size moves the TV boundary but not the high-water mark', () => {
  const before = barSegments(20 * GB, 30 * GB, 5 * GB, 100 * GB, 10 * GB);
  const after = barSegments(20 * GB, 40 * GB, 5 * GB, 100 * GB, 0);
  near(before.movies + before.tv, 50);
  near(after.movies + after.tv, 60);
  for (const s of [before, after]) {
    near(s.movies + s.tv + s.reserved, 60);
    near(s.movies + s.tv + s.reserved + s.pending, 65);
  }
});

test('zero budget and zero use does not divide by zero', () => {
  const s = barSegments(0, 0, 0, 0);
  assert.deepEqual([s.movies, s.tv, s.pending, s.over], [0, 0, 0, false]);
});

test('zero budget with use is full and over', () => {
  const s = barSegments(5 * GB, 0, 0, 0);
  near(s.movies, 100);
  assert.equal(s.over, true);
});

test('formatGB rounds to whole gigabytes', () => {
  assert.equal(formatGB(12.4 * GB), '12 GB');
  assert.equal(formatGB(0), '0 GB');
});
