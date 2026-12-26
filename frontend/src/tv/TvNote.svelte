<script lang="ts">
  import { tvNote } from './tvNote';
</script>

<!-- The live region stays in the page, so each new note is read out. -->
<div class="tv-note" role="status">
  {#if $tvNote}
    {#key $tvNote.n}<p>{$tvNote.text}</p>{/key}
  {/if}
</div>

<style>
  /* Inside the television's safe area; never takes focus or gets in the way of it. */
  .tv-note {
    position: fixed;
    z-index: 4;
    left: var(--safe-x);
    right: var(--safe-x);
    bottom: var(--safe-y);
    display: flex;
    justify-content: center;
    pointer-events: none;
  }
  p {
    margin: 0;
    padding: 0.7rem 1.2rem;
    border: 2px solid var(--sea-glass);
    border-radius: 0.75rem;
    background: var(--deep);
    color: var(--foam);
    box-shadow: 0 8px 24px #02070da6;
    font-size: 1.1rem;
    font-weight: 700;
    text-align: center;
  }
  @media (prefers-reduced-motion: no-preference) {
    p { animation: note-in var(--state-time) var(--ease); }
  }
  @keyframes note-in {
    from { opacity: 0; transform: translateY(8px); }
  }
</style>
