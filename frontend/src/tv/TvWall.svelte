<script lang="ts">
  // TV mode's Quarters: the guest's titles as a wall of posters, a fixed number across (tv.css). Select opens
  // the title page. Nothing here removes anything: that stays on the phone and the computer.
  import AnchorButton from '../lib/AnchorButton.svelte';
  import { anchorTarget } from '../lib/deck.js';
  import PosterCard from '../lib/PosterCard.svelte';
  import { sizeWords, tileWords, type QuartersRow } from '../lib/quarters.js';
  import { requestWords } from '../lib/states';
  import { titlePath } from '../lib/titlePage.js';

  interface Props { rows: QuartersRow[] }
  let { rows }: Props = $props();

  const pathOf = (r: QuartersRow) => titlePath(r.movie ? 'movie' : 'series', (r.movie ? r.tmdb_id : r.tvdb_id) ?? 0) ?? '';
  const under = (r: QuartersRow) =>
    [r.movie ? 'Movie' : `Season ${r.season_number}`, sizeWords(r)].filter(Boolean).join(' · ');
</script>

<div class="wall" data-tv-first>
  {#each rows as r (r.key)}
    {@const target = anchorTarget(r.state === 'ready' && !!r.play_url, r.movie, r.tmdb_id, r.tvdb_id)}
    {@const words = tileWords(r)}
    <PosterCard title={r.title} subtitle={under(r)} image={r.poster ?? ''} href={pathOf(r)}>
      {#snippet corner()}
        {#if target}<AnchorButton overlay kind={target.kind} id={target.id} />{/if}
      {/snippet}
      {#snippet foot()}
        {#if words}
          <span class="state {requestWords(r).tone}">
            <span class="words">{words}</span>
            {#if r.state === 'downloading'}
              <span class="track"><span class="wake" style:--progress={(r.progress ?? 0) / 100}></span></span>
            {/if}
          </span>
        {/if}
      {/snippet}
    </PosterCard>
  {/each}
</div>

<style>
  .state {
    display: grid;
    gap: 0.35rem;
    padding: 1.6rem 0.6rem 0.6rem;
    background: linear-gradient(to top, #02070df2 55%, transparent);
    color: var(--foam);
    font-size: 1rem;
    font-weight: 700;
    line-height: 1.2;
  }
  .state.capsized { color: var(--coral); }
  .track { height: 5px; border-radius: 3px; background: #ffffff33; overflow: hidden; }
  .wake {
    display: block;
    height: 100%;
    background: var(--jelly-blue);
    transform-origin: left;
    transform: scaleX(clamp(0, var(--progress), 1));
  }
  @media (prefers-reduced-motion: no-preference) {
    .wake { transition: transform var(--scene-duration) var(--ease-gauge); }
  }
</style>
