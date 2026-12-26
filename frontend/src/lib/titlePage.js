// The title page under Spyglass: its address and the words for its facts.
// Plain JS so `node --test` can check it.

const KINDS = ['movie', 'series'];
const MAX_ID = 2 ** 31 - 1;

/** `#/spyglass/<kind>/<id>` for a movie (TMDB id) or show (TVDB id); null when the id is unusable. */
export function titlePath(kind, id) {
  if (!KINDS.includes(kind) || !Number.isInteger(id) || id < 1 || id > MAX_ID) return null;
  return `#/spyglass/${kind}/${id}`;
}

/** The title an address points at, or null for the search itself or anything malformed. */
export function parseTitlePath(hash) {
  const m = /^#\/?spyglass\/(movie|series)\/([1-9][0-9]{0,9})\/?$/.exec(hash ?? '');
  if (!m) return null;
  const id = Number(m[2]);
  return id <= MAX_ID ? { kind: m[1], id } : null;
}

/** Where a Log entry leads: its link when that is a title page, else null (the entry is not a link). */
export function entryLink(entry) {
  return parseTitlePath(entry.link) ? entry.link : null;
}

/** "2 h 35 min", "45 min"; null when unknown. */
export function runtimeWords(minutes) {
  if (!Number.isFinite(minutes) || minutes <= 0) return null;
  const h = Math.floor(minutes / 60);
  const m = Math.round(minutes % 60);
  if (!h) return `${m} min`;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/** The one line of facts, leaving out whatever is unknown. */
export function factsLine(t) {
  const facts = [];
  if (t.year > 0) facts.push(String(t.year));
  if (t.certification) facts.push(t.certification);
  if (t.kind === 'movie') {
    const runtime = runtimeWords(t.runtime ?? 0);
    if (runtime) facts.push(runtime);
  } else {
    const n = t.seasons?.length ?? 0;
    if (n) facts.push(n === 1 ? '1 season' : `${n} seasons`);
  }
  if (t.genres?.length) facts.push(t.genres.join(', '));
  if (t.studio) facts.push(t.studio);
  if (t.kind === 'series' && t.running === true) facts.push('Still running');
  if (t.kind === 'series' && t.running === false) facts.push('Ended');
  return facts;
}

const SOURCES = {
  imdb: { name: 'IMDb', unit: '/10' },
  tmdb: { name: 'TMDB', unit: '/10' },
  rottenTomatoes: { name: 'Rotten Tomatoes', short: 'RT', unit: '%' },
  metacritic: { name: 'Metacritic', unit: '/100' },
};

/** Named ratings above zero, e.g. { name: 'IMDb', value: '8.0', label: 'IMDb 8.0 out of 10' }. */
export function ratingWords(ratings) {
  const out = [];
  for (const r of ratings ?? []) {
    const source = SOURCES[r?.source];
    if (!source || !Number.isFinite(r.value) || r.value <= 0) continue;
    const ten = source.unit === '/10';
    const value = ten ? r.value.toFixed(1) : String(Math.round(r.value));
    const shown = source.unit === '%' ? `${value}%` : value;
    const label = `${source.name} ${value}${source.unit === '%' ? ' percent' : ` out of ${ten ? 10 : 100}`}`;
    out.push({ name: source.name, short: source.short ?? source.name, value: shown, label });
  }
  return out;
}

/** "8 episodes" only when the count is really known (not guessed); else null. */
export function episodeWords(season) {
  if (season.guessed || !(season.episodes > 0)) return null;
  return season.episodes === 1 ? '1 episode' : `${season.episodes} episodes`;
}
