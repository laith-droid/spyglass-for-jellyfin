<script lang="ts">
  // Asked once per iPhone/iPad, on the first "Play in Jellyfin": open titles in Swiftfin, the Jellyfin app
  // (which only opens the app) or on the website.
  import type { PlayTarget } from './playTarget.js';
  import { showSheet, closeSheet } from './sheet';

  interface Props { onclose: (target: PlayTarget | null) => void }
  let { onclose }: Props = $props();

  let dialog: HTMLDialogElement;
  let chosen: PlayTarget | null = null;

  $effect(() => showSheet(dialog));

  function choose(target: PlayTarget | null) {
    chosen = target;
    closeSheet(dialog);
  }
</script>

<dialog class="sheet motion" bind:this={dialog} onclose={() => onclose(chosen)} aria-labelledby="play-title">
  <h3 id="play-title">Where do you watch?</h3>
  <p class="hint">The app must be installed and signed in to your account. You can change this in Quarters.</p>
  <div class="choices">
    <button class="btn primary" onclick={() => choose('app')}>Swiftfin app</button>
    <button class="btn" onclick={() => choose('jellyfin')} aria-describedby="jellyfin-app-hint">Jellyfin app</button>
    <p class="hint under" id="jellyfin-app-hint">Opens the app; find the title there.</p>
    <button class="btn" onclick={() => choose('web')}>Jellyfin website</button>
  </div>
  <div class="buttons"><button class="btn" onclick={() => choose(null)}>Cancel</button></div>
</dialog>

<style>
  .hint { color: var(--mist); font-size: 0.85rem; line-height: 1.45; margin: 0 0 0.9rem; }
  .choices { display: grid; gap: 0.5rem; }
  .choices .btn { min-height: 44px; }
  .hint.under { margin: -0.25rem 0 0.25rem; font-size: 0.8rem; }
</style>
