<script module lang="ts">
  import { getAnchors, setAnchor, type TitleKind } from './api';
  import { createAnchorBatch, createAnchorPresses } from './anchorBatch.js';

  // Shared by every anchor, so a whole list of posters is one request.
  const loadAnchor = createAnchorBatch(getAnchors);
  // Also shared: a title's presses go out in order, whichever of its anchors was pressed.
  const pressAnchor = createAnchorPresses((key, on) => {
    const [kind, id] = key.split(':');
    return setAnchor(kind as TitleKind, Number(id), on);
  });
</script>

<script lang="ts">
  // The Deck's one reaction: an outlined anchor that turns gold when you give it. One per person per title
  // (a show is one title, whatever its seasons), your own titles included. It flips at once and a short pulse
  // confirms; the server answer settles the count, and a failure puts it back. Without `anchors`, it reads
  // its own state. On a TV poster (STILL_ANCHOR) it is only a gold mark with the count, and only above zero.
  import { getContext, untrack } from 'svelte';
  import { STILL_ANCHOR } from '../tv/tvHero.js';
  import { type AnchorChange, type AnchorState } from './api';
  import { anchorChanged, onAnchorChange } from './anchorBatch.js';
  import { anchorFailed, anchorWords } from './deck.js';
  import Icon from './Icon.svelte';

  interface Props {
    kind: TitleKind;
    id: number;
    anchors?: number;
    anchored?: boolean;
    /** On a poster's corner: a small dark disc, so it never takes room from the text under the poster. */
    overlay?: boolean;
    /** Icon only, for a place that shows its own count (the leaderboard's row). */
    hideCount?: boolean;
    /** Words before the count, where the button has the room (TV's title page). */
    text?: string;
    onchange?: (state: AnchorChange) => void;
    /** Which way the anchor shows right now, told at each press before the server answers and again if it
     *  refuses, so a place that shows its own count can follow at once and go back. */
    onpreview?: (anchored: boolean) => void;
  }
  let { kind, id, anchors, anchored = false, overlay = false, hideCount = false, text = '', onchange, onpreview }: Props = $props();

  const still = getContext<boolean>(STILL_ANCHOR) ?? false;

  let view = $state<Omit<AnchorState, 'own'> | null>(
    untrack(() => (anchors === undefined ? null : { anchors, anchored })),
  );
  let pulsing = $state(false);
  // Where the count is hidden (the leaderboard's row): giving drops the anchor into its button.
  let landing = $state(false);
  let error = $state('');
  // Presses can overlap: only the newest one starts a movement.
  let presses = 0;

  $effect(() => {
    if (untrack(() => view) !== null) return;
    let live = true;
    loadAnchor(`${kind}:${id}`)
      // A change made elsewhere while this read was out is newer than its answer.
      .then((s) => live && view === null && (view = s))
      .catch(() => {});
    return () => (live = false);
  });

  // The same title elsewhere on the page follows.
  $effect(() => {
    const mine = `${kind}:${id}`;
    return onAnchorChange((changed, state) => changed === mine && (view = state));
  });

  async function toggle() {
    if (!view) return;
    const before = view;
    const on = !before.anchored;
    error = '';
    view = { ...before, anchored: on, anchors: Math.max(0, before.anchors + (on ? 1 : -1)) };
    onpreview?.(on);
    const press = ++presses;
    pulsing = false;
    // In a leaderboard row, giving drops the anchor in and taking back stays still. Two gives always have a
    // take-back between them, which ends the drop, so it restarts by itself and starts with the row's count.
    landing = hideCount && on;
    // Everywhere else both ways pulse; restart the pulse even when pressed again quickly.
    if (!hideCount) requestAnimationFrame(() => press === presses && (pulsing = true));
    const key = `${kind}:${id}`;
    const result = await pressAnchor(key, on, before);
    // A newer press is on its way: its state stays on screen until its own answer arrives.
    if (!result) return;
    const { state, answer, error: refused } = result;
    view = state;
    anchorChanged(key, state);
    // With no answer at all there are no new counts to hand on, only the way back.
    if (answer) onchange?.(answer);
    else onpreview?.(state.anchored);
    if (refused) {
      landing = false;
      error = anchorFailed(on, (refused as Error).message);
    }
  }

  // The ring is the last part of the drop to end.
  function moved(e: AnimationEvent) {
    pulsing = false;
    if (e.animationName.endsWith('anchor-ring')) landing = false;
  }

  // The failure goes away by itself; pressing the anchor again clears it at once.
  $effect(() => {
    if (!error) return;
    const timer = setTimeout(() => (error = ''), 6000);
    return () => clearTimeout(timer);
  });

  // The top layer keeps the message clear of the poster and of any clipping or moving card around it.
  const toTop = (node: HTMLElement) => node.showPopover?.();
</script>

{#if view && still}
  {#if view.anchors > 0}
    <span class="mark">
      <Icon name="anchor" size={18} />{view.anchors}<span class="sr-only"> {anchorWords(view.anchors)}</span>
    </span>
  {/if}
{:else if view}
  <button
    class="anchor"
    class:gold={view.anchored}
    class:overlay
    class:bare={hideCount}
    class:pulse={pulsing}
    class:land={landing}
    aria-pressed={view.anchored}
    aria-label={view.anchored ? 'Take back your anchor' : 'Give a gold anchor'}
    onclick={toggle}
    onanimationend={moved}
  >
    <Icon name="anchor" size={overlay ? 18 : 22} />
    {#if text}<span>{text}</span>{/if}
    {#if !hideCount}
      <span class="n" aria-live="polite">{view.anchors}<span class="sr-only"> {anchorWords(view.anchors)}</span></span>
    {/if}
  </button>
  <!-- A toast, not inline: the anchor sits on a poster corner with no room for words. -->
  {#if error}<span class="toast" popover="manual" role="alert" use:toTop>{error}</span>{/if}
{/if}

<style>
  /* TV posters: a gold anchor and its count, nothing to press. */
  .mark {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    padding: 0.1rem 0.45rem;
    border-radius: 999px;
    background: #02070dd9;
    box-shadow: inset 0 0 0 1px var(--brass);
    color: var(--brass);
    font-size: 1rem;
    font-weight: 800;
    line-height: 1.3;
  }
  .anchor {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 0.35rem;
    min-height: 44px;
    min-width: 44px;
    padding: 0 0.6rem;
    border: 1px solid var(--line);
    border-radius: 999px;
    background: transparent;
    color: var(--mist);
    font: inherit;
    font-size: 0.85rem;
    font-weight: 700;
    cursor: pointer;
  }
  .anchor.gold {
    color: var(--brass);
    border-color: color-mix(in srgb, var(--brass) 60%, transparent);
    background: color-mix(in srgb, var(--brass) 14%, transparent);
  }
  .anchor.gold :global(svg) { fill: color-mix(in srgb, var(--brass) 25%, transparent); }
  /* Overlay: a 44 px hit area; the visible dark disc inside it is smaller, icon over count. */
  .anchor.overlay {
    position: relative;
    flex-direction: column;
    gap: 0;
    width: 44px;
    height: 44px;
    padding: 0;
    border: 0;
    background: transparent;
    font-size: 0.7rem;
    line-height: 1;
    color: var(--foam);
  }
  .anchor.overlay::before {
    content: '';
    position: absolute;
    inset: 4px;
    border-radius: 999px;
    background: #02070dbf;
    box-shadow: inset 0 0 0 1px #e3f8ff33;
  }
  .anchor.overlay :global(svg), .anchor.overlay .n { position: relative; }
  .anchor.overlay.gold { color: var(--brass); background: transparent; }
  .anchor.overlay.gold::before { box-shadow: inset 0 0 0 1px var(--brass); }
  .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  /* Above the bottom navigation; taps pass through to whatever is behind it. */
  .toast {
    position: fixed;
    inset: auto 1rem calc(5rem + env(safe-area-inset-bottom));
    width: fit-content;
    max-width: min(26rem, calc(100% - 2rem));
    height: fit-content;
    margin: 0 auto;
    padding: 0.6rem 0.9rem;
    overflow: visible;
    border: 1px solid var(--coral);
    border-radius: 0.75rem;
    background: var(--deep);
    color: var(--foam);
    box-shadow: 0 8px 24px #02070da6;
    font-size: 0.85rem;
    font-weight: 400;
    line-height: 1.35;
    text-align: center;
    pointer-events: none;
  }
  /* Leaderboard row (count hidden): the ring that spreads where the anchor lands. Out of sight at rest. */
  .anchor.bare { position: relative; }
  .anchor.bare::after {
    content: '';
    position: absolute;
    inset: -1px;
    border: 1px solid var(--brass);
    border-radius: inherit;
    opacity: 0;
    pointer-events: none;
  }
  @media (prefers-reduced-motion: no-preference) {
    .anchor.pulse { animation: anchor-pulse 280ms var(--ease); }
    /* The anchor falls, touches down at 140 ms (half of --panel-time) and settles; the ring starts there,
       and so does the row's count in Deck.svelte. About 400 ms from press to rest. */
    .anchor.land :global(svg) { animation: anchor-drop var(--panel-time) linear; }
    .anchor.land::after { animation: anchor-ring 260ms var(--ease) 140ms; }
    .toast { animation: toast-in var(--state-time) var(--ease); }
  }
  @keyframes anchor-pulse {
    40% { transform: scale(1.14); }
  }
  /* The fall speeds up and the settle slows down. The curve is in the steps, because keyframes may only set
     transform and opacity (tests/dist.test.mjs). */
  @keyframes anchor-drop {
    0% { opacity: 0.35; transform: translateY(-11px); }
    17% { opacity: 0.41; transform: translateY(-9.7px); }
    32% { opacity: 0.57; transform: translateY(-6.5px); }
    43% { opacity: 0.78; transform: translateY(-2.2px); }
    50% { opacity: 1; transform: translateY(2.5px); }
    58% { opacity: 1; transform: translateY(1.5px); }
    67% { opacity: 1; transform: translateY(0.7px); }
    80% { opacity: 1; transform: translateY(0.2px); }
    100% { opacity: 1; transform: none; }
  }
  @keyframes anchor-ring {
    from { opacity: 0.6; transform: scale(1); }
    to { opacity: 0; transform: scale(1.32); }
  }
  @keyframes toast-in {
    from { opacity: 0; transform: translateY(8px); }
  }
</style>
