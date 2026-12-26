// Guided install: which way this device adds Spyglass to its home screen, and the steps to show.
// Pure: it takes the user agent, touch points, the standalone flag and whether the browser offered its own
// install prompt, so `node --test` can check it with plain strings. Plain JS for the same reason.

const SKIP_KEY = 'spyglass.install-skipped';

function storage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/** 'iphone', 'ipad', 'android', 'tv' or 'computer'. iPadOS Safari calls itself a Mac, so a touch Mac is an iPad. */
export function deviceOf(ua, touchPoints = 0) {
  if (/\bAFT[A-Z]|SmartTV|SMART-TV|GoogleTV|Android TV|BRAVIA|CrKey|Tizen|Web0S|\bTV\b/.test(ua)) return 'tv';
  if (/iPad/.test(ua) || (/Macintosh/.test(ua) && touchPoints > 1)) return 'ipad';
  if (/iPhone|iPod/.test(ua)) return 'iphone';
  if (/Android/.test(ua)) return 'android';
  return 'computer';
}

/** 'chrome', 'edge', 'firefox', 'in-app' (Instagram, Facebook, ...: no Safari token) or 'safari'. Apple devices only. */
export function appleBrowser(ua) {
  if (/CriOS\//.test(ua)) return 'chrome';
  if (/EdgiOS\//.test(ua)) return 'edge';
  if (/FxiOS\//.test(ua)) return 'firefox';
  if (!/Safari\//.test(ua)) return 'in-app';
  return 'safari';
}

/** Safari's major version from `Version/NN` (the `OS` number is frozen from iOS 26 on), or 0 if missing. */
export function safariVersion(ua) {
  const m = /Version\/(\d+)/.exec(ua);
  return m ? Number(m[1]) : 0;
}

/** True when the page runs as the installed app (or when the browser says so). */
export function isStandalone(win = globalThis.window) {
  try {
    return (
      win?.matchMedia?.('(display-mode: standalone)').matches === true || win?.navigator?.standalone === true
    );
  } catch {
    return false;
  }
}

/**
 * How this device installs Spyglass:
 * 'none' (already installed, a computer or a TV: never shown), 'android-prompt' (the browser's own prompt is
 * ready), 'android-wait' (no prompt yet, still waiting), 'android-menu', 'iphone-safari', 'ipad-safari',
 * 'apple-browser' (Chrome, Edge or Firefox on iPhone/iPad) or 'apple-in-app' (inside another app's browser).
 * `prompt` is 'available', 'waiting' or 'none' (waited about 3 seconds and nothing came).
 */
export function installMethod({ ua = '', touchPoints = 0, standalone = false, prompt = 'none' } = {}) {
  if (standalone) return 'none';
  const device = deviceOf(ua, touchPoints);
  if (device === 'android') {
    if (prompt === 'available') return 'android-prompt';
    return prompt === 'waiting' ? 'android-wait' : 'android-menu';
  }
  if (device !== 'iphone' && device !== 'ipad') return 'none';
  const browser = appleBrowser(ua);
  if (browser === 'in-app') return 'apple-in-app';
  if (browser !== 'safari') return 'apple-browser';
  return device === 'ipad' ? 'ipad-safari' : 'iphone-safari';
}

const BROWSER_NAMES = { chrome: 'Chrome', edge: 'Edge', firefox: 'Firefox' };

/**
 * The steps for a method, one per screen. `text` marks the words people look for on screen with **...**.
 * `icon` is the symbol to draw next to it ('share', 'add', 'more', 'menu', 'app' or null).
 * `arrow` points at Share where its spot is known: 'bottom' (iPhone Safari before 26), 'top-right' (iPad).
 */
export function installSteps(method, ua = '') {
  const modern = safariVersion(ua) >= 26;
  const addStep = { icon: 'add', text: 'Scroll down and tap **Add to Home Screen**.', arrow: null };
  const lastStep = { icon: 'app', text: 'Tap **Add**, then open Spyglass from the new icon.', arrow: null };
  switch (method) {
    case 'iphone-safari':
      return [
        modern
          ? { icon: 'more', text: 'Tap **•••**, then **Share**. If you already see **Share**, tap that.', arrow: null }
          : { icon: 'share', text: 'Tap **Share** at the bottom of the screen.', arrow: 'bottom' },
        addStep,
        lastStep,
      ];
    case 'ipad-safari':
      return [
        modern
          ? { icon: 'share', text: 'Tap **Share** at the top right. If you don’t see it, tap **•••**, then **Share**.', arrow: 'top-right' }
          : { icon: 'share', text: 'Tap **Share** at the top right.', arrow: 'top-right' },
        addStep,
        lastStep,
      ];
    case 'apple-browser': {
      const name = BROWSER_NAMES[appleBrowser(ua)] ?? 'your browser';
      return [
        { icon: 'share', text: `In ${name}, tap **Share** in the address bar, or open the menu and tap **Share**.`, arrow: null },
        addStep,
        lastStep,
      ];
    }
    case 'android-menu':
      return [
        { icon: 'menu', text: 'Open the browser menu (**⋮** or **☰**).', arrow: null },
        { icon: 'add', text: 'Tap **Add to Home screen** or **Install app**.', arrow: null },
        { icon: 'app', text: 'Tap **Install** or **Add**, then open Spyglass from your home screen.', arrow: null },
      ];
    default:
      return [];
  }
}

/** Splits step text into plain and bold parts: [{ text, bold }]. */
export function stepParts(text) {
  return text
    .split('**')
    .map((part, i) => ({ text: part, bold: i % 2 === 1 }))
    .filter((p) => p.text !== '');
}

/** True once someone chose "Continue in browser" on this device. */
export function installSkipped(store = storage()) {
  try {
    return store?.getItem(SKIP_KEY) === '1';
  } catch {
    return false;
  }
}

/** Remember "Continue in browser" on this device. Without storage it is simply shown again next time. */
export function skipInstall(store = storage()) {
  try {
    store?.setItem(SKIP_KEY, '1');
  } catch {
    // Private mode or storage switched off: nothing to keep.
  }
}
