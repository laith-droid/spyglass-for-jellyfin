// keyChange: the Bridge resets an account's draft, notes and flares only when another account opens.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { keyChange } from '../src/lib/keyChange.js';

test('the first account opened counts as a change', () => {
  const opened = keyChange();
  assert.equal(opened(7), true);
});

test('saving a budget re-runs with the same id: no reset, so "Saved" stays', () => {
  const opened = keyChange();
  opened(7);
  assert.equal(opened(7), false);
  assert.equal(opened(7), false);
});

test('opening another account resets', () => {
  const opened = keyChange();
  opened(7);
  assert.equal(opened(8), true);
  assert.equal(opened(8), false);
});

test('closing and reopening the same account resets', () => {
  const opened = keyChange();
  opened(7);
  assert.equal(opened(null), true);
  assert.equal(opened(7), true);
});
