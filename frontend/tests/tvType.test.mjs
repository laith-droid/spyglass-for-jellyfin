// The TV search boxes: no keyboard until Select, and the keyboard's Done closes it with focus left on the box.
import assert from 'node:assert/strict';
import test from 'node:test';
import { enter, isSearchBox, rest } from '../src/tv/tvType.js';

function box(value = '') {
  const attrs = { inputmode: 'none', 'data-tv-search': '' };
  const log = [];
  return {
    value,
    log,
    hasAttribute: (n) => n in attrs,
    getAttribute: (n) => attrs[n],
    setAttribute: (n, v) => ((attrs[n] = v), log.push(v)),
    blur: () => log.push('blur'),
    focus: () => log.push('focus'),
    setSelectionRange: (a, b) => log.push(`caret ${a} ${b}`),
  };
}

test('only the marked boxes count', () => {
  assert.equal(isSearchBox(box()), true);
  assert.equal(isSearchBox({ hasAttribute: () => false }), false);
  assert.equal(isSearchBox(null), false);
});

test('Select opens the keyboard: focus leaves, the mode changes, focus returns', () => {
  const b = box('dune');
  enter(b, 'NumpadEnter');
  assert.deepEqual(b.log, ['blur', 'search', 'focus', 'caret 4 4']);
});

test("the keyboard's Done closes it and stays on the box", () => {
  const b = box();
  enter(b, 'Enter');
  b.log.length = 0;
  enter(b, '');
  assert.deepEqual(b.log, ['blur', 'none', 'focus']);
});

test('Select after Back closed the keyboard opens it again', () => {
  const b = box();
  enter(b, 'Enter');
  b.log.length = 0;
  enter(b, 'Enter');
  assert.equal(b.getAttribute('inputmode'), 'search');
});

test('a Select without a code still opens a resting box', () => {
  const b = box();
  enter(b, '');
  assert.equal(b.getAttribute('inputmode'), 'search');
});

test('leaving the box rests it', () => {
  const b = box();
  enter(b, 'Enter');
  rest(b);
  assert.equal(b.getAttribute('inputmode'), 'none');
});
