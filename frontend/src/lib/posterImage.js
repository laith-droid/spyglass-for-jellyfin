// Poster fade-in without trusting the load event. An <img> can finish before its `onload` handler is attached
// (cached images, lazy loading on iOS Safari), and a reused card gets a new `src` without a fresh element.
// So: look at `img.complete` on mount and on every `src` change, and if nothing has happened after a while,
// show the image anyway. Plain JS so `node --test` can check it. Use as `use:posterImage={{ src, set }}`.

export const SHOW_ANYWAY_MS = 1500;

/**
 * Svelte action. `set('loaded' | 'broken')` is called when the state is known; `set('loading')` on a new src.
 * Returns { update, destroy } as Svelte expects.
 */
export function posterImage(img, params, timers = globalThis) {
  let { src, set } = params;
  let timer = null;

  const stop = () => {
    if (timer !== null) timers.clearTimeout(timer);
    timer = null;
  };
  const done = (state) => {
    stop();
    set(state);
  };
  const check = () => {
    // Never decide `broken` here: iOS Safari reports an unfetched lazy image as complete with width 0.
    // Only the `error` event marks a poster broken; otherwise wait for load/error or the timer.
    if (img.complete && img.naturalWidth > 0) done('loaded');
  };
  const onload = () => done('loaded');
  const onerror = () => done('broken');
  const arm = () => {
    stop();
    timer = timers.setTimeout(() => {
      timer = null;
      set('loaded');
    }, SHOW_ANYWAY_MS);
    check();
  };

  img.addEventListener('load', onload);
  img.addEventListener('error', onerror);
  arm();

  return {
    update(next) {
      set = next.set;
      if (next.src === src) return;
      src = next.src;
      set('loading');
      arm();
    },
    destroy() {
      stop();
      img.removeEventListener('load', onload);
      img.removeEventListener('error', onerror);
    },
  };
}
