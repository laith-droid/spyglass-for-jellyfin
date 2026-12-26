<script module lang="ts">
  import type { TitleDetails } from '../lib/api';
  import { createHeroCache } from './tvHero.js';

  // Kept across pages, so going back to a title shows its picture at once.
  const cache = createHeroCache<TitleDetails>();
</script>

<script lang="ts">
  // TV mode only: the top of Home, Deck and Quarters shows the title the remote is on (any element with
  // `data-hero`, see tvHero.js). What the list knows shows at once; the backdrop, rating and summary follow
  // from the title lookup once focus has rested for a moment. A fixed height, so nothing below ever jumps.
  import { prefersReducedMotion } from 'svelte/motion';
  import { fade } from 'svelte/transition';
  import { getTitle } from '../lib/api';
  import { HERO_ROWS, heroRating, heroSlim, parseHero, rowIndexOf } from './tvHero.js';

  interface Props {
    /** `data-hero` of the title to show until one has had focus. */
    fallback?: string;
  }
  let { fallback }: Props = $props();

  const DWELL = 300;
  let focused = $state<string>();
  // Full size while focus is in the first row (or above the rows); a slim band further down.
  let slim = $state(false);
  let hero = $derived(parseHero(focused ?? fallback));
  // A string, so focus moving within one title changes nothing.
  let key = $derived(hero ? `${hero.kind}:${hero.id}` : '');
  let details = $state<TitleDetails | null>(null);
  let backdrop = $state<string | null>(null);

  $effect(() => {
    // Rows scroll to just below the hero, not under it (tv.css).
    const root = document.documentElement;
    root.classList.add('tv-has-hero');
    const read = (el: Element | null) => {
      const owner = el?.closest<HTMLElement>('[data-hero]');
      // Focus on the rail or any other control: the page is back at the top, so the hero is full size again.
      if (!owner?.dataset.hero) {
        if (el) slim = false;
        return;
      }
      focused = owner.dataset.hero;
      slim = heroSlim(rowIndexOf(document.querySelectorAll(HERO_ROWS), owner));
    };
    // A held arrow: the hero waits for the key to be released (tvNav.ts sends `tv-settled`).
    const onFocus = (e: FocusEvent) => {
      if (!root.classList.contains('tv-fast')) read(e.target as Element);
    };
    const onSettled = () => read(document.activeElement);
    read(document.activeElement);
    document.addEventListener('focusin', onFocus);
    addEventListener('tv-settled', onSettled);
    return () => {
      document.removeEventListener('focusin', onFocus);
      removeEventListener('tv-settled', onSettled);
      root.classList.remove('tv-has-hero');
    };
  });

  // The rows scroll to just below the hero, so they need to know its height too.
  $effect(() => {
    document.documentElement.classList.toggle('tv-hero-slim', slim);
    return () => document.documentElement.classList.remove('tv-hero-slim');
  });

  $effect(() => {
    const wanted = key;
    const known = cache.get(wanted);
    details = known ?? null;
    if (!wanted || known) return;
    const [kind, id] = wanted.split(':') as ['movie' | 'series', string];
    const controller = new AbortController();
    const timer = setTimeout(() => {
      getTitle(kind, Number(id), controller.signal)
        .then((t) => {
          cache.set(wanted, t);
          if (!controller.signal.aborted) details = t;
        })
        // The name and year stay; focusing the title again asks again.
        .catch(() => {});
    }, DWELL);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  });

  // Shown only once it has loaded, so the crossfade never fades in an empty frame.
  $effect(() => {
    const src = details?.backdrop;
    backdrop = null;
    if (!src) return;
    const image = new Image();
    image.onload = () => (backdrop = src);
    image.src = src;
    return () => {
      image.onload = null;
    };
  });

  let facts = $derived(
    [hero?.year || details?.year || '', heroRating(details?.ratings), details?.certification].filter(Boolean),
  );
  let by = $derived(hero?.by ?? details?.added_by);
  let duration = $derived(prefersReducedMotion.current ? 0 : 220);
</script>

<div class="tv-hero" class:slim>
  {#key backdrop}
    {#if backdrop}
      <img src={backdrop} alt="" transition:fade={{ duration }} />
    {/if}
  {/key}
  {#if hero}
    {#key key}
      <div class="copy">
        <p class="name">{hero.title}</p>
        <p class="facts">{facts.join(' · ')}</p>
        <p class="summary">{hero.overview || details?.overview || ''}</p>
        <p class="by">{by ? `Added by ${by}` : ''}</p>
      </div>
    {/key}
  {/if}
</div>

<style>
  /* Stays put while the rows scroll under it; out to the screen's edges, past the page's safe padding. */
  .tv-hero {
    position: sticky;
    top: 0;
    z-index: 2;
    height: 45vh;
    margin: calc(-1 * var(--safe-y)) calc(-1 * var(--safe-x)) 0.6rem calc(-1 * (var(--rail) + 1.4rem));
    overflow: hidden;
    background: var(--abyss);
  }
  /* The picture melts into the page on the left and at the bottom. */
  .tv-hero::after {
    content: '';
    position: absolute;
    inset: 0;
    background:
      linear-gradient(to right, var(--abyss) 32%, transparent 62%),
      linear-gradient(to top, var(--abyss), transparent 40%);
  }
  img {
    position: absolute;
    top: 0;
    right: 0;
    width: 68%;
    height: 100%;
    object-fit: cover;
    object-position: center 25%;
  }
  .copy {
    position: absolute;
    z-index: 1;
    left: calc(var(--rail) + 1.4rem);
    bottom: 0.6rem;
    width: 44%;
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    text-shadow: 0 1px 6px #02070d;
  }
  p { margin: 0; font-size: 1rem; line-height: 1.4; min-height: 1.4em; }
  .name, .by { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .name { font-size: 2rem; font-weight: 800; line-height: 1.2; }
  .facts { color: #ffda84; font-weight: 700; }
  .summary {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    height: 2.8em;
    overflow: hidden;
  }
  .by { color: var(--mist); }
  /* Deep in the rows: title and one line of meta, about a fifth of the screen. */
  .slim { height: 22vh; }
  .slim .summary, .slim .by { display: none; }
  .slim .name { font-size: 1.6rem; }
  @media (prefers-reduced-motion: no-preference) {
    .copy { animation: fade-in var(--state-time) var(--ease); }
  }
</style>
