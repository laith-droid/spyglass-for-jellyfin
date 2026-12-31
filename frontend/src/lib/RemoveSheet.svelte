<script lang="ts">
  // Confirm sheet for removing something from Quarters: says what will happen, then deletes.
  import { onMount } from 'svelte';
  import { getLocker, removeFromLocker } from './api';
  import { removeWords, sizeNow } from './quarters.js';
  import { formatGB } from './storageBar.js';
  import { showSheet, closeSheet } from './sheet';
  import { tvMode, tvParts } from './tvSeam';

  interface Props {
    item: { id: number; kind: 'movie' | 'season'; title: string; season_number: number | null };
    onclose: (removed: boolean) => void;
  }
  let { item, onclose }: Props = $props();

  let dialog: HTMLDialogElement;
  let phase = $state<'confirm' | 'sending' | 'removed' | 'failed'>('confirm');
  let message = $state('');
  let name = $derived(item.kind === 'season' ? `${item.title}, season ${item.season_number}` : item.title);

  // Bytes on disk now; undefined while asking, null when it cannot be read.
  let size = $state<number | null | undefined>(undefined);
  let freed = $state(0);
  onMount(() => {
    sizeNow(getLocker, item.id).then((s) => (size = s));
  });

  $effect(() => showSheet(dialog));

  async function confirm() {
    phase = 'sending';
    message = '';
    try {
      const removal = removeFromLocker(item.id);
      // TV keeps title lookups for a while; they must not outlive the files, even if the sheet is closed first.
      ({ freed } = await (tvMode() ? tvParts().tvData.titles.clearAfter(removal) : removal));
      phase = 'removed';
    } catch (e) {
      phase = 'failed';
      message = e instanceof Error ? e.message : 'It could not be removed.';
    }
  }

  function close() {
    closeSheet(dialog);
  }
</script>

<dialog class="sheet motion" bind:this={dialog} onclose={() => onclose(phase === 'removed')} aria-labelledby="remove-title">
  <h3 id="remove-title">Remove {name}?</h3>
  {#if phase === 'removed'}
    <p role="status">Removed. {freed > 0 ? formatGB(freed) : 'The space set aside for it'} is back in your quarters.</p>
    <div class="buttons"><button class="btn primary" onclick={close}>Done</button></div>
  {:else}
    <p aria-live="polite">{removeWords(size)}</p>
    {#if message}<p class="error" role="alert">{message}</p>{/if}
    <div class="buttons">
      <button class="btn" onclick={close}>{phase === 'failed' ? 'Close' : 'Cancel'}</button>
      {#if phase !== 'failed'}
        <button class="btn danger" onclick={confirm} aria-busy={phase === 'sending'} disabled={phase === 'sending' || size === undefined}>
          {phase === 'sending' ? 'Removing…' : 'Remove'}
        </button>
      {/if}
    </div>
  {/if}
</dialog>

<style>
  p { line-height: 1.45; }
</style>
