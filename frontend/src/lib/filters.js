// Search filters and the person page's address. Plain JS so `node --test` can check it.

const MAX_ID = 2 ** 31 - 1;

/** The filter sheet with everything off. */
export const NO_FILTERS = Object.freeze({
  type: 'both',
  genre: '',
  yearFrom: '',
  yearTo: '',
  minRating: '',
  runtime: '',
  language: '',
  availability: 'all',
});

// Runtime choices → minutes the server is asked for (0: no limit on that side).
export const RUNTIMES = {
  short: { min: 0, max: 90 },
  medium: { min: 90, max: 120 },
  long: { min: 120, max: 0 },
};

function year(value) {
  const n = Number(value);
  return value !== '' && value != null && Number.isInteger(n) && n >= 1900 && n <= 2100 ? n : null;
}

/** The query string the API takes for these filters ("" when none is set). Unusable values are left out. */
export function filterQuery(f) {
  const q = new URLSearchParams();
  if (f.type === 'movie' || f.type === 'tv' || f.type === 'person') q.set('type', f.type);
  if (f.genre) q.set('genre', f.genre);
  let from = year(f.yearFrom);
  let to = year(f.yearTo);
  // A range typed back to front still means "between the two".
  if (from !== null && to !== null && to < from) [from, to] = [to, from];
  if (from !== null) q.set('year_from', String(from));
  if (to !== null) q.set('year_to', String(to));
  const rating = Number(f.minRating);
  if (f.minRating !== '' && f.minRating != null && rating > 0 && rating <= 10) q.set('min_rating', String(rating));
  const runtime = RUNTIMES[f.runtime];
  if (runtime?.min) q.set('runtime_min', String(runtime.min));
  if (runtime?.max) q.set('runtime_max', String(runtime.max));
  if (/^[a-z]{2,3}$/.test(f.language ?? '')) q.set('language', f.language);
  if (f.availability === 'server' || f.availability === 'request') q.set('availability', f.availability);
  return q.toString();
}

/** How many filters are set, for the badge on the Filters button (a year range or a runtime counts once). */
export function activeCount(f) {
  const q = new URLSearchParams(filterQuery(f));
  const names = [...q.keys()].map((k) => (k.startsWith('year_') ? 'year' : k.startsWith('runtime_') ? 'runtime' : k));
  return new Set(names).size;
}

/** `#/spyglass/person/<id>` for an actor or director (TMDB id); null when the id is unusable. */
export function personPath(id) {
  return Number.isInteger(id) && id >= 1 && id <= MAX_ID ? `#/spyglass/person/${id}` : null;
}

/** The person an address points at (their TMDB id), or null for anything else. */
export function parsePersonPath(hash) {
  const m = /^#\/?spyglass\/person\/([1-9][0-9]{0,9})\/?$/.exec(hash ?? '');
  if (!m) return null;
  const id = Number(m[1]);
  return id <= MAX_ID ? id : null;
}
