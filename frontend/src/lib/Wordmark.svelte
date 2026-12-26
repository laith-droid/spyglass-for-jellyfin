<script lang="ts">
  // "Spyglass" wordmark with the lens icon, set in Fredoka 700 (SIL OFL 1.1), all caps (one weight bundled, so no faux bold).
  // The caps come from CSS, so screen readers still read the word, not the letters.
  interface Props { size?: 'small' | 'large' }
  let { size = 'small' }: Props = $props();
</script>

<span class="wordmark {size}">
  {#if size === 'large'}
    <svg class="night" viewBox="0 0 240 112" aria-hidden="true">
      <g class="stars">
        <path d="M48 29 Q49 35 53 35 Q49 35 48 41 Q47 35 43 35 Q47 35 48 29 M188 67 Q189 74 194 74 Q189 74 188 81 Q187 74 182 74 Q187 74 188 67" />
        <circle cx="211" cy="42" r="1" /><circle cx="24" cy="68" r="1" />
      </g>
      <circle cx="179" cy="21" r="1.6" /><circle cx="56" cy="83" r="1.4" />
      <circle cx="201" cy="59" r="1" /><circle cx="37" cy="48" r="1" />
    </svg>
  {/if}
  <img src="/icons/icon.svg" alt="" />
  <span>Spyglass</span>
</span>

<style>
  .wordmark { display: inline-flex; align-items: center; gap: 0.5em; font-family: var(--font-wordmark, inherit); }
  .wordmark span { font-weight: 700; font-synthesis: none; text-transform: uppercase; letter-spacing: 0.05em; color: var(--foam); }
  img { border-radius: 50%; object-fit: cover; object-position: center; }
  .small span { font-size: 1.2rem; }
  .small img { width: 2rem; height: 2rem; box-shadow: 0 0 14px #00a4dc38; }
  .large { position: relative; flex-direction: column; gap: 0.55rem; }
  .large span { font-size: 2.45rem; letter-spacing: 0.06em; text-shadow: 0 4px 20px #79d9ff30; }
  .large img { width: 100px; height: 100px; box-shadow: 0 0 0 1px #6098b069, 0 0 0 7px #6bcdff09, 0 0 60px #00acff55; }
  .night { position: absolute; top: -12px; width: 240px; fill: var(--mist); pointer-events: none; }
  .stars { fill: var(--foam); opacity: 0.65; }

  @media (prefers-reduced-motion: no-preference) {
    .large img { animation: emblem var(--scene-duration) var(--ease); }
    .large span { animation: surface var(--scene-duration) var(--ease) var(--stagger) backwards; }
    .night { animation: surface var(--scene-duration) var(--ease) calc(2 * var(--stagger)) backwards; }
    .stars { animation: starlight var(--star-time) var(--ease-swell) infinite alternate; }
  }
  @keyframes emblem { from { opacity: 0.35; transform: translateY(10px) scale(0.92) rotate(-5deg); } }
  @keyframes starlight { from { opacity: 0.4; } to { opacity: 0.85; } }
</style>
