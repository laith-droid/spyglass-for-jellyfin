// welcomeGuide: each device gets its own app to watch on, through the install screen's detection.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  JELLYFIN_ANDROID_URL,
  JELLYFIN_IOS_URL,
  SWIFTFIN_URL,
  connectLine,
  markWelcomeSeen,
  spaceLine,
  watchApp,
  welcomeSeen,
} from '../src/lib/welcomeGuide.js';

const IPHONE =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1';
// iPadOS Safari calls itself a Mac; only touch points give it away.
const IPAD_OS =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15';
const ANDROID_PHONE =
  'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.6478.71 Mobile Safari/537.36';
const ANDROID_TABLET =
  'Mozilla/5.0 (Linux; Android 13; SM-X710) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.6478.71 Safari/537.36';
const WINDOWS =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36';
const SERVER = 'https://watch.example.invalid';

function memoryStore() {
  const data = new Map();
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)) };
}

test('iPhone and iPad get Swiftfin from the App Store', () => {
  for (const [ua, touch] of [[IPHONE, 5], [IPAD_OS, 5]]) {
    const app = watchApp(ua, touch, SERVER);
    assert.equal(app.kind, 'swiftfin');
    assert.equal(app.href, SWIFTFIN_URL);
    assert.equal(app.apple, true);
    assert.equal(app.also.href, JELLYFIN_IOS_URL);
  }
  assert.match(JELLYFIN_IOS_URL, /id1480192618$/);
});

test('only iPhone and iPad name a second app', () => {
  assert.equal(watchApp(ANDROID_PHONE, 5, SERVER).also, null);
  assert.equal(watchApp(WINDOWS, 0, SERVER).also, null);
});

test('Android phones and tablets get Jellyfin from Google Play', () => {
  for (const ua of [ANDROID_PHONE, ANDROID_TABLET]) {
    const app = watchApp(ua, 5, SERVER);
    assert.equal(app.kind, 'jellyfin-android');
    assert.equal(app.href, JELLYFIN_ANDROID_URL);
    assert.equal(app.apple, false);
  }
});

test('computers (and a Mac without touch) get the Jellyfin website at the server address', () => {
  for (const ua of [WINDOWS, IPAD_OS]) {
    const app = watchApp(ua, 0, SERVER);
    assert.equal(app.kind, 'web');
    assert.equal(app.href, SERVER);
    assert.equal(app.apple, false);
  }
  assert.equal(watchApp(WINDOWS, 0, '').href, null);
});

test('a computer opens the address itself; phones and tablets enter it when their app asks', () => {
  assert.equal(connectLine(watchApp(WINDOWS, 0, SERVER)), 'On this computer, open this address in your browser:');
  assert.doesNotMatch(connectLine(watchApp(WINDOWS, 0, SERVER)), /asks for a server/);
  assert.equal(connectLine(watchApp(IPHONE, 5, SERVER)), 'When Swiftfin asks for a server, enter:');
  assert.equal(connectLine(watchApp(ANDROID_PHONE, 5, SERVER)), 'When Jellyfin asks for a server, enter:');
});

test('the space line says the budget, or how to get some', () => {
  assert.equal(spaceLine(50e9), 'You have 50 GB of space.');
  assert.equal(spaceLine(0), 'You have no space yet. You can ask for some in Quarters.');
});

test('seen is kept per device; without storage it is simply shown again', () => {
  const store = memoryStore();
  assert.equal(welcomeSeen(store), false);
  markWelcomeSeen(store);
  assert.equal(welcomeSeen(store), true);
  assert.equal(welcomeSeen(null), false);
  const broken = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('denied'); } };
  assert.doesNotThrow(() => markWelcomeSeen(broken));
  assert.equal(welcomeSeen(broken), false);
});
