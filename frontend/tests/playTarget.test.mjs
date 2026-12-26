// playTarget: iPhone/iPad choose once between Swiftfin, the Jellyfin app and the website; everyone else
// keeps the website.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { JELLYFIN_APP_LINK, getPlayTarget, isAppleTouch, playLink, setPlayTarget, tvPlayLink } from '../src/lib/playTarget.js';

const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148';
const IPAD_OS = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15';
const ANDROID = 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/126.0 Mobile Safari/537.36';
const WINDOWS = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36';

function memoryStore() {
  const data = new Map();
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)) };
}

test('iPhone and iPad are asked; iPadOS calling itself a Mac counts when it has touch', () => {
  assert.equal(isAppleTouch(IPHONE, 5), true);
  assert.equal(isAppleTouch(IPAD_OS, 5), true);
  assert.equal(isAppleTouch(IPAD_OS, 0), false); // a real Mac
});

test('Android and desktop are never asked', () => {
  assert.equal(isAppleTouch(ANDROID, 5), false);
  assert.equal(isAppleTouch(WINDOWS, 0), false);
});

test('the choice is kept and read back, like after a reload', () => {
  const store = memoryStore();
  assert.equal(getPlayTarget(store), null);
  setPlayTarget('app', store);
  assert.equal(getPlayTarget(store), 'app');
  setPlayTarget('web', store);
  assert.equal(getPlayTarget(store), 'web');
});

test('no storage, or storage that throws: just ask again', () => {
  const broken = {
    getItem() { throw new Error('denied'); },
    setItem() { throw new Error('denied'); },
  };
  assert.doesNotThrow(() => setPlayTarget('app', broken));
  assert.equal(getPlayTarget(broken), null);
  assert.equal(getPlayTarget(null), null);
});

test('a stored value that is not a choice is ignored', () => {
  const store = memoryStore();
  store.setItem('spyglass.play-target', 'vlc');
  assert.equal(getPlayTarget(store), null);
});

test('the Jellyfin app is a third choice; picks saved before it existed still read back', () => {
  const store = memoryStore();
  setPlayTarget('jellyfin', store);
  assert.equal(getPlayTarget(store), 'jellyfin');
  // Saved by an older version, straight into storage.
  for (const old of ['app', 'web']) {
    store.setItem('spyglass.play-target', old);
    assert.equal(getPlayTarget(store), old);
  }
});

test('the Jellyfin app choice only opens the app, in the same window', () => {
  const hit = { play_url: 'https://media.example/web/#/details?id=x1', app_url: 'swiftfin://s1/u1/item/x1' };
  assert.equal(JELLYFIN_APP_LINK, 'org.jellyfin.expo://');
  assert.deepEqual(playLink(hit, 'jellyfin'), { href: JELLYFIN_APP_LINK, app: true });
  assert.doesNotMatch(playLink(hit, 'jellyfin').href, /x1/); // never a title link
  // Not on the server: nothing to play.
  assert.equal(playLink({ play_url: null, app_url: null }, 'jellyfin'), null);
});

test('the link follows the choice', () => {
  const hit = { play_url: 'https://media.example/web/#/details?id=x1', app_url: 'swiftfin://s1/u1/item/x1' };
  assert.deepEqual(playLink(hit, 'app'), { href: 'swiftfin://s1/u1/item/x1', app: true });
  assert.deepEqual(playLink(hit, 'web'), { href: hit.play_url, app: false });
  // No app link from the server: the website still works.
  assert.deepEqual(playLink({ ...hit, app_url: null }, 'app'), { href: hit.play_url, app: false });
  assert.equal(playLink({ play_url: null, app_url: null }, 'web'), null);
});

const TV_APP_LINK =
  'intent://#Intent;action=android.intent.action.MAIN;package=org.jellyfin.androidtv;' +
  'component=org.jellyfin.androidtv/.ui.startup.StartupActivity';
const details = (id) => ({ play_url: `https://media.example/web/#/details?id=${id}`, app_url: null });

test('TV: the link names the Jellyfin Android TV app and the item', () => {
  const id = '01234567-89ab-cdef-0123-456789abcdef';
  assert.deepEqual(tvPlayLink(details(id)), { href: `${TV_APP_LINK};S.ItemId=${id};end`, app: true });
});

test("TV: Jellyfin's 32 hex characters reach the app as a dashed UUID", () => {
  const href = tvPlayLink(details('0123456789abcdef0123456789abcdef')).href;
  assert.equal(href, `${TV_APP_LINK};S.ItemId=01234567-89ab-cdef-0123-456789abcdef;end`);
});

test('TV: without a usable item id it only launches the app, and nothing else gets into the link', () => {
  for (const id of ['', 'x1', '0123456789abcdef0123456789abcdef%3Bend', '0123456789abcdef0123456789abcdef;S.x=1']) {
    assert.deepEqual(tvPlayLink(details(id)), { href: `${TV_APP_LINK};end`, app: true });
  }
});

test('TV: not on the server, nothing to play', () => {
  assert.equal(tvPlayLink({ play_url: null, app_url: null }), null);
});
