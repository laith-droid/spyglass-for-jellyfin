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

/**
 * Presses on an anchor, sent one at a time for each title so the server gets them in the order they were made.
 * `press` answers null when a newer press of the same title is waiting: that one settles what is shown.
 * The newest press gets `answer`, the last thing the server said during this run of presses (null if it
 * refused them all), `state`, which is that answer or else what was shown before the run, and `error` if the
 * newest press itself was refused.
 */
export function createAnchorPresses(send) {
  const runs = new Map();

  return function press(key, on, before) {
    let run = runs.get(key);
    if (!run) runs.set(key, (run = { tail: Promise.resolve(), newest: 0, state: before, answer: null }));
    const mine = ++run.newest;
    const result = run.tail.then(async () => {
      let error = null;
      try {
        run.state = run.answer = await send(key, on);
      } catch (e) {
        error = e;
      }
      if (mine !== run.newest) return null;
      runs.delete(key);
      return { state: run.state, answer: run.answer, error };
    });
    run.tail = result;
    return result;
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
