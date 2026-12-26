// Holding an arrow on the remote: key repeat. While it lasts, focus moves instantly (no smooth scroll, no
// hero change per step); the page catches up once the key is let go. Plain JS so `node --test` can check it.

/** Presses closer together than this (ms) count as a held key, even when the WebView sends no `repeat`. */
export const REPEAT_GAP = 150;
/** After this long (ms) without a press the key is considered released. */
export const SETTLE = 200;

/** Remembers the last press; `press` says whether this one belongs to a held key. */
export function createRepeat(gap = REPEAT_GAP) {
  let last = Number.NEGATIVE_INFINITY;
  return {
    press(now, repeat = false) {
      const fast = repeat || now - last < gap;
      last = now;
      return fast;
    },
  };
}
