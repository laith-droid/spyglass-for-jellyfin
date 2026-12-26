import assert from 'node:assert/strict';
import { test } from 'node:test';
import { closesByButton, firstControl } from '../src/lib/dialogFocus.js';

const el = (name, { classes = [], attrs = [], disabled = false } = {}) => ({
  name,
  disabled,
  classList: { contains: (c) => classes.includes(c) },
  hasAttribute: (a) => attrs.includes(a),
});

test('the primary button is focused first, not the first control', () => {
  const skip = el('skip');
  const back = el('back');
  const next = el('next', { classes: ['btn', 'primary'] });
  assert.equal(firstControl([skip, back, next]), next);
});

test('an explicit data-tv-focus wins over the primary button', () => {
  const cancel = el('cancel', { attrs: ['data-tv-focus'] });
  const ok = el('ok', { classes: ['primary'] });
  assert.equal(firstControl([ok, cancel]), cancel);
});

test('no primary: the first control', () => {
  const a = el('a');
  assert.equal(firstControl([a, el('b')]), a);
});

test('disabled controls never take focus', () => {
  const back = el('back', { classes: ['primary'], disabled: true });
  const next = el('next');
  assert.equal(firstControl([back, next]), next);
});

test('nothing to focus gives undefined', () => {
  assert.equal(firstControl([]), undefined);
  assert.equal(firstControl([el('x', { disabled: true })]), undefined);
});

test('only a non-<dialog> dialog is closed by pressing its button', () => {
  assert.equal(closesByButton({ tagName: 'DIV' }), true);
  assert.equal(closesByButton({ tagName: 'DIALOG' }), false);
  assert.equal(closesByButton(null), false);
});
