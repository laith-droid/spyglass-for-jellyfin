// Where "Play in Jellyfin" opens a title. Only iPhone and iPad have a choice: Swiftfin ('app', the value
// kept from before there were three) opens the title straight from a link; the Jellyfin app ('jellyfin')
// has no documented title link, so it only opens the app; or the website ('web'). Everyone else keeps
// the website. A web page cannot see which apps are installed, so the person picks once per device.
// Plain JS so `node --test` can check it.

const KEY = 'spyglass.play-target';
const TARGETS = ['app', 'jellyfin', 'web'];

/** Opens the official Jellyfin iPhone/iPad app (its bundle id as a link scheme), never a given title. */
export const JELLYFIN_APP_LINK = 'org.jellyfin.expo://';

function storage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/** iPhone or iPad. iPadOS Safari calls itself a Mac, so a Mac with a touch screen counts too. */
export function isAppleTouch(
  ua = globalThis.navigator?.userAgent ?? '',
  touchPoints = globalThis.navigator?.maxTouchPoints ?? 0,
) {
  return /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && touchPoints > 1);
}

/** The choice kept on this device, or null when there is none (or storage is unavailable). */
export function getPlayTarget(store = storage()) {
  try {
    const value = store?.getItem(KEY);
    return TARGETS.includes(value) ? value : null;
  } catch {
    return null;
  }
}

/** Keep the choice on this device. Without storage it is simply asked again next time. */
export function setPlayTarget(target, store = storage()) {
  try {
    store?.setItem(KEY, target);
  } catch {
    // Private mode or storage switched off: nothing to keep.
  }
}

/**
 * The link to open: the Swiftfin link when Swiftfin is chosen and the title has one, the Jellyfin app
 * when that is chosen and the title is on the server, else the website.
 */
export function playLink(hit, target) {
  if (target === 'app' && hit.app_url) return { href: hit.app_url, app: true };
  if (target === 'jellyfin' && hit.play_url) return { href: JELLYFIN_APP_LINK, app: true };
  return hit.play_url ? { href: hit.play_url, app: false } : null;
}

// TV mode (Fire TV): Play opens the Jellyfin Android TV app through an Android intent link, which the
// Spyglass TV shell hands to Android. The activity is named, so no intent filter is needed. The app opens
// the title named by the `ItemId` extra when it is a dashed UUID.
const TV_APP = 'org.jellyfin.androidtv';
const TV_INTENT =
  `intent://#Intent;action=android.intent.action.MAIN;package=${TV_APP};` +
  `component=${TV_APP}/.ui.startup.StartupActivity`;
const ITEM_ID = /[?&]id=([0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:&|$)/i;

// Jellyfin's API leaves the dashes out of an id; the TV app only reads it written 8-4-4-4-12.
const uuid = (id) => id.replace(/-/g, '').replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5');

/** The TV app link: to the title when its Jellyfin id can be read, else just the app; null when not on the server. */
export function tvPlayLink(hit) {
  if (!hit.play_url) return null;
  const id = ITEM_ID.exec(hit.play_url)?.[1];
  return { href: `${TV_INTENT}${id ? `;S.ItemId=${uuid(id)}` : ''};end`, app: true };
}
