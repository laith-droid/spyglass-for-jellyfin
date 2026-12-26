// TV mode (Fire TV): when it is on. Plain JS so `node --test` can check it.

export const TV_KEY = 'spyglass.tv';

/** Fire TV devices, their WebView and Silk name an `AFT…` model in the user agent. */
export function isFireTv(ua) {
  return /\bAFT/.test(ua ?? '');
}

/**
 * `?tv=1` turns TV mode on and `?tv=0` off, and the choice is remembered on the device; without either,
 * the remembered choice wins, then the user agent. Storage that refuses (private mode) is just not used.
 */
export function detectTv({ ua, search, storage }) {
  const asked = new URLSearchParams(search ?? '').get('tv');
  if (asked === '1' || asked === '0') {
    try {
      storage?.setItem(TV_KEY, asked);
    } catch {
      /* not remembered */
    }
    return asked === '1';
  }
  let saved = null;
  try {
    saved = storage?.getItem(TV_KEY) ?? null;
  } catch {
    /* nothing remembered */
  }
  if (saved === '1' || saved === '0') return saved === '1';
  return isFireTv(ua);
}
