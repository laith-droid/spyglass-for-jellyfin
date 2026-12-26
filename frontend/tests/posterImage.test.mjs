// posterImage: a poster must never depend on a load event that may already have happened.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { posterImage, SHOW_ANYWAY_MS } from '../src/lib/posterImage.js';

function fakeImg(over = {}) {
  const handlers = {};
  return {
    complete: false,
    naturalWidth: 0,
    currentSrc: '',
    addEventListener: (n, f) => (handlers[n] = f),
    removeEventListener: (n) => delete handlers[n],
    fire: (n) => handlers[n]?.(),
    handlers,
    ...over,
  };
}
function fakeTimers() {
  const t = { pending: null };
  t.setTimeout = (fn) => ((t.pending = fn), 1);
  t.clearTimeout = () => {
    t.pending = null;
  };
  return t;
}
function setup(img, src = 'a.jpg') {
  const states = [];
  const timers = fakeTimers();
  const set = (s) => states.push(s);
  const action = posterImage(img, { src, set }, timers);
  return { states, timers, set, action };
}

test('an image already complete at mount is shown', () => {
  const { states } = setup(fakeImg({ complete: true, naturalWidth: 200, currentSrc: 'a.jpg' }));
  assert.deepEqual(states, ['loaded']);
});

test('a load event shows it, an error event marks it broken', () => {
  const a = fakeImg();
  const s1 = setup(a);
  a.fire('load');
  assert.deepEqual(s1.states, ['loaded']);
  const b = fakeImg();
  const s2 = setup(b);
  b.fire('error');
  assert.deepEqual(s2.states, ['broken']);
});

test('iOS lazy image (complete, width 0, not fetched yet) is not broken at mount', () => {
  const img = fakeImg({ complete: true, naturalWidth: 0, currentSrc: 'x' });
  const { states } = setup(img);
  assert.deepEqual(states, []);
  img.fire('load');
  assert.deepEqual(states, ['loaded']);
});

test('the timer only ever sets loaded, never broken', () => {
  const { states, timers } = setup(fakeImg({ complete: true, naturalWidth: 0, currentSrc: 'x' }));
  timers.pending();
  assert.deepEqual(states, ['loaded']);
});

test('src changing on a reused card resets and rechecks', () => {
  const img = fakeImg({ complete: true, naturalWidth: 200, currentSrc: 'a.jpg' });
  const { states, set, action } = setup(img);
  action.update({ src: 'b.jpg', set });
  assert.deepEqual(states, ['loaded', 'loading', 'loaded']);
  img.complete = false;
  img.naturalWidth = 0;
  action.update({ src: 'c.jpg', set });
  assert.equal(states.at(-1), 'loading');
  img.fire('load');
  assert.equal(states.at(-1), 'loaded');
});

test('broken, then a new src, then a successful load ends as loaded', () => {
  // The components drop the <img> (and destroy the action) once broken; a new src resets the state to
  // loading and a fresh <img> mounts a fresh action.
  const first = fakeImg();
  const states = [];
  const set = (s) => states.push(s);
  const a1 = posterImage(first, { src: 'a.jpg', set }, fakeTimers());
  first.fire('error');
  a1.destroy();
  set('loading');
  const second = fakeImg({ complete: true, naturalWidth: 200, currentSrc: 'b.jpg' });
  posterImage(second, { src: 'b.jpg', set }, fakeTimers());
  assert.deepEqual(states, ['broken', 'loading', 'loaded']);
});

test('same src does nothing', () => {
  const { states, set, action } = setup(fakeImg());
  action.update({ src: 'a.jpg', set });
  assert.deepEqual(states, []);
});

test('after the timeout the image is shown anyway', () => {
  assert.equal(SHOW_ANYWAY_MS, 1500);
  const { states, timers } = setup(fakeImg());
  assert.deepEqual(states, []);
  timers.pending();
  assert.deepEqual(states, ['loaded']);
});

test('destroy stops the timer and listeners', () => {
  const img = fakeImg();
  const { timers, action } = setup(img);
  action.destroy();
  assert.equal(timers.pending, null);
  assert.deepEqual(Object.keys(img.handlers), []);
});
