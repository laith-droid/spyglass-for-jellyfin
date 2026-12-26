// Pure maths for StorageBar, kept in plain JS so `node --test` can check it without a TS loader.

/**
 * Widths (in percent) of the movie, TV, reserved and ghost segments. `reserved` is requests still
 * on their way; they count as used, as in the server's budget check. When the total is larger
 * than the budget, every segment is scaled down so the bar is exactly full instead of overflowing.
 * @param {number} movies @param {number} tv @param {number} pending @param {number} budget
 * @param {number} [reserved]
 */
export function barSegments(movies, tv, pending, budget, reserved = 0) {
  const used = movies + tv + reserved;
  const total = used + pending;
  const full = Math.max(total, budget);
  const pct = (/** @type {number} */ b) => (full > 0 ? (b / full) * 100 : 0);
  return {
    movies: pct(movies),
    tv: pct(tv),
    reserved: pct(reserved),
    pending: pct(pending),
    over: used > budget,
    wouldExceed: total > budget,
    overBy: Math.max(0, used - budget),
  };
}

/** @param {number} bytes */
export function formatGB(bytes) {
  return `${(bytes / 1e9).toFixed(0)} GB`;
}
