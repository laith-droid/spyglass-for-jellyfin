<script lang="ts">
  // Jellyfin-style poster card (2:3). Without an image, or when it fails to load, it shows the title on a
  // plain tile. With `href`, the poster and title are one link (the title page); `onopen` runs first.
  // `children` goes under the caption (e.g. Play / Request actions). In TV mode a card has no controls at
  // all: no `children`, and the corner is a still mark on the cover (Select opens the title page).
  import { setContext, untrack, type Snippet } from 'svelte';
  import Icon from './Icon.svelte';
  import { posterImage, type PosterState } from './posterImage.js';
  import { heroData, STILL_ANCHOR } from '../tv/tvHero.js';
  import { tvMode } from './tvSeam';
  interface Props {
    /** Corner badge on the poster: the state as an icon; `label` is its words (title + aria-label). */
    badge?: { icon: 'clock'; tone: string; label: string } | null;
    index?: number;
    title: string;
    subtitle?: string;
    image?: string;
    href?: string;
    onopen?: () => void;
    children?: Snippet;
    /** An action laid over the poster's top-right corner (outside the link, so it is its own control). */
    corner?: Snippet;
    /** What TV mode's hero shows for this title while the card has focus. */
    hero?: { year?: number; by?: string | null; overview?: string };
    /** Laid over the bottom of the poster (TV Quarters: a download's state). */
    foot?: Snippet;
  }
  let { title, subtitle = '', image = '', href = '', onopen, badge = null, index, children, corner, hero, foot }: Props =
    $props();
  const tv = tvMode();
  if (tv) setContext(STILL_ANCHOR, true);
  // The image fades in once loaded; the 2:3 box is already reserved, so nothing jumps. The state comes from
  // `posterImage`, which does not depend on a load event that may already have fired (and resets per image).
  let state = $state<PosterState>('loading');
  const set = (s: PosterState) => (state = s);
  // A broken poster removes the <img> (and its action), so a new `image` on a reused card must reset the state
  // here; while the <img> is mounted the action does it itself.
  $effect(() => {
    image;
    if (untrack(() => state) === 'broken') state = 'loading';
  });
</script>

{#snippet face()}
  <div class="poster">
    {#if image && state !== 'broken'}
      <img src={image} alt="" loading="lazy" decoding={tv ? 'async' : undefined} width={tv ? 342 : undefined} height={tv ? 513 : undefined} class:loaded={state === 'loaded'} use:posterImage={{ src: image, set }} />
    {:else}
      <span class="fallback" class:marked={!!badge}><span>{title}</span></span>
    {/if}
    {#if badge}
      {#key badge.tone}
        <span class="badge {badge.tone}" title={badge.label}><Icon name={badge.icon} size={17} label={badge.label} /></span>
      {/key}
    {/if}
    {#if tv && corner}<div class="corner still" class:below={!!badge}>{@render corner()}</div>{/if}
    {#if foot}<div class="foot">{@render foot()}</div>{/if}
  </div>
  <span class="caption">
    <span class="title">{title}</span>
    {#if subtitle}<span class="subtitle">{subtitle}</span>{/if}
  </span>
{/snippet}

<figure class="card" class:result={index !== undefined} style:--step={Math.min(index ?? 0, 5)}>
  {#if href}
    <a
      class="open"
      {href}
      onclick={() => onopen?.()}
      data-title-link={href}
      data-hero={tv ? heroData(href, title, hero) : undefined}
    >{@render face()}</a>
  {:else}
    {@render face()}
  {/if}
  {#if !tv}
    {#if corner}<div class="corner">{@render corner()}</div>{/if}
    {@render children?.()}
  {/if}
</figure>

<style>
  .card { margin: 0; min-width: 0; position: relative; }
  .corner { position: absolute; top: 2px; right: 2px; z-index: 1; }
  .corner.still { top: 6px; right: 6px; }
  /* Under the Requested clock, when both apply. */
  .corner.still.below { top: 36px; }
  .foot { position: absolute; inset: auto 0 0; }
  .open { display: block; color: inherit; text-decoration: none; border-radius: var(--card-radius); }
  .open:focus-visible { outline: 2px solid var(--sea-glass); outline-offset: 3px; }
  .open:hover .poster { box-shadow: 0 8px 24px #02070da6, 0 0 0 1px var(--sea-glass); }
  .poster::before {
    content: '';
    position: absolute;
    inset: 0;
    pointer-events: none;
    background: linear-gradient(145deg, #e9fdff1c, transparent 42%, #07111c21);
    border-radius: inherit;
    box-shadow: inset 0 0 0 1px #e3f8ff29, inset 0 1px #ffffff26;
  }
  .poster {
    position: relative;
    aspect-ratio: 2 / 3;
    border-radius: var(--card-radius);
    overflow: hidden;
    background: var(--deep);
    box-shadow: 0 6px 18px #02070d80, inset 0 0 0 1px var(--line);
    display: flex;
    align-items: center;
    justify-content: center;
  }
  img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .badge {
    position: absolute;
    top: 6px;
    right: 6px;
    display: grid;
    place-items: center;
    width: 24px;
    height: 24px;
    border-radius: 999px;
    background: #02070dcc;
    box-shadow: inset 0 0 0 1px currentColor;
  }
  .badge.aboard { color: var(--sea-glass); }
  .badge.charted { color: var(--brass); }
  .fallback {
    position: absolute;
    inset: 1px;
    display: grid;
    align-items: center;
    padding: 0.45rem;
    background: linear-gradient(155deg, var(--shallow), var(--deep));
    border-radius: inherit;
    text-align: center;
    color: var(--foam);
    font-size: 0.8rem;
    line-height: 1.2;
    overflow-wrap: anywhere;
    text-wrap: balance;
  }
  .fallback.marked { padding-top: 34px; }
  .fallback span { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 7; overflow: hidden; }
  .caption { display: flex; flex-direction: column; padding-top: 0.35rem; }
  .title, .subtitle { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .title { font-size: 0.92rem; font-weight: 700; line-height: var(--title-line, normal); }
  .subtitle { font-size: 0.8rem; color: var(--mist); line-height: var(--subtitle-line, normal); }
  @media (prefers-reduced-motion: no-preference) {
    img { opacity: 0; transition: opacity var(--state-time) var(--ease); }
    img.loaded { opacity: 1; }
    .card { --delay: calc(var(--step) * var(--stagger)); }
    .result { animation: fade-in var(--entry-time) var(--ease) var(--delay) backwards; }
    .result .caption { animation: status-rise var(--entry-time) var(--ease) var(--delay) backwards; }
    .badge { animation: mark var(--panel-time) var(--ease) var(--delay) backwards; }
    .open .poster { transition: transform var(--state-time) var(--ease); }
    @media (hover: hover) {
      .open:hover .poster { transform: translateY(-2px); }
    }
    .open:active .poster { transform: scale(0.975); transition-duration: var(--press-time); }
  }
  @keyframes mark {
    from { opacity: 0; transform: scale(0.55); }
    68% { opacity: 1; transform: scale(1.1); }
    to { transform: scale(1); }
  }
</style>
