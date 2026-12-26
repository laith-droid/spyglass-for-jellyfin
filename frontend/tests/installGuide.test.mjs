// installGuide: which install steps each device gets, checked with real user agent strings.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  appleBrowser,
  deviceOf,
  installMethod,
  installSkipped,
  installSteps,
  isStandalone,
  safariVersion,
  skipInstall,
  stepParts,
} from '../src/lib/installGuide.js';

const UA = {
  iphoneSafari18:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1',
  // Safari 26: the OS number stays frozen at 18_6, only Version/ moves.
  iphoneSafari26:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1',
  // iPadOS Safari asks for the desktop site: it calls itself a Mac and only touch points give it away.
  ipadSafari:
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15',
  ipadSafari26:
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15',
  ipadMobileSite:
    'Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1',
  iphoneChrome:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/126.0.6478.54 Mobile/15E148 Safari/604.1',
  iphoneEdge:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 EdgiOS/126.2592.56 Mobile/15E148 Safari/605.1.15',
  iphoneFirefox:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) FxiOS/127.0 Mobile/15E148 Safari/605.1.15',
  ipadChrome:
    'Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/126.0.6478.54 Mobile/15E148 Safari/604.1',
  iphoneInstagram:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 337.0.3.23.54 (iPhone14,5; iOS 17_5; en_US; en; scale=3.00; 1170x2532; 618023787)',
  iphoneFacebook:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 [FBAN/FBIOS;FBAV/470.0.0.37.106;FBBV/602347000;FBDV/iPhone14,5;FBMD/iPhone;FBSN/iOS;FBSV/17.5;FBSS/3;FBCR/;FBID/phone;FBLC/en_US;FBOP/80]',
  androidChrome:
    'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36',
  androidSamsung:
    'Mozilla/5.0 (Linux; Android 14; SAMSUNG SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/25.0 Chrome/121.0.0.0 Mobile Safari/537.36',
  fireTvSilk:
    'Mozilla/5.0 (Linux; Android 9; AFTMM) AppleWebKit/537.36 (KHTML, like Gecko) Silk/118.4.1 like Chrome/118.0.5993.144 Safari/537.36',
  windowsTouch:
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0',
  mac: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15',
};

const method = (ua, touchPoints, extra = {}) => installMethod({ ua, touchPoints, ...extra });

test('Android with the browser prompt gets the one-button install', () => {
  assert.equal(method(UA.androidChrome, 5, { prompt: 'available' }), 'android-prompt');
  assert.deepEqual(installSteps('android-prompt'), []);
});

test('Android waits for the prompt, then falls back to the menu steps', () => {
  assert.equal(method(UA.androidChrome, 5, { prompt: 'waiting' }), 'android-wait');
  assert.equal(method(UA.androidChrome, 5, { prompt: 'none' }), 'android-menu');
  assert.equal(method(UA.androidSamsung, 5, { prompt: 'none' }), 'android-menu');
  const text = installSteps('android-menu').map((s) => s.text).join(' ');
  assert.match(text, /Add to Home screen/);
  assert.match(text, /Install app/);
});

test('iPhone Safari before 26: Share at the bottom, with an arrow', () => {
  assert.equal(method(UA.iphoneSafari18, 5), 'iphone-safari');
  const steps = installSteps('iphone-safari', UA.iphoneSafari18);
  assert.equal(steps.length, 3);
  assert.equal(steps[0].icon, 'share');
  assert.equal(steps[0].arrow, 'bottom');
  assert.match(steps[1].text, /Add to Home Screen/);
  assert.match(steps[2].text, /\*\*Add\*\*/);
});

test('iPhone Safari 26 (Version/26, OS number frozen): ••• then Share, no arrow at a guessed spot', () => {
  assert.equal(safariVersion(UA.iphoneSafari26), 26);
  assert.equal(method(UA.iphoneSafari26, 5), 'iphone-safari');
  const steps = installSteps('iphone-safari', UA.iphoneSafari26);
  assert.equal(steps[0].icon, 'more');
  assert.equal(steps[0].arrow, null);
  assert.match(steps[0].text, /•••/);
  assert.match(steps[0].text, /If you already see \*\*Share\*\*, tap that/);
  assert.ok(steps.every((s) => s.arrow === null));
});

test('iPad Safari (calls itself a Mac, has touch): Share at the top right', () => {
  assert.equal(deviceOf(UA.ipadSafari, 5), 'ipad');
  assert.equal(method(UA.ipadSafari, 5), 'ipad-safari');
  assert.equal(method(UA.ipadMobileSite, 5), 'ipad-safari');
  const steps = installSteps('ipad-safari', UA.ipadSafari);
  assert.equal(steps[0].arrow, 'top-right');
  assert.match(steps[0].text, /top right/);
  assert.match(installSteps('ipad-safari', UA.ipadSafari26)[0].text, /•••/);
});

test('Chrome, Edge and Firefox on iPhone/iPad: Share in that browser, then Add to Home Screen', () => {
  for (const [ua, name] of [
    [UA.iphoneChrome, 'Chrome'],
    [UA.iphoneEdge, 'Edge'],
    [UA.iphoneFirefox, 'Firefox'],
    [UA.ipadChrome, 'Chrome'],
  ]) {
    assert.equal(method(ua, 5), 'apple-browser', name);
    const steps = installSteps('apple-browser', ua);
    assert.match(steps[0].text, new RegExp(`In ${name}, tap \\*\\*Share\\*\\*`));
    assert.match(steps[1].text, /Add to Home Screen/);
  }
  assert.equal(appleBrowser(UA.iphoneChrome), 'chrome');
});

test('inside another app (no Safari token): open in Safari first', () => {
  assert.equal(method(UA.iphoneInstagram, 5), 'apple-in-app');
  assert.equal(method(UA.iphoneFacebook, 5), 'apple-in-app');
});

test('never shown: installed app, computers, a Windows touch laptop, Fire TV', () => {
  assert.equal(method(UA.iphoneSafari18, 5, { standalone: true }), 'none');
  assert.equal(method(UA.androidChrome, 5, { standalone: true, prompt: 'available' }), 'none');
  assert.equal(method(UA.mac, 0), 'none');
  assert.equal(deviceOf(UA.windowsTouch, 10), 'computer');
  assert.equal(method(UA.windowsTouch, 10), 'none');
  assert.equal(deviceOf(UA.fireTvSilk, 0), 'tv');
  assert.equal(method(UA.fireTvSilk, 0, { prompt: 'available' }), 'none');
});

test('standalone is read from display-mode or navigator.standalone, and never throws', () => {
  const win = (matches, standalone) => ({ matchMedia: () => ({ matches }), navigator: { standalone } });
  assert.equal(isStandalone(win(true, undefined)), true);
  assert.equal(isStandalone(win(false, true)), true);
  assert.equal(isStandalone(win(false, undefined)), false);
  assert.equal(isStandalone(undefined), false);
  assert.equal(isStandalone({ matchMedia() { throw new Error('nope'); } }), false);
});

test('step text splits into plain and bold parts', () => {
  assert.deepEqual(stepParts('Tap **Share**, then **Add**.'), [
    { text: 'Tap ', bold: false },
    { text: 'Share', bold: true },
    { text: ', then ', bold: false },
    { text: 'Add', bold: true },
    { text: '.', bold: false },
  ]);
});

test('"Continue in browser" is remembered on the device, like after a reload', () => {
  const data = new Map();
  const store = { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)) };
  assert.equal(installSkipped(store), false);
  skipInstall(store);
  assert.equal(installSkipped(store), true);
  const broken = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); } };
  assert.doesNotThrow(() => skipInstall(broken));
  assert.equal(installSkipped(broken), false);
  assert.equal(installSkipped(null), false);
});
