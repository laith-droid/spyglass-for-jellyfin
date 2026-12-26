<script module lang="ts">
  import { getAnchors } from './api';
  import { createAnchorBatch } from './anchorBatch.js';

  // Shared by every anchor, so a whole list of posters is one request.
  const loadAnchor = createAnchorBatch(getAnchors);
</script>

<script lang="ts">
  // The Deck's one reaction: an outlined anchor that turns gold when you give it. One per person per title
  // (a show is one title, whatever its seasons), your own titles included. It flips at once and a short pulse
  // confirms; the server answer settles the count, and a failure puts it back. Without `anchors`, it reads
  // its own state. On a TV poster (STILL_ANCHOR) it is only a gold mark with the count, and only above zero.
  import { getContext, untrack } from 'svelte';
  import { STILL_ANCHOR } from '../tv/tvHero.js';
  import { setAnchor, type AnchorChange, type AnchorState,type TitleKind } from './api';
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
    /** Icon only, for a place that shows its own count (the leaderboard counts one week or month). */
    hideCount?: boolean;
    /** Words before the count, where the button has the room (TV's title page). */
    text?: string;
    onchange?: (state: AnchorChange) => void;
  }
  let { kind, id, anchors, anchored = false, overlay = false, hideCount = false, text = '', onchange }: Props = $props();

  const still = getContext<boolean>(STILL_ANCHOR) ?? false;

  let view = $state<Omit<AnchorState, 'own'> | null>(
    untrack(() => (anchors === undefined ? null : { anchors, anchored })),
  );
  let pulsing = $state(false);
  let error = $state('');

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
    pulsing = false;
    // Restart the pulse even when pressed again quickly.
    requestAnimationFrame(() => (pulsing = true));
    try {
      const state = await setAnchor(kind, id, on);
      view = state;
      anchorChanged(`${kind}:${id}`, state);
      onchange?.(state);
    } catch (e) {
      view = before;
      error = anchorFailed(on, (e as Error).message);
    }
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
    class:pulse={pulsing}
    aria-pressed={view.anchored}
    aria-label={view.anchored ? 'Take back your anchor' : 'Give a gold anchor'}
    onclick={toggle}
    onanimationend={() => (pulsing = false)}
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
  @media (prefers-reduced-motion: no-preference) {
    .anchor.pulse { animation: anchor-pulse 280ms var(--ease); }
    .toast { animation: toast-in var(--state-time) var(--ease); }
  }
  @keyframes anchor-pulse {
    40% { transform: scale(1.14); }
  }
  @keyframes toast-in {
    from { opacity: 0; transform: translateY(8px); }
  }
</style>
