<script lang="ts">
  // "Play in Jellyfin" for a search hit or title page: Swiftfin, the Jellyfin app or the website, as chosen
  // on this device.
  // With no choice yet (iPhone/iPad), `onchoose` opens "Where do you watch?". TV mode has no choice: Play
  // opens the Jellyfin TV app.
  import { playLink, tvPlayLink, type PlayTarget } from './playTarget.js';
  import { track } from './events';
  import { noteOpening } from '../tv/tvNote';
  import { tvMode } from './tvSeam';

  interface Props {
    hit: { title: string; play_url: string | null; app_url: string | null };
    target: PlayTarget | null;
    onchoose: () => void;
    small?: boolean;
    /** Under 600 px the label reads just "Play" (the full name stays for screen readers). */
    short?: boolean;
  }
  let { hit, target, onchoose, small = false, short = false }: Props = $props();
  const tv = tvMode();
  let link = $derived(tv ? tvPlayLink(hit) : playLink(hit, target));
</script>

{#snippet label()}
  {#if short}
    <span class="long">Play in Jellyfin</span><span class="brief" aria-hidden="true">Play</span><span class="sr-only brief-name">Play in Jellyfin</span>
  {:else}
    Play in Jellyfin
  {/if}
{/snippet}

{#if !tv && target === null}
  <button class="btn primary" class:small onclick={onchoose}>{@render label()}</button>
{:else if link?.app}
  <!-- The app link in the same window: a new tab from the home-screen app can leave a blank page. -->
  <a class="btn primary" class:small href={link.href} onclick={() => { track('play_tap', tv ? 'tv' : (target ?? 'app')); if (tv) noteOpening(hit.title); }}>{@render label()}</a>
{:else if link}
  <a class="btn primary" class:small href={link.href} target="_blank" rel="noopener" onclick={() => track('play_tap', target ?? 'web')}>{@render label()}</a>
{/if}

<style>
  .btn { display: flex; justify-content: center; align-items: center; text-align: center; text-decoration: none; }
  .btn:not(.small)::before { content: ''; border: 5px solid transparent; border-left: 8px solid currentColor; margin-right: 0.25rem; }
  .btn.small {
    font-size: 0.78rem;
    padding: 0.32rem 0.4rem;
    border-radius: 8px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .brief, .brief-name { display: none; }
  .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  @media (max-width: 599px) {
    .long { display: none; }
    .brief { display: inline; }
    .brief-name { display: block; }
  }
</style>
