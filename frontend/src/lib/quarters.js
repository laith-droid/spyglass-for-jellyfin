// Quarters' one list: the guest's requests (their state) and owned titles (their size, Remove) joined, so a
// title shows once. Plain JS so `node --test` can check it.
import { formatGB } from './storageBar.js';

// What people care about first: moving, waiting, in trouble, done.
const ORDER = { downloading: 0, waiting: 1, queued: 2, failed: 3, ready: 4 };

const keyOf = (movie, r) => (movie ? `movie:${r.tmdb_id}` : `season:${r.tvdb_id}:${r.season_number}`);

/**
 * One row per title, in the order above and otherwise newest first. A request without an owned title (its add
 * failed) has no `owned_id`, so no Remove. An owned title without a request counts as ready once it has files.
 */
export function quarterRows(requests, items) {
  const owned = new Map((items ?? []).map((i) => [keyOf(i.kind === 'movie', i), i]));
  const row = (key, r, item, movie, state) => ({
    key,
    movie,
    title: r.title,
    season_number: r.season_number,
    tmdb_id: r.tmdb_id,
    tvdb_id: r.tvdb_id,
    state,
    progress: r.progress ?? null,
    owned_id: item?.id ?? null,
    size: item?.size ?? 0,
    estimate: r.estimate ?? 0,
    play_url: r.play_url ?? item?.play_url ?? null,
    app_url: r.app_url ?? item?.app_url ?? null,
    thumb: r.poster_url ?? item?.poster_url ?? item?.poster ?? null,
    poster: item?.poster ?? r.poster_url ?? null,
  });
  const rows = [];
  const seen = new Set();
  // Newest first, so a repeated request for one title keeps the newest (the server already does this).
  for (const r of requests ?? []) {
    const movie = r.media_type === 'movie';
    const key = keyOf(movie, r);
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push(row(key, r, owned.get(key), movie, r.state));
    owned.delete(key);
  }
  // The server lists owned titles oldest first.
  for (const [key, i] of [...owned].reverse()) {
    rows.push(row(key, i, i, i.kind === 'movie', i.size > 0 ? 'ready' : 'queued'));
  }
  return rows.sort((a, b) => ORDER[a.state] - ORDER[b.state]);
}

/** "9 GB" on disk, "about 9 GB" while it is on its way, '' when nothing useful is known. */
export function sizeWords(row) {
  if (row.size > 0) return formatGB(row.size);
  const coming = row.state === 'queued' || row.state === 'downloading';
  return coming && row.estimate > 0 ? `about ${formatGB(row.estimate)}` : '';
}

/**
 * An owned title's bytes on disk as the server has them now, asked when Remove is opened: the page's own copy
 * can be old (a season gets its first episodes while it is still downloading). null when it cannot be read.
 */
export async function sizeNow(getLocker, id) {
  try {
    return (await getLocker()).find((i) => i.id === id)?.size ?? null;
  } catch {
    return null;
  }
}

/** What Remove will do, from `sizeNow`: undefined while it is being asked, null when it cannot be read. */
export function removeWords(size) {
  if (size === undefined) return 'Checking what is on the server…';
  if (size === null) {
    return 'Could not check what is on the server. Any files of this title are deleted and their space comes back to your quarters. This cannot be undone.';
  }
  if (size > 0) {
    return `The files are deleted from the server and ${formatGB(size)} comes back to your quarters. This cannot be undone.`;
  }
  return 'This cancels the request. The space set aside for it comes back to your quarters.';
}

/** The few words over a TV poster that is not ready yet; '' when it is. */
export function tileWords(row) {
  switch (row.state) {
    case 'downloading':
      return row.progress === null ? 'Downloading' : `Downloading ${row.progress}%`;
    case 'waiting':
      return 'Waiting for Jellyfin';
    case 'queued':
      return 'Looking for a copy';
    case 'failed':
      return 'No good copy yet';
    default:
      return '';
  }
}
