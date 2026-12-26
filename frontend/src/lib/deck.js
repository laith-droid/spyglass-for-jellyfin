// Words for the Deck cards. Plain JS so `node --test` can check it.

/** "just now", "5 min ago", "3 h ago", "yesterday", "4 days ago", "3 weeks ago". */
export function agoWords(iso, now = Date.now()) {
  const then = Date.parse(iso);
  if (!Number.isFinite(then)) return '';
  const minutes = Math.max(0, Math.round((now - then) / 60000));
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days === 1) return 'yesterday';
  if (days < 14) return `${days} days ago`;
  return `${Math.round(days / 7)} weeks ago`;
}

/** "Added by Ana · 3 h ago", or "New on the server · 3 h ago" when nobody asked for it. */
export function addedLine(card, now = Date.now()) {
  const who = card.added_by ? `Added by ${card.added_by}` : 'New on the server';
  const when = agoWords(card.added_at, now);
  return when ? `${who} · ${when}` : who;
}

/**
 * What a gold anchor goes on for a row in Quarters, or null: only what is on the server, a movie by its
 * TMDB id, a season by its show's TVDB id.
 */
export function anchorTarget(onServer, isMovie, tmdbId, tvdbId) {
  const id = isMovie ? tmdbId : tvdbId;
  return onServer && id ? { kind: isMovie ? 'movie' : 'series', id } : null;
}

/** "1 anchor", "3 anchors". */
export function anchorWords(count) {
  return count === 1 ? '1 anchor' : `${count} anchors`;
}

/** What to say when giving (`on`) or taking back an anchor did not save; `reason` is the server's words. */
export function anchorFailed(on, reason) {
  return `${on ? 'Your anchor was not saved.' : 'Your anchor was not taken back.'} ${reason}`.trim();
}
