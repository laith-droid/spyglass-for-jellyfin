// D-pad navigation: the next control in the pressed direction, on the kinds of layout the TV pages have.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { direction, isBackKey, nextFocus, sameAgain } from '../src/tv/spatial.js';

const rect = (left, top, width, height, more = {}) => ({ left, top, right: left + width, bottom: top + height, ...more });

// Two rail items on the left, then a row of two posters (each with an anchor on its corner and a button
// under it; the second has no button), then one poster in the next row.
const page = {
  rail1: rect(20, 100, 60, 60, { rail: true }),
  rail2: rect(20, 180, 60, 60, { rail: true, current: true }),
  poster1: rect(100, 200, 230, 400),
  anchor1: rect(266, 202, 62, 62),
  button1: rect(100, 610, 230, 50),
  poster2: rect(360, 200, 230, 400),
  anchor2: rect(526, 202, 62, 62),
  below: rect(100, 750, 230, 400),
};
const names = Object.keys(page);
const go = (from, dir) => {
  const rest = names.filter((n) => n !== from);
  const i = nextFocus(page[from], rest.map((n) => page[n]), dir);
  return i < 0 ? null : rest[i];
};

test('left and right walk a row and stop at its right end', () => {
  assert.equal(go('poster1', 'right'), 'poster2');
  assert.equal(go('poster2', 'left'), 'poster1');
  assert.equal(go('poster2', 'right'), null);
  // Nothing beside the button: the second poster has none, and the posters are higher up.
  assert.equal(go('button1', 'right'), null);
});

test('down goes through the controls under a poster to the next row', () => {
  assert.equal(go('poster1', 'down'), 'button1');
  assert.equal(go('button1', 'down'), 'below');
  assert.equal(go('below', 'up'), 'button1');
  assert.equal(go('button1', 'up'), 'poster1');
});

test('a control laid over a poster is reached with up and left with down', () => {
  assert.equal(go('poster1', 'up'), 'anchor1');
  assert.equal(go('anchor1', 'down'), 'poster1');
  assert.equal(go('anchor1', 'right'), 'poster2');
  // Someone else's overlay is not a stop on the way: not up from a neighbour without one, nor from below.
  assert.equal(nextFocus(page.poster2, [page.poster1, page.anchor1, page.rail2], 'up'), -1);
  assert.equal(go('below', 'up'), 'button1');
});

test('left from a left-most control enters the rail on the open page', () => {
  assert.equal(go('poster1', 'left'), 'rail2');
  assert.equal(go('button1', 'left'), 'rail2');
  assert.equal(go('below', 'left'), 'rail2');
  assert.equal(go('anchor1', 'left'), 'rail2');
});

test('up and down never lead between the page and the rail', () => {
  assert.equal(go('anchor1', 'up'), null);
  assert.equal(go('below', 'down'), null);
  assert.equal(go('rail1', 'down'), 'rail2');
  assert.equal(go('rail2', 'up'), 'rail1');
  assert.equal(go('rail2', 'down'), null);
  assert.equal(go('rail1', 'up'), null);
  // Right is the page side's: it returns to where focus was.
  assert.equal(go('rail1', 'right'), null);
  assert.equal(go('rail1', 'left'), null);
});

test('a wide rail item lying over the page does not hide the controls under it', () => {
  const open = rect(0, 180, 300, 60, { rail: true });
  const under = rect(120, 190, 100, 40);
  assert.equal(nextFocus(rect(400, 190, 100, 40), [open, under], 'left'), 1);
});

// A title page: the button column on the left, the season list on the right, the rail.
const title = [
  rect(100, 400, 360, 70, { pane: 'column' }),
  rect(100, 490, 360, 70, { pane: 'column' }),
  rect(900, 60, 700, 100, { pane: 'list' }),
  rect(900, 480, 700, 100, { pane: 'list' }),
  rect(20, 500, 60, 60, { rail: true, current: true }),
];
const at = (from, dir, rects = title) => {
  const rest = rects.filter((_, i) => i !== from);
  const i = nextFocus(rects[from], rest, dir);
  return i < 0 ? null : rects.indexOf(rest[i]);
};

test('right from the column enters the season list and left returns', () => {
  // Also from a button that no season row is level with.
  assert.equal(at(1, 'right'), 2);
  assert.equal(at(2, 'left'), 0);
  const crossed = title.map((r, i) => (i === 1 ? { ...r, current: true } : r));
  assert.equal(at(3, 'left', crossed), 1);
});

test('up and down stay inside the column or the list', () => {
  assert.equal(at(0, 'down'), 1);
  assert.equal(at(1, 'down'), null);
  assert.equal(at(2, 'down'), 3);
  assert.equal(at(3, 'down'), null);
  assert.equal(at(2, 'up'), null);
  assert.equal(at(0, 'left'), 4);
});

test('a rebuilt page finds the same title in the same row, not a nearer copy in another', () => {
  const was = rect(900, 600, 200, 300);
  const rows = [rect(880, 200, 200, 300), rect(100, 600, 200, 300)];
  assert.equal(sameAgain(rows, was), 1);
  assert.equal(sameAgain([], was), -1);
});

test('arrow and back keys, including Fire TV key codes', () => {
  assert.equal(direction({ key: 'ArrowLeft', keyCode: 37 }), 'left');
  assert.equal(direction({ key: 'Unidentified', keyCode: 40 }), 'down');
  assert.equal(direction({ key: 'a', keyCode: 65 }), null);
  for (const key of ['Escape', 'GoBack', 'BrowserBack']) assert.equal(isBackKey({ key, keyCode: 0 }), true);
  assert.equal(isBackKey({ key: 'Unidentified', keyCode: 4 }), true);
  assert.equal(isBackKey({ key: 'Backspace', keyCode: 8 }), false);
});

// A title page with a More like this row under the column and the list.
const withRow = [
  ...title,
  rect(100, 800, 200, 280, { pane: 'row' }),
  rect(320, 800, 200, 280, { pane: 'row' }),
  rect(540, 800, 200, 280, { pane: 'row' }),
];

test('down from the column or the list enters More like this, and up returns to where focus came from', () => {
  assert.equal(at(1, 'down', withRow), 5);
  assert.equal(at(3, 'down', withRow), 7);
  assert.equal(at(5, 'up', withRow), 1); // no memory: the column's last control
  const crossed = withRow.map((r, i) => (i === 3 ? { ...r, current: true } : r));
  assert.equal(at(7, 'up', crossed), 3);
});

test('inside More like this, sideways stays in the row and up/down never wander off', () => {
  assert.equal(at(5, 'right', withRow), 6);
  assert.equal(at(6, 'left', withRow), 5);
  assert.equal(at(7, 'right', withRow), null);
  assert.equal(at(5, 'down', withRow), null);
  // The column still hands "right" to the list, never to the row.
  assert.equal(at(1, 'right', withRow), 2);
  assert.equal(at(0, 'down', withRow), 1);
});
