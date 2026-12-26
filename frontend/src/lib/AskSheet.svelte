<script lang="ts">
  // Confirm sheet for a missing season of a main-library show. An admin adds it to the main
  // library; a guest asks for it, with an optional note, and an admin decides. Neither uses anyone's
  // space, so there is no storage gauge and the guest drive being offline does not block it.
  import { formatGB } from './storageBar.js';
  import { showSheet, closeSheet } from './sheet';

  interface Props {
    title: string;
    estimate: number;
    guessed?: boolean;
    admin: boolean;
    // Adds (admin) or asks (guest); a refusal throws with the server's reason.
    send: (note: string) => Promise<unknown>;
    onclose: (done: boolean) => void;
  }
  let { title, estimate, guessed = false, admin, send, onclose }: Props = $props();

  let dialog: HTMLDialogElement;
  let note = $state('');
  let phase = $state<'confirm' | 'sending' | 'done' | 'refused'>('confirm');
  let message = $state('');
  let size = $derived(`${guessed ? 'about ' : ''}${formatGB(estimate)}`);

  $effect(() => showSheet(dialog));

  async function confirm() {
    phase = 'sending';
    message = '';
    try {
      await send(note.trim());
      phase = 'done';
    } catch (e) {
      phase = 'refused';
      message = e instanceof Error ? e.message : 'It did not go through.';
    }
  }

  function close() {
    closeSheet(dialog);
  }
</script>

<dialog class="sheet motion" bind:this={dialog} onclose={() => onclose(phase === 'done')} aria-labelledby="ask-title">
  <h3 id="ask-title">{title}</h3>
  {#if phase === 'done'}
    {#if admin}
      <p role="status"><span class="tagline charted">Charted</span><br />Added to the main library. It is being searched for now.</p>
    {:else}
      <p role="status"><span class="tagline charted">Asked</span><br />Asked, waiting for an admin. You will hear in the Log when they decide.</p>
    {/if}
    <div class="buttons"><button class="btn primary" onclick={close}>Done</button></div>
  {:else}
    {#if admin}
      <p>This show is in the main library. Adding the season there doesn't use anyone's space.</p>
    {:else}
      <p>This show is in the main library, so an admin decides. If they say yes, the season goes in the main library and doesn't use your space.</p>
      <label class="note">
        <span>Note for the admins (optional)</span>
        <textarea bind:value={note} maxlength="500" rows="3" disabled={phase === 'sending'}></textarea>
      </label>
    {/if}
    <p class="estimate">Estimated size: {size}</p>
    {#if message}<p class="error" role="alert">{message}</p>{/if}
    <div class="buttons">
      <button class="btn" onclick={close}>{phase === 'refused' ? 'Close' : 'Cancel'}</button>
      {#if phase !== 'refused'}
        <button class="btn primary" onclick={confirm} aria-busy={phase === 'sending'} disabled={phase === 'sending'}>
          {#if phase === 'sending'}{admin ? 'Adding…' : 'Asking…'}{:else}{admin ? `Add to library · ${size}` : 'Ask for this season'}{/if}
        </button>
      {/if}
    </div>
  {/if}
</dialog>

<style>
  .estimate { color: var(--mist); font-size: 0.85rem; }
  p { line-height: 1.45; }
  .note { display: grid; gap: 0.3rem; font-size: 0.85rem; color: var(--mist); }
  .note textarea { width: 100%; box-sizing: border-box; resize: vertical; }
</style>
