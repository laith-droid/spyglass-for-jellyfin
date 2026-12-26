// holdFocus: a full-screen guide makes the rest of the page inert and gives focus back when it closes.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { holdFocus } from '../src/lib/holdFocus.js';

// Just enough of the DOM: parentElement, children, inert, focus.
function el(name, kids = []) {
  const node = { name, inert: false, isConnected: true, parentElement: null, children: kids, focused: 0 };
  node.focus = () => {
    node.focused += 1;
  };
  for (const kid of kids) kid.parentElement = node;
  return node;
}

function page() {
  const signOut = el('sign-out');
  const openLink = el('open-link');
  const header = el('header', [signOut]);
  const dialog = el('dialog');
  const main = el('main', [openLink, dialog]);
  const already = el('already-inert');
  already.inert = true;
  const app = el('app', [header, main]);
  const body = el('body', [app, already]);
  const html = el('html', [body]);
  return { html, body, app, header, main, dialog, openLink, signOut, already };
}

test('everything outside the guide is inert while it is open, then restored', () => {
  const p = page();
  const doc = { body: p.body, activeElement: p.openLink };
  const release = holdFocus(p.dialog, doc);
  assert.equal(p.openLink.inert, true);
  assert.equal(p.header.inert, true);
  assert.equal(p.dialog.inert, false);
  assert.equal(p.main.inert, false);
  assert.equal(p.app.inert, false);
  assert.equal(p.body.inert, false);
  release();
  assert.equal(p.openLink.inert, false);
  assert.equal(p.header.inert, false);
  // Inert before the guide opened: not ours to undo.
  assert.equal(p.already.inert, true);
});

test('closing gives focus back to the link that opened it', () => {
  const p = page();
  const release = holdFocus(p.dialog, { body: p.body, activeElement: p.openLink });
  release();
  assert.equal(p.openLink.focused, 1);
});

test('nothing to give focus back to: no error, and a link that is gone is not focused', () => {
  const p = page();
  assert.doesNotThrow(holdFocus(p.dialog, { body: p.body, activeElement: p.body }));
  assert.doesNotThrow(holdFocus(p.dialog, { body: p.body, activeElement: null }));
  p.openLink.isConnected = false;
  holdFocus(p.dialog, { body: p.body, activeElement: p.openLink })();
  assert.equal(p.openLink.focused, 0);
});
