// TV mode: a title page comes in with a short fade and slide, so there is motion at once while it loads.
// Skipped for reduced motion.

const TIME = 200;
const EASE = 'cubic-bezier(0.2, 0.7, 0.2, 1)';

/** Svelte action for the title page's root. */
export function enterPage(node) {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  node.animate(
    [
      { opacity: 0, transform: 'translateY(2vh)' },
      { opacity: 1, transform: 'none' },
    ],
    { duration: TIME, easing: EASE },
  );
}
