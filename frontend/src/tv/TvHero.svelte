<script lang="ts">
  // TV mode only: the top of Home, Deck and Quarters shows the title the remote is on (any element with
  // `data-hero`, see tvHero.js). The words follow once focus rests; the rating, summary and backdrop follow
  // from the title lookup, and the old picture stays until the new one is ready. A fixed height, so nothing
  // below ever jumps.
  import { prefersReducedMotion } from 'svelte/motion';
  import { fade } from 'svelte/transition';
  import type { TitleDetails } from '../lib/api';
  import { decode, titles } from './tvData';
  import { HERO_ROWS, heroRating, heroSlim, parseHero, rowIndexOf } from './tvHero.js';

  interface Props {
    /** `data-hero` of the title to show until one has had focus. */
    fallback?: string;
  }
  let { fallback }: Props = $props();

  // Focus must rest this long before the hero changes, and this much longer before a title is looked up.
  const REST = 120;
  const DWELL = 150;
  const FADE = 250;
  let focused = $state<string>();
  // Full size while focus is in the first row (or above the rows); a slim band further down.
  let slim = $state(false);
  let hero = $derived(parseHero(focused ?? fallback));
  // A string, so focus moving within one title changes nothing.
  let key = $derived(hero ? `${hero.kind}:${hero.id}` : '');
  let details = $state<TitleDetails | null>(null);
  let picture = $state<string | null>(null);

  $effect(() => {
    // Rows scroll to just below the hero, not under it (tv.css).
    const root = document.documentElement;
    root.classList.add('tv-has-hero');
    let resting = 0;
    const read = (el: Element | null, wait = 0) => {
      clearTimeout(resting);
      const owner = el?.closest<HTMLElement>('[data-hero]');
      // Focus on the rail or any other control: the page is back at the top, so the hero is full size again.
      if (!owner?.dataset.hero) {
        if (el) slim = false;
        return;
      }
      // The size follows at once, since the rows scroll by it.
      slim = heroSlim(rowIndexOf(document.querySelectorAll(HERO_ROWS), owner));
      const show = () => (focused = owner.dataset.hero);
      if (wait) resting = window.setTimeout(show, wait);
      else show();
    };
    // A held arrow: the hero waits for the key to be released (tvNav.ts sends `tv-settled`).
    const onFocus = (e: FocusEvent) => {
      if (root.classList.contains('tv-fast')) clearTimeout(resting);
      else read(e.target as Element, REST);
    };
    const onSettled = () => read(document.activeElement);
    read(document.activeElement);
    document.addEventListener('focusin', onFocus);
    addEventListener('tv-settled', onSettled);
    return () => {
      clearTimeout(resting);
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

  /** The titles of the cards either side of the focused one, so the next move has its picture ready. */
  function loadBeside() {
    const card = document.activeElement?.closest('.recent-card, .picked-card, .similar-card, .ranked');
    for (const near of [card?.previousElementSibling, card?.nextElementSibling]) {
      const hit = parseHero(near?.querySelector<HTMLElement>('[data-hero]')?.dataset.hero);
      if (hit)
        titles.load(`${hit.kind}:${hit.id}`).then(
          (t) => void (t.backdrop && decode(t.backdrop)),
          () => {},
        );
    }
  }

  $effect(() => {
    const wanted = key;
    details = titles.peek(wanted) ?? null;
    if (!wanted) return;
    let live = true;
    const timer = setTimeout(() => {
      titles.load(wanted).then(
        (t) => live && (details = t),
        // The name and year stay; focusing the title again asks again.
        () => live && !details && (picture = null),
      );
      loadBeside();
    }, DWELL);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  });

  // The picture on screen changes only once the next one is decoded, so the top never flashes empty.
  $effect(() => {
    if (!key) picture = null;
    if (!details) return;
    const src = details.backdrop;
    if (!src) {
      picture = null;
      return;
    }
    let live = true;
    decode(src).then((ok) => live && (picture = ok ? src : null));
    return () => {
      live = false;
    };
  });

  let facts = $derived(
    [hero?.year || details?.year || '', heroRating(details?.ratings), details?.certification].filter(Boolean),
  );
  let by = $derived(hero?.by ?? details?.added_by);
  let duration = $derived(prefersReducedMotion.current ? 0 : FADE);
</script>

<div class="tv-hero" class:slim>
  <!-- The new picture fades in over the old one, which goes once it is covered. One keyed block, since a
       local fade does not play when an enclosing block is what changes. -->
  {#each picture ? [picture] : [] as src (src)}
    <img
      {src}
      alt=""
      in:fade={{ duration }}
      out:fade={{ delay: picture ? duration : 0, duration: picture ? 0 : duration }}
    />
  {/each}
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
  /* The leaving picture (Svelte marks it inert) lies under the new one, though it comes after it in the page. */
  img:global([inert]) { z-index: -1; }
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
  /* The row scrolling away under the slim band fades out instead of being cut by a hard line. */
  .tv-hero.slim { overflow: visible; }
  .slim::before {
    content: '';
    position: absolute;
    top: 100%;
    left: 0;
    right: 0;
    height: 3rem;
    background: linear-gradient(to bottom, var(--abyss), transparent);
    pointer-events: none;
  }
  @media (prefers-reduced-motion: no-preference) {
    .copy { animation: fade-in var(--state-time) var(--ease); }
  }
</style>
