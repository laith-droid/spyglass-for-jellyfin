<script lang="ts">
  // TV mode's way out: Back from the outermost level asks first, with Cancel focused. Close asks the TV
  // shell to close the window; a shell that ignores that closes on the next Back, which window.spyglassBack
  // then leaves to it.
  import { closeSheet, showSheet } from '../lib/sheet';
  import { armExit } from './tvNav';
  import { closeAsked } from './tvState';

  let dialog = $state<HTMLDialogElement>();
  let waiting = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;

  $effect(() => {
    if (dialog) return showSheet(dialog);
  });

  function leave() {
    armExit(true);
    window.close();
    // Still here: say what finishes the job.
    timer = setTimeout(() => (waiting = true), 600);
  }

  function closed() {
    clearTimeout(timer);
    waiting = false;
    armExit(false);
    closeAsked.set(false);
  }

  // Coming back to an app that was only hidden starts without the question.
  $effect(() => {
    const onHidden = () => {
      if (document.visibilityState !== 'hidden' || !$closeAsked) return;
      dialog?.close();
      closed();
    };
    document.addEventListener('visibilitychange', onHidden);
    return () => document.removeEventListener('visibilitychange', onHidden);
  });
</script>

{#if $closeAsked}
  <dialog class="sheet motion tv-close" bind:this={dialog} onclose={closed} aria-labelledby="close-title">
    <h3 id="close-title">Close Spyglass?</h3>
    {#if waiting}<p role="status">Press Back once more to close.</p>{/if}
    <div class="buttons">
      <button type="button" class="btn primary" onclick={() => dialog && closeSheet(dialog)}>Cancel</button>
      <button type="button" class="btn" onclick={leave}>Close</button>
    </div>
  </dialog>
{/if}
