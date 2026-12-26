<script lang="ts">
  // Confirm sheet for a movie or one season: the depth gauge with the request as the incoming tide, then the result.
  import { getUsage, type RequestResult, type Usage } from './api';
  import Skeleton from './Skeleton.svelte';
  import Icon from './Icon.svelte';
  import { showSheet, closeSheet } from './sheet';
  import StorageBar from './StorageBar.svelte';
  import { formatGB } from './storageBar.js';
  import { driveOnline, requestBlockedReason } from './driveHealth.js';

  // `send` makes the request (requestMovie or requestSeason); a refusal throws with the server's reason.
  // `guessed`: the estimate rests on a guessed episode count, so it is shown as "about".
  interface Props { title: string; estimate: number; guessed?: boolean; send: () => Promise<RequestResult>; onclose: () => void }
  let { title, estimate, guessed = false, send, onclose }: Props = $props();

  let dialog: HTMLDialogElement;
  let usage = $state<Usage | null>(null);
  let phase = $state<'confirm' | 'sending' | 'added' | 'refused'>('confirm');
  let message = $state('');
  // The drive can go offline while the sheet is open: stop the request and say why.
  let blocked = $derived(requestBlockedReason($driveOnline));
  // The size as the sheet shows it everywhere, with "about" when the episode count was guessed.
  let size = $derived(`${guessed ? 'about ' : ''}${formatGB(estimate)}`);
  // Match the gauge's default for older usage responses without a reserved segment.
  let free = $derived(usage ? usage.budget - usage.movies - usage.tv - (usage.reserved ?? 0) : 0);
  let fits = $derived(usage !== null && estimate <= free);

  $effect(() => {
    getUsage()
      .then((u) => (usage = u))
      .catch((e: Error) => (message = e.message));
    return showSheet(dialog);
  });

  async function confirm() {
    phase = 'sending';
    message = '';
    try {
      await send();
      phase = 'added';
    } catch (e) {
      phase = 'refused';
      message = e instanceof Error ? e.message : 'The request did not go through.';
    }
  }

  function close() {
    closeSheet(dialog);
  }
</script>

<dialog class="sheet motion" bind:this={dialog} {onclose} aria-labelledby="request-title">
  <h3 id="request-title">{title}</h3>
  {#if phase === 'added'}
    <p role="status" class="receipt">
      <span class="seal"><Icon name="check" size={24} /></span>
      <span><span class="tagline charted">Charted</span><br />Requested. It will download into your quarters, about {formatGB(estimate)}. You can follow it in Quarters.</span>
    </p>
    <div class="buttons"><button class="btn primary" onclick={close}>Done</button></div>
  {:else}
    {#if usage}
      <div class="gauge fade-in">
        <StorageBar movies={usage.movies} tv={usage.tv} reserved={usage.reserved} pending={estimate} pendingGuessed={guessed} budget={usage.budget} />
      </div>
    {:else if !message}
      <div class="gauge pending" aria-busy="true" aria-label="Loading storage use">
        <Skeleton height="16px" />
        <Skeleton width="86%" height="0.75rem" />
        <Skeleton width="68%" height="0.7rem" />
      </div>
    {/if}
    <p class="estimate">Estimated size: {size}</p>
    {#if usage && !fits && phase === 'confirm'}
      <p class="error" role="status">
        Not enough room in your quarters. This needs {size} and you have
        {formatGB(Math.max(0, free))} free. Remove something to make room.
      </p>
    {/if}
    {#if message}<p class="error" role="alert">{message}</p>{/if}
    {#if blocked && phase !== 'refused'}<p class="error" role="alert">{blocked}</p>{/if}
    <div class="buttons">
      <button class="btn" onclick={close}>{phase === 'refused' ? 'Close' : 'Cancel'}</button>
      {#if phase !== 'refused'}
        <button class="btn primary" class:pulse={phase === 'sending'} onclick={confirm} aria-busy={phase === 'sending'} disabled={!usage || !fits || !!blocked || phase === 'sending'}>
          {#if phase === 'sending'}<Icon name="check" size={18} /> Charted{:else}{`Request · ${size}`}{/if}
        </button>
      {/if}
    </div>
  {/if}
</dialog>

<style>
  .gauge { min-height: calc(16px + 3rem); }
  .pending { display: grid; align-content: start; gap: 0.65rem; }
  .receipt { display: flex; align-items: flex-start; gap: 0.9rem; }
  .receipt .charted { color: var(--sea-glass); margin-bottom: 0.25rem; }
  .seal {
    position: relative;
    display: grid;
    place-items: center;
    flex: none;
    width: 2.5rem;
    height: 2.5rem;
    margin-top: 0.2rem;
    color: var(--abyss);
    border-radius: 50%;
    background: var(--daybreak);
    box-shadow: 0 0 22px #4fd1c53d;
  }
  @media (prefers-reduced-motion: no-preference) {
    .seal { animation: seal var(--panel-time) var(--ease); }
    .seal::after {
      content: '';
      position: absolute;
      inset: 0;
      border-radius: inherit;
      border: 1px solid var(--sea-glass);
      animation: ripple var(--scene-duration) var(--ease) calc(2 * var(--stagger)) both;
    }
  }
  /* The press confirms on the same button: a short pulse and a check, before the server answers. */
  .pulse { background: var(--sea-glass); color: var(--abyss); }
  @media (prefers-reduced-motion: no-preference) {
    .pulse { animation: pulse 220ms var(--ease); }
  }
  @keyframes pulse { 40% { transform: scale(1.04); } }
  @keyframes seal { from { transform: scale(0.5); } 65% { transform: scale(1.08); } }
  @keyframes ripple { to { opacity: 0; transform: scale(1.55); } }
  .estimate { color: var(--mist); font-size: 0.85rem; }
  p { line-height: 1.45; }
</style>
