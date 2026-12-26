// Poll only while the page is visible, never more often than every 30 seconds. Plain JS so
// `node --test` can check it with a fake document and fake timers.

export const MIN_INTERVAL_MS = 30_000;

/**
 * Call `fn` now (if the page is visible) and then every `intervalMs` while it stays visible.
 * Hidden: the timer is cleared, nothing runs. Visible again: runs once the interval since the
 * last run has passed. Runs never overlap: the next one is scheduled after `fn` settles.
 * Returns a function that stops polling for good.
 * @param {() => Promise<unknown> | unknown} fn
 * @param {{ intervalMs?: number, doc?: Pick<Document, 'visibilityState' | 'addEventListener' | 'removeEventListener'>,
 *   setTimer?: (cb: () => void, ms: number) => unknown, clearTimer?: (id: any) => void, now?: () => number }} [opts]
 */
export function pollWhileVisible(fn, opts = {}) {
  const interval = Math.max(opts.intervalMs ?? MIN_INTERVAL_MS, MIN_INTERVAL_MS);
  const doc = opts.doc ?? document;
  const setTimer = opts.setTimer ?? ((cb, ms) => setTimeout(cb, ms));
  const clearTimer = opts.clearTimer ?? ((id) => clearTimeout(id));
  const now = opts.now ?? (() => Date.now());

  /** @type {unknown} */
  let timer = null;
  let lastRun = -Infinity;
  let running = false;
  let stopped = false;

  const visible = () => doc.visibilityState === 'visible';

  function cancel() {
    if (timer !== null) clearTimer(timer);
    timer = null;
  }

  function schedule() {
    cancel();
    if (stopped || running || !visible()) return;
    const wait = Math.max(0, lastRun + interval - now());
    timer = setTimer(run, wait);
  }

  async function run() {
    timer = null;
    if (stopped || !visible()) return;
    running = true;
    lastRun = now();
    try {
      await fn();
    } catch {
      // The caller shows its own errors; polling carries on.
    } finally {
      running = false;
      schedule();
    }
  }

  function onVisibility() {
    if (visible()) schedule();
    else cancel();
  }

  doc.addEventListener('visibilitychange', onVisibility);
  schedule();

  return () => {
    stopped = true;
    cancel();
    doc.removeEventListener('visibilitychange', onVisibility);
  };
}
