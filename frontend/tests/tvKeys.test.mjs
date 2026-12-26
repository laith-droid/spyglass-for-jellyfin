import test from 'node:test';
import assert from 'node:assert/strict';
import { ACTIONS, CHARACTERS, COLUMNS, press } from '../src/tv/tvKeys.js';

test('36 characters fill six rows of six; the three actions come after', () => {
  assert.equal(COLUMNS, 6);
  assert.equal(CHARACTERS.length % COLUMNS, 0);
  assert.equal(CHARACTERS[0], 'A');
  assert.equal(CHARACTERS[25], 'Z');
  assert.equal(CHARACTERS[26], '0');
  assert.deepEqual(ACTIONS, ['space', 'delete', 'clear']);
});

test('characters are added to the end', () => {
  assert.equal(press('', 'H'), 'H');
  assert.equal(press('H', 'I'), 'HI');
  assert.equal(press('HI', '5'), 'HI5');
});

test('space never leads and never doubles', () => {
  assert.equal(press('', 'space'), '');
  assert.equal(press('HI', 'space'), 'HI ');
  assert.equal(press('HI ', 'space'), 'HI ');
});

test('delete drops the last character and is safe on an empty query', () => {
  assert.equal(press('HI ', 'delete'), 'HI');
  assert.equal(press('', 'delete'), '');
});

test('clear empties the query', () => {
  assert.equal(press('HELLO WORLD', 'clear'), '');
});

test('an unknown key changes nothing', () => {
  assert.equal(press('HI', 'Q!'), 'HI');
});
