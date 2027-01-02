// The boxes typed in on TV: moving onto one opens no keyboard, Select does, and closing it leaves focus on the box.
import assert from 'node:assert/strict';
import test from 'node:test';
import { enter, isTypeBox, READY, rest, wake } from '../src/tv/tvType.js';

function box(value = '') {
  const attrs = { inputmode: 'none', 'data-tv-type': '' };
  const log = [];
  const b = {
    value,
    log,
    hasAttribute: (n) => n in attrs,
    getAttribute: (n) => attrs[n] ?? null,
    setAttribute: (n, v) => (attrs[n] = v),
    removeAttribute: (n) => delete attrs[n],
    // tvNav rests a box on focusout.
    blur: () => (log.push('blur'), rest(b)),
    focus: () => log.push(`focus ${attrs.inputmode ?? 'open'}`),
    setSelectionRange: (from, to) => log.push(`caret ${from} ${to}`),
  };
  return b;
}

test('only the marked boxes count', () => {
  assert.equal(isTypeBox(box()), true);
  assert.equal(isTypeBox({ hasAttribute: () => false }), false);
  assert.equal(isTypeBox(null), false);
});

test('focus arrives with no keyboard, then the box is ready for a Select the page never hears', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const b = box();
  wake(b, () => true);
  assert.equal(b.getAttribute('inputmode'), 'none');
  t.mock.timers.tick(READY);
  assert.equal(b.getAttribute('inputmode'), null);
});

test('passing over the box leaves it resting', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const b = box();
  wake(b, () => false);
  t.mock.timers.tick(READY);
  assert.equal(b.getAttribute('inputmode'), 'none');
});

test('a Select that does reach the page opens the keyboard by focusing again', () => {
  const b = box('dune');
  enter(b, 'Select');
  assert.deepEqual(b.log, ['blur', 'focus open', 'caret 4 4']);
});

test("the keyboard's own Enter closes it and stays on the box", () => {
  const b = box('dune');
  b.removeAttribute('inputmode');
  enter(b, '');
  assert.deepEqual(b.log, ['blur', 'focus none']);
});
