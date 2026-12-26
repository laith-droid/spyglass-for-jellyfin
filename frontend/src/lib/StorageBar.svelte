<script lang="ts">
  // Depth gauge: the budget as a tank seen from the side (docs/design.md section 5).
  // `reserved` is requests still on their way, counted as used like the server does.
  // `pending` is the incoming tide: what a request would cost, hatched, with a dashed high-water mark.
  // Over budget the segments are scaled so the tank is full rather than overflowing, and it turns coral.
  // `pendingGuessed`: the request's size rests on a guessed episode count, so the legend says "about".
  // `compact` drops the legend (the Bridge shows its own numbers).
  import { barSegments, formatGB as gb } from './storageBar.js';

  interface Props {
    movies: number;
    tv: number;
    reserved?: number;
    pending?: number;
    pendingGuessed?: boolean;
    budget: number;
    compact?: boolean;
  }
  let { movies, tv, reserved = 0, pending = 0, pendingGuessed = false, budget, compact = false }: Props = $props();
  let used = $derived(movies + tv + reserved);
  let s = $derived(barSegments(movies, tv, pending, budget, reserved));
  let tvEnd = $derived(s.movies + s.tv);
  let reservedEnd = $derived(tvEnd + s.reserved);
  let mark = $derived(Math.min(reservedEnd + s.pending, 100));
  let nearlyFull = $derived(!s.over && budget > 0 && used / budget >= 0.9);
</script>

<div
  class="tank"
  class:compact
  class:over={s.over}
  class:near={nearlyFull}
  role="img"
  aria-label={`${gb(used)} of ${gb(budget)} used`}
>
  <!-- Slide full-length layers to their cumulative ends, back to front. Moving the
       boundaries together keeps the segments joined without stretching the hatching. -->
  <span class="seg tide" class:spill={s.wouldExceed} style:--end={`${mark}%`}></span>
  <span class="seg reserved" style:--end={`${reservedEnd}%`}></span>
  <span class="seg tv" style:--end={`${tvEnd}%`}></span>
  <span class="seg movies" style:--end={`${s.movies}%`}></span>
  {#if pending > 0}<span class="high-water" class:spill={s.wouldExceed} style:--end={`${mark}%`}></span>{/if}
  {#if compact}<span class="ninety" aria-hidden="true"></span>{/if}
</div>
{#if !compact}
  <p class="legend" class:danger={s.over}>
    {gb(used)} of {gb(budget)} used{#if s.over}&nbsp;· {gb(s.overBy)} over{/if}
    {#if pending}<span class:danger={s.wouldExceed}> · this request: {pendingGuessed ? 'about ' : ''}{gb(pending)}{#if s.wouldExceed && !s.over}&nbsp;(won't fit){/if}</span>{/if}
  </p>
  <p class="key">
    <span><i class="dot movies"></i>Movies {gb(movies)}</span>
    <span><i class="dot tv"></i>TV {gb(tv)}</span>
    {#if reserved}<span><i class="dot reserved"></i>On the way {gb(reserved)}</span>{/if}
  </p>
{/if}

<style>
  .tank {
    position: relative;
    height: 16px;
    border-radius: 8px;
    overflow: hidden;
    background: #0a1826;
    box-shadow: inset 0 0 0 1px var(--line);
  }
  .tank.compact { height: 10px; border-radius: 6px; }
  .tank .seg { box-shadow: inset 0 -4px 5px -2px #001c4155; }
  .tank.over { box-shadow: inset 0 0 0 1.5px var(--coral); }
  .seg, .high-water {
    position: absolute;
    inset: 0;
    transform: translateX(calc(var(--end) - 100%));
  }
  @media (prefers-reduced-motion: no-preference) {
    /* A single transition can retarget even if new usage arrives mid-fill. */
    .seg, .high-water { transition: transform var(--scene-duration) var(--ease-gauge); }
    @starting-style {
      .seg, .high-water { transform: translateX(-100%); }
    }
  }
  /* A lighter line on top of each water segment: the surface. */
  .seg::before { content: ''; position: absolute; inset: 0 0 auto; height: 2px; background: #ffffff40; }
  .movies { background: var(--jelly-blue); }
  .tv { background: var(--sea-glass); }
  .reserved { background: #0a1826 repeating-linear-gradient(45deg, #4fd1c55c 0 5px, #e6f0f633 5px 10px); }
  .tide { background: #0a1826 repeating-linear-gradient(45deg, #d3edffc9 0 3px, #007fac 3px 7px); }
  .tide.spill { background-image: repeating-linear-gradient(45deg, #ff7a6b88 0 5px, #ff7a6b33 5px 10px); }
  .over .movies, .over .tv { background: var(--coral); }
  .high-water { border-right: 2px dashed var(--foam); }
  .high-water.spill { border-color: var(--coral); }
  .ninety { position: absolute; left: 90%; top: 0; bottom: 0; width: 1.5px; background: var(--brass); opacity: 0.7; }
  .legend { color: var(--mist); font-size: 0.85rem; margin: 0.45rem 0 0; }
  .danger { color: var(--coral); font-weight: 700; }
  .key { display: flex; flex-wrap: wrap; gap: 0.2rem 1rem; color: var(--mist); font-size: 0.8rem; margin: 0.25rem 0 0; }
  .dot { display: inline-block; width: 0.6rem; height: 0.6rem; border-radius: 50%; margin-right: 0.3rem; vertical-align: 0.05em; }
  .dot.movies { background: var(--jelly-blue); }
  .dot.tv { background: var(--sea-glass); }
  .dot.reserved { background: repeating-linear-gradient(45deg, #4fd1c566 0 3px, #e6f0f633 3px 6px); }
</style>
