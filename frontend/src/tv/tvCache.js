// TV mode's memory: the Home rows kept on the device per account (shown at once on the next start, then
// refreshed), and the title lookups shared by the hero and the title page. Plain JS for `node --test`.

const HOME = 'spyglass.home.';
const LAST = 'spyglass.lastAccount';
const VERSION = 1;

/** The rows saved for `account`, or null. Anything unreadable counts as nothing saved. */
export function loadHome(storage, account) {
  try {
    const saved = JSON.parse(storage?.getItem(HOME + account) ?? 'null');
    const ok =
      saved?.version === VERSION &&
      ['trending', 'movies', 'shows'].every((row) => Array.isArray(saved.rows?.[row])) &&
      Array.isArray(saved.serviceRows);
    return ok ? saved : null;
  } catch {
    return null;
  }
}

export function saveHome(storage, account, { rows, serviceRows, backdrop = null }) {
  try {
    storage?.setItem(HOME + account, JSON.stringify({ version: VERSION, rows, serviceRows, backdrop }));
  } catch {
    /* full or refused: the next start just waits for the network */
  }
}

export function lastAccount(storage) {
  try {
    return storage?.getItem(LAST) ?? null;
  } catch {
    return null;
  }
}

export function rememberAccount(storage, account) {
  try {
    storage?.setItem(LAST, account);
  } catch {
    /* not remembered */
  }
}

/** Drop every account's saved rows (an account was removed or signed out); they are only a cache. */
export function forgetHomes(storage) {
  try {
    const keys = Array.from({ length: storage.length }, (_, i) => storage.key(i));
    for (const key of keys) if (key === LAST || key?.startsWith(HOME)) storage.removeItem(key);
  } catch {
    /* nothing kept */
  }
}

/**
 * Title lookups by "kind:id". `peek` answers what was last read, of any age; `load` asks again unless the
 * answer is younger than `freshMs`, and shares a lookup already on its way. Failures are not kept.
 */
export function createTitleCache(fetcher, { max = 30, freshMs = 30_000, now = Date.now } = {}) {
  const map = new Map();
  return {
    peek: (key) => map.get(key)?.value,
    load(key) {
      const known = map.get(key);
      if (known?.pending) return known.pending;
      if (known && now() - known.at < freshMs) return Promise.resolve(known.value);
      const entry = { value: known?.value, at: 0 };
      map.delete(key);
      map.set(key, entry);
      if (map.size > max) map.delete(map.keys().next().value);
      entry.pending = fetcher(key).then(
        (value) => {
          Object.assign(entry, { value, at: now(), pending: undefined });
          return value;
        },
        (error) => {
          if (map.get(key) === entry) map.delete(key);
          throw error;
        },
      );
      return entry.pending;
    },
    clear: () => map.clear(),
    /** `change` alters what a lookup would answer (a removal): once it settles, either way, ask again. */
    clearAfter: (change) => change.finally(() => map.clear()),
  };
}
