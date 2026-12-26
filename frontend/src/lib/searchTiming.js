// Search timing: wait a short pause after the last keystroke, then ask; an answer that is no longer
// the latest query is ignored. The page shows its busy state at once (see Spyglass.svelte), so
// the screen reacts well inside the 400 ms response budget even when the API is slow.
export const DEBOUNCE_MS = 250;

/**
 * Returns `run(term, signal)` calls scheduled through `schedule(term)`; `schedule` returns a cancel
 * function. `onResult` only fires for the latest, not-cancelled query.
 */
// Wrapped: the browser's setTimeout throws "Illegal invocation" when called as a method of another object.
const browserTimers = {
  setTimeout: (fn, ms) => globalThis.setTimeout(fn, ms),
  clearTimeout: (id) => globalThis.clearTimeout(id),
};

export function createSearchScheduler({ search, onResult, onError, onSettled, delay = DEBOUNCE_MS, timers = browserTimers }) {
  return function schedule(term) {
    const controller = new AbortController();
    const timer = timers.setTimeout(() => {
      Promise.resolve(search(term, controller.signal))
        .then((r) => {
          if (!controller.signal.aborted) onResult(r);
        })
        .catch((e) => {
          if (!controller.signal.aborted) onError(e);
        })
        .finally(() => {
          if (!controller.signal.aborted) onSettled();
        });
    }, delay);
    return () => {
      timers.clearTimeout(timer);
      controller.abort();
    };
  };
}
