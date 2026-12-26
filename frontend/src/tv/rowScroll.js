// TV mode: a poster row slides on a transform track instead of scrolling, so held arrows stay smooth on weak
// hardware. These are the numbers; tvNav.ts applies them (the row's `--tv-x`, in px, shifts its items left).

/** Row selectors: sideways rows of posters. Keep in step with tv.css. */
export const ROW_SELECTOR = '.recent-row, .picked-row, .similar-row';

/**
 * Where the row's track should sit so the item at itemLeft..itemLeft+itemWidth is fully in view.
 * Moves as little as possible; the first item snaps to the start, and the track never passes its ends.
 */
export function trackOffset({ x, itemLeft, itemWidth, viewWidth, contentWidth, pad = 0, first = false }) {
  const max = Math.max(0, contentWidth - viewWidth);
  if (first) return 0;
  let want = x;
  if (itemLeft - pad < want) want = itemLeft - pad;
  else if (itemLeft + itemWidth + pad > want + viewWidth) want = itemLeft + itemWidth + pad - viewWidth;
  return Math.round(Math.min(max, Math.max(0, want)));
}
