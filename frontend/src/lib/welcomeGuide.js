// Welcome guide after the first sign-in: which app to watch on for the device in hand, the space line,
// and whether this device has seen the guide. Pure, plain JS so `node --test` can check it.
// Device detection is the install screen's (installGuide.js), so both screens agree on the device.
import { deviceOf } from './installGuide.js';

const SEEN_KEY = 'spyglass.welcome-seen';

export const SWIFTFIN_URL = 'https://apps.apple.com/app/swiftfin/id1604098728';
export const JELLYFIN_IOS_URL = 'https://apps.apple.com/app/jellyfin-mobile/id1480192618';
export const JELLYFIN_ANDROID_URL = 'https://play.google.com/store/apps/details?id=org.jellyfin.mobile';
export const TV_NOTE = 'Watching on a TV? Install Jellyfin on Fire TV or Android TV, or Swiftfin on Apple TV.';

function storage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/**
 * The app to watch on for this device: iPhone/iPad get Swiftfin (and the Jellyfin app named as the other
 * choice in `also`), Android gets Jellyfin, everything else (computers, TVs) the Jellyfin website at the
 * server address. `href` is null while that address is unknown.
 */
export function watchApp(ua = '', touchPoints = 0, serverUrl = '') {
  const device = deviceOf(ua, touchPoints);
  if (device === 'iphone' || device === 'ipad') {
    return {
      kind: 'swiftfin',
      name: 'Swiftfin',
      where: 'the App Store',
      href: SWIFTFIN_URL,
      apple: true,
      also: { name: 'the Jellyfin app', href: JELLYFIN_IOS_URL },
    };
  }
  if (device === 'android') {
    return { kind: 'jellyfin-android', name: 'Jellyfin', where: 'Google Play', href: JELLYFIN_ANDROID_URL, apple: false, also: null };
  }
  return { kind: 'web', name: 'the Jellyfin website', where: null, href: serverUrl || null, apple: false, also: null };
}

/**
 * The line above the server address on the last card. On a computer the address itself is the Jellyfin
 * website, which goes straight to sign-in; the phone and tablet apps ask for it.
 */
export function connectLine(app) {
  if (app.kind === 'web') return 'On this computer, open this address in your browser:';
  return `When ${app.name} asks for a server, enter:`;
}

/** "You have 50 GB of space", or how to get some when the budget is 0. */
export function spaceLine(budget) {
  if (!(budget > 0)) return 'You have no space yet. You can ask for some in Quarters.';
  return `You have ${(budget / 1e9).toFixed(0)} GB of space.`;
}

/** True once this device finished or skipped the guide. */
export function welcomeSeen(store = storage()) {
  try {
    return store?.getItem(SEEN_KEY) === '1';
  } catch {
    return false;
  }
}

/** Remember that the guide was finished or skipped. Without storage it is simply shown again next time. */
export function markWelcomeSeen(store = storage()) {
  try {
    store?.setItem(SEEN_KEY, '1');
  } catch {
    // Private mode or storage switched off: nothing to keep.
  }
}
