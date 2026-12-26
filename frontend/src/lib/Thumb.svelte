<script lang="ts">
  // Reserve the poster's space. The image fades in once loaded; with no art (or art that fails to load),
  // the state gets a small nautical illustration.
  import { untrack } from 'svelte';
  import Icon, { type IconName } from './Icon.svelte';
  import { posterImage, type PosterState } from './posterImage.js';

  interface Props { src?: string | null; icon?: IconName; tone?: string }
  let { src = null, icon = 'anchor', tone = 'aboard' }: Props = $props();
  let state = $state<PosterState>('loading');
  const set = (s: PosterState) => (state = s);
  // A broken poster removes the <img> (and its action), so a new `src` on a reused row must reset the state
  // here; while the <img> is mounted the action does it itself.
  $effect(() => {
    src;
    if (untrack(() => state) === 'broken') state = 'loading';
  });
</script>

<span class="thumb" aria-hidden="true">
  {#if !src || state === 'broken'}
    <span class="fallback tagline {tone}">
      <svg viewBox="0 0 40 60" fill="currentColor">
        <path opacity="0.55" d="M8 10h2v2H8z M29 15h1.5v1.5H29z M24 7h1v1h-1z" />
        <path opacity="0.22" d="M0 44q10-5 20 0t20 0v16H0Z" />
        <path opacity="0.32" d="M0 50q10 5 20 0t20 0v10H0Z" />
      </svg>
      {#key icon}
        <span class="symbol"><Icon name={icon} size={23} /></span>
      {/key}
    </span>
  {:else}
    <img {src} alt="" width="40" height="60" loading="lazy" class:loaded={state === 'loaded'} use:posterImage={{ src, set }} />
  {/if}
</span>

<style>
  .thumb {
    flex: none;
    width: 40px;
    height: 60px;
    position: relative;
    border-radius: 4px;
    overflow: hidden;
    background: linear-gradient(155deg, var(--shallow), var(--deep));
    box-shadow: inset 0 0 0 1px var(--line);
  }
  .fallback { position: absolute; inset: 0; display: grid; place-items: center; }
  .fallback > svg { position: absolute; inset: 0; }
  .symbol { display: flex; }
  img { display: block; width: 100%; height: 100%; object-fit: cover; opacity: 0; }
  img.loaded { opacity: 1; }
  @media (prefers-reduced-motion: no-preference) {
    img { transition: opacity var(--state-time) var(--ease); }
    .symbol { animation: status-rise var(--state-time) var(--ease); }
  }
  @media (prefers-reduced-motion: reduce) {
    img { opacity: 1; }
  }
</style>
