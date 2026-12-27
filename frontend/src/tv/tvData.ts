// TV mode's loading ahead: while "Who's watching?" is up, the last account's saved pictures (and, if its
// session is still open, its rows) are fetched, so Home is there as soon as it is picked.
import { getDiscover, getMe, getTitle, type SearchHit, type SearchResults, type TitleDetails } from '../lib/api';
import { NO_FILTERS } from '../lib/filters.js';
import {
  createTitleCache,
  forgetHomes,
  lastAccount,
  loadHome,
  rememberAccount,
  saveHome,
  type SavedHome,
} from './tvCache.js';

type Row = 'trending' | 'movies' | 'shows';
const ROWS: Row[] = ['trending', 'movies', 'shows'];
// Rows fetched ahead are only used this soon after.
const AHEAD_MS = 60_000;
// About one screen of posters.
const AHEAD_POSTERS = 8;

function store(): Storage | null {
  try {
    return localStorage;
  } catch {
    return null;
  }
}

export const titles = createTitleCache<TitleDetails>((key) => {
  const [kind, id] = key.split(':') as ['movie' | 'series', string];
  return getTitle(kind, Number(id));
});

/** Fetch and decode a picture; false when it cannot be shown. */
export function decode(src: string): Promise<boolean> {
  const image = new Image();
  image.src = src;
  return image.decode().then(
    () => true,
    () => false,
  );
}

let account: string | null = null;
let ahead: { account: string; at: number; rows: Partial<Record<Row, Promise<SearchResults>>> } | null = null;

export function setAccount(id: string) {
  // What was looked up under another account's session is not this one's.
  if (id !== (account ?? lastAccount(store()))) {
    ahead = null;
    titles.clear();
  }
  account = id;
  rememberAccount(store(), id);
}

export function forget() {
  account = null;
  ahead = null;
  titles.clear();
  forgetHomes(store());
}

const titleKey = (hit: SearchHit | undefined) => {
  const id = hit?.kind === 'movie' ? hit.tmdb_id : hit?.tvdb_id;
  return hit && id ? `${hit.kind}:${id}` : '';
};

export const savedHome = () => (account ? loadHome(store(), account) : null);

export function keepHome(home: SavedHome) {
  if (!account) return;
  const backdrop = titles.peek(titleKey(home.rows.trending[0]))?.backdrop ?? null;
  saveHome(store(), account, { ...home, backdrop });
}

/** A row fetched while the picker was up, once; undefined when the page should ask itself. */
export function takeRow(row: Row) {
  if (!ahead || ahead.account !== account || Date.now() - ahead.at > AHEAD_MS) return undefined;
  const pending = ahead.rows[row];
  delete ahead.rows[row];
  return pending;
}

export async function preload() {
  const last = lastAccount(store());
  if (!last) return;
  const saved = loadHome(store(), last);
  for (const hit of saved?.rows.trending.slice(0, AHEAD_POSTERS) ?? []) if (hit.poster) decode(hit.poster);
  if (saved?.backdrop) decode(saved.backdrop);
  // Rows depend on who asks, so they are only fetched ahead while that account's session is the open one.
  const me = await getMe().catch(() => null);
  if (me?.jellyfin_id !== last || account) return;
  ahead = { account: last, at: Date.now(), rows: {} };
  for (const row of ROWS) {
    const pending = getDiscover(row, NO_FILTERS);
    // A failure is the page's to handle; this only stops it being "unhandled" before the page asks.
    pending.catch(() => {});
    ahead.rows[row] = pending;
  }
  const trending = await ahead.rows.trending?.catch(() => null);
  const first = titleKey(trending?.hits[0]);
  if (first)
    titles.load(first).then(
      (t) => void (t.backdrop && decode(t.backdrop)),
      () => {},
    );
}
