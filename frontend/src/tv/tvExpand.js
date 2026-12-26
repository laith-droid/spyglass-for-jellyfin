// TV mode: a title page grows out of the poster that opened it and shrinks back into it. The page is one
// element over the whole screen; a mask opens from the poster's place while a copy of the poster grows and
// melts into the backdrop. Skipped for reduced motion, and for a title opened any other way.

const TIME = 420;
const EASE = 'cubic-bezier(0.2, 0.7, 0.2, 1)';

// By title address: where its poster was, and the page it was on.
const origins = new Map();

/** The mask that leaves only `rect` of a `width` x `height` screen. */
export function insetOf(rect, width, height) {
  const px = (n) => `${Math.max(0, Math.round(n))}px`;
  return `inset(${px(rect.top)} ${px(width - rect.right)} ${px(height - rect.bottom)} ${px(rect.left)} round 12px)`;
}

/** The transform that takes something laid on `rect` to the middle of the screen, as tall as the screen. */
export function growTo(rect, width, height) {
  const scale = height / Math.max(1, rect.bottom - rect.top);
  const x = width / 2 - (rect.left + rect.right) / 2;
  const y = height / 2 - (rect.top + rect.bottom) / 2;
  return `translate(${Math.round(x)}px, ${Math.round(y)}px) scale(${Number(scale.toFixed(3))})`;
}

/** Notes where each poster was when it was picked. */
export function watchPosters() {
  document.addEventListener(
    'click',
    (event) => {
      const link = event.target.closest?.('a[data-title-link]');
      if (!link) return;
      const poster = link.querySelector('.poster') ?? link;
      const { top, right, bottom, left } = poster.getBoundingClientRect();
      const image = poster.querySelector('img')?.currentSrc ?? '';
      origins.set(link.getAttribute('href'), { rect: { top, right, bottom, left }, image, page: location.hash });
    },
    true,
  );
}

/** Opens (or, `closing`, shuts) `node` over the poster at `origin`; answers the mask's animation. */
function play(node, { rect, image }, closing) {
  const timing = { duration: TIME, easing: EASE, direction: closing ? 'reverse' : 'normal', fill: 'both' };
  node.querySelector(':scope > .tv-ghost')?.remove();
  if (image) {
    const ghost = document.createElement('img');
    ghost.className = 'tv-ghost';
    ghost.alt = '';
    ghost.src = image;
    Object.assign(ghost.style, {
      position: 'fixed',
      zIndex: '1',
      top: `${rect.top}px`,
      left: `${rect.left}px`,
      width: `${rect.right - rect.left}px`,
      height: `${rect.bottom - rect.top}px`,
      objectFit: 'cover',
      pointerEvents: 'none',
    });
    node.append(ghost);
    ghost.animate(
      [{ transform: 'none', opacity: 1 }, { transform: growTo(rect, innerWidth, innerHeight), opacity: 0 }],
      timing,
    );
  }
  return node.animate(
    [{ clipPath: insetOf(rect, innerWidth, innerHeight) }, { clipPath: 'inset(0px 0px 0px 0px round 0px)' }],
    timing,
  );
}

/** Svelte action for the title page's root. */
export function expandFromPoster(node) {
  const origin = origins.get(location.hash);
  if (!origin || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const opening = play(node, origin, false);
  opening.onfinish = () => {
    opening.cancel();
    node.querySelector(':scope > .tv-ghost')?.remove();
  };
  // Svelte takes the page away at once on Back, so a lifeless copy of it does the closing.
  const gone = new MutationObserver(() => {
    if (node.isConnected) return;
    gone.disconnect();
    if (location.hash !== origin.page) return;
    const copy = node.cloneNode(true);
    copy.inert = true;
    copy.setAttribute('aria-hidden', 'true');
    document.body.append(copy);
    play(copy, origin, true).onfinish = () => copy.remove();
  });
  gone.observe(document.body, { childList: true, subtree: true });
}
