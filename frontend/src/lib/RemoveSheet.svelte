<script lang="ts">
  // Confirm sheet for removing something from Quarters: says how much space comes back, then deletes.
  import { removeFromLocker, type LockerItem } from './api';
  import { formatGB } from './storageBar.js';
  import { showSheet, closeSheet } from './sheet';
  import { tvMode, tvParts } from './tvSeam';

  interface Props { item: LockerItem; onclose: (removed: boolean) => void }
  let { item, onclose }: Props = $props();

  let dialog: HTMLDialogElement;
  let phase = $state<'confirm' | 'sending' | 'removed' | 'failed'>('confirm');
  let message = $state('');
  let name = $derived(item.kind === 'season' ? `${item.title}, season ${item.season_number}` : item.title);

  $effect(() => showSheet(dialog));

  async function confirm() {
    phase = 'sending';
    message = '';
    try {
      const removal = removeFromLocker(item.id);
      // TV keeps title lookups for a while; they must not outlive the files, even if the sheet is closed first.
      await (tvMode() ? tvParts().tvData.titles.clearAfter(removal) : removal);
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
    <p role="status">Removed. {formatGB(item.size)} is back in your quarters.</p>
    <div class="buttons"><button class="btn primary" onclick={close}>Done</button></div>
  {:else}
    <p>The files are deleted from the server and {formatGB(item.size)} comes back to your quarters. This cannot be undone.</p>
    {#if message}<p class="error" role="alert">{message}</p>{/if}
    <div class="buttons">
      <button class="btn" onclick={close}>{phase === 'failed' ? 'Close' : 'Cancel'}</button>
      {#if phase !== 'failed'}
        <button class="btn danger" onclick={confirm} aria-busy={phase === 'sending'} disabled={phase === 'sending'}>
          {phase === 'sending' ? 'Removing…' : 'Remove'}
        </button>
      {/if}
    </div>
  {/if}
</dialog>

<style>
  p { line-height: 1.45; }
</style>
