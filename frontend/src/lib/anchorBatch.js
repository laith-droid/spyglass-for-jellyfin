// Anchor states for a whole list of posters in one read, and the same title kept in step wherever it is
// shown. Plain JS so `node --test` can check it. Keys are "movie:<tmdb id>" or "series:<tvdb id>".

/** The most titles one read may ask for (the server's limit). */
export const BATCH_MAX = 500;

/**
 * A loader for one key: every key asked for in the same tick (a list mounting) goes out as one `fetchMany`
 * call, each once. Nothing is kept between batches, so a later list reads fresh.
 */
export function createAnchorBatch(fetchMany) {
  let waiting = new Map();

  async function send(batch) {
    try {
      const states = await fetchMany([...batch.keys()]);
      for (const [key, entry] of batch) entry.resolve(states[key]);
    } catch (e) {
      for (const entry of batch.values()) entry.reject(e);
    }
  }

  function flush() {
    const all = [...waiting];
    waiting = new Map();
    for (let i = 0; i < all.length; i += BATCH_MAX) send(new Map(all.slice(i, i + BATCH_MAX)));
  }

  return function load(key) {
    let entry = waiting.get(key);
    if (!entry) {
      if (waiting.size === 0) queueMicrotask(flush);
      entry = {};
      entry.promise = new Promise((resolve, reject) => Object.assign(entry, { resolve, reject }));
      waiting.set(key, entry);
    }
    return entry.promise;
  };
}

const listeners = new Set();

/** Tell every anchor on screen that `key` now has this state. */
export function anchorChanged(key, state) {
  for (const listener of listeners) listener(key, state);
}

/** Listen for changes; returns the function that stops listening. */
export function onAnchorChange(listener) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
