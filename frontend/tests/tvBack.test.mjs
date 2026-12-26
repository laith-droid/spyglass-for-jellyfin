// window.spyglassBack: true whenever the app handled Back itself, false only once Close was chosen.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { handleBack } from '../src/tv/tvBack.js';

/** A pretend page with some levels open; `log` records what Back did. */
function page({ dialog = false, subPage = false, panel = false, rail = true } = {}) {
  const state = { dialog, subPage, panel, inRail: false, asked: false, leaving: false };
  const log = [];
  const take = (key, name) => {
    if (!state[key]) return false;
    state[key] = false;
    log.push(name);
    return true;
  };
  const ui = {
    leaving: () => state.leaving,
    closeDialog: () => take('dialog', 'dialog'),
    inRail: () => state.inRail,
    historyBack: () => take('subPage', 'page'),
    pressBack: () => take('panel', 'panel'),
    openRail: () => {
      if (!rail) return false;
      state.inRail = true;
      log.push('rail');
      return true;
    },
    askClose: () => {
      state.dialog = true;
      log.push('ask');
    },
  };
  return { ui, state, log };
}

test('Back steps out one level at a time: sheet, title page, content, rail, then asks', () => {
  const { ui, log } = page({ dialog: true, subPage: true });
  for (let i = 0; i < 4; i++) assert.equal(handleBack(ui), true);
  assert.deepEqual(log, ['dialog', 'page', 'rail', 'ask']);
  // Back again closes the question (Cancel), and never the app.
  assert.equal(handleBack(ui), true);
  assert.equal(log.at(-1), 'dialog');
});

test('an open panel closes before focus goes to the rail', () => {
  const { ui, log } = page({ panel: true });
  handleBack(ui);
  handleBack(ui);
  assert.deepEqual(log, ['panel', 'rail']);
});

test('from the rail, Back asks even with a title page underneath', () => {
  const { ui, state, log } = page({ subPage: true });
  state.inRail = true;
  assert.equal(handleBack(ui), true);
  assert.deepEqual(log, ['ask']);
});

test('a screen with no rail asks straight away', () => {
  const { ui, log } = page({ rail: false });
  assert.equal(handleBack(ui), true);
  assert.deepEqual(log, ['ask']);
});

test('only after Close does Back answer false, so the shell may close', () => {
  const { ui, state, log } = page({ dialog: true });
  state.leaving = true;
  assert.equal(handleBack(ui), false);
  assert.deepEqual(log, []);
});
