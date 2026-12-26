<script lang="ts">
  // A title in Quarters that opens in Jellyfin: Swiftfin or the website, like "Play in Jellyfin".
  // With no choice yet (iPhone/iPad), `onchoose` opens "Where do you watch?". Without a Jellyfin
  // item (still downloading, or not listed yet) the title stays plain text. TV mode opens the Jellyfin TV app.
  import type { Snippet } from 'svelte';
  import { playLink, tvPlayLink, type PlayTarget } from './playTarget.js';
  import { noteOpening } from '../tv/tvNote';
  import { tvMode } from './tvSeam';

  interface Props {
    hit: { play_url: string | null; app_url: string | null };
    target: PlayTarget | null;
    onchoose: () => void;
    /** The title as read out, e.g. "Severance · Season 2". */
    label: string;
    children: Snippet;
  }
  let { hit, target, onchoose, label, children }: Props = $props();
  const tv = tvMode();
  let link = $derived(tv ? tvPlayLink(hit) : playLink(hit, target));
  let name = $derived(`${label}, open in Jellyfin`);
</script>

{#if !hit.play_url}
  {@render children()}
{:else if !tv && target === null}
  <button class="watch" onclick={onchoose} aria-label={name}>{@render children()}</button>
{:else if link?.app}
  <!-- The app link in the same window: a new tab from the home-screen app can leave a blank page. -->
  <a class="watch" href={link.href} aria-label={name} onclick={tv ? () => noteOpening(label) : undefined}>{@render children()}</a>
{:else if link}
  <a class="watch" href={link.href} target="_blank" rel="noopener" aria-label={name}>{@render children()}</a>
{/if}

<style>
  .watch {
    display: flex;
    align-items: center;
    flex: 1;
    min-width: 0;
    min-height: 44px;
    margin: 0;
    padding: 0;
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    text-decoration: none;
    cursor: pointer;
  }
  .watch::after {
    content: '›';
    flex-shrink: 0;
    margin-left: 0.4rem;
    color: var(--sea-glass);
    font-weight: 700;
  }
  .watch:hover :global(.name),
  .watch:hover :global(.label) { text-decoration: underline; text-decoration-color: var(--sea-glass); }
  .watch:focus-visible { outline: 2px solid var(--sea-glass); outline-offset: 2px; border-radius: 6px; }
</style>
