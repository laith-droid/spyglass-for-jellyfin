<script lang="ts">
  import Harbour from './Harbour.svelte';
  // The Flare tab's scene (docs/design.md section 6): a dinghy bobbing on a night sea. Every flare
  // that is still burning hangs in the sky, flickering, until it is resolved. `launching` is the id
  // of a flare just sent: a trail shoots up from the dinghy to its place and it bursts alight.
  // The still scene is the final state, including a newly sent flare.
  interface Props { flares: { id: number; title: string; caption: string }[]; launching?: number | null }
  let { flares, launching = null }: Props = $props();

  const W = 360;
  const BOAT = { x: 180, y: 140 };

  // A stable place in the sky for each flare (same id → same spot), spread out by a cheap hash.
  function place(id: number) {
    const h = Math.imul(id ^ 0x9e3779b9, 2654435761) >>> 0;
    return { x: 36 + (h % 288), y: 26 + ((h >>> 9) % 62) };
  }

  const stars = Array.from({ length: 34 }, (_, i) => {
    const h = Math.imul(i + 7, 2246822519) >>> 0;
    return { x: h % W, y: (h >>> 10) % 120, r: 0.5 + ((h >>> 20) % 10) / 10, d: (h >>> 4) % 5 };
  });

  let target = $derived(launching !== null ? place(launching) : null);
  let trail = $derived(
    target ? `M${BOAT.x} ${BOAT.y - 6} Q${(BOAT.x + target.x) / 2 + 20} ${target.y + 40} ${target.x} ${target.y}` : '',
  );
</script>

<div class="seascape">
<Harbour moon />
<svg viewBox="0 0 {W} 200" role="img" aria-label={flares.length
  ? `${flares.length} flare${flares.length > 1 ? 's' : ''} burning`
  : 'A calm night sea with a dinghy'}>
  <defs>
    <linearGradient id="hull" x2="0" y2="1">
      <stop stop-color="#ffac58"/><stop offset="1" stop-color="#db4b2c"/>
    </linearGradient>
    <radialGradient id="flareglow" cx="0.5" cy="0.5" r="0.5">
      <stop offset="0" stop-color="#fff3c4" stop-opacity="0.95" />
      <stop offset="0.25" stop-color="#ffb35c" stop-opacity="0.7" />
      <stop offset="1" stop-color="#ff7a6b" stop-opacity="0" />
    </radialGradient>
  </defs>

  <path fill="#d1efff" d="M116 24l1 3 3 1-3 1-1 3-1-3-3-1 3-1zM247 72l1 4 3 1-3 1-1 4-1-4-3-1 3-1z" />
  <!-- One twinkle per phase rather than one animation for every star. -->
  {#each [0, 1, 2, 3, 4] as phase (phase)}
    <g class="star" style:--phase={phase}>
      {#each stars.filter((s) => s.d === phase) as s (s)}
        <circle cx={s.x} cy={s.y} r={s.r} />
      {/each}
    </g>
  {/each}


  <!-- Flares still burning. -->
  {#each flares as f (f.id)}
    {@const p = place(f.id)}
    <g class="flare" class:fresh={f.id === launching} transform={`translate(${p.x} ${p.y})`}>
      <title>{f.title}: {f.caption}</title>
      <line x1="0" y1="-14" x2="0" y2="-4" class="chute" />
      <circle r="16" fill="url(#flareglow)" class="halo" />
      <path fill="#ffc173" d="M0-11L1-2 7-7 3-1 11 0 3 1 7 7 1 3 0 11-1 3-7 7-3 1-11 0-3-1-7-7-1-2Z" />
      <circle r="2.6" fill="#fff6d8" />
    </g>
  {/each}

  {#if target}
    {#key launching}
      <!-- Reveal the fixed curve from the dinghy up, without animating its stroke. -->
      <clipPath id="flight">
        <rect class="reveal" y={target.y - 2} width={W} height={200} style:--rise={`${BOAT.y - target.y}px`} />
      </clipPath>
      <path d={trail} class="trail" clip-path="url(#flight)" />
      <circle cx={target.x} cy={target.y} r="4" class="burst" />
    {/key}
  {/if}

  <!-- The sea and the dinghy. -->
  <path class="sea back" fill="#0a213d" opacity=".8" d="M131 153q45-9 102-1l-35 3 12 2-55 1 14-3Z"/>
  <g class="boat" transform={`translate(${BOAT.x} ${BOAT.y}) scale(1.35)`}>
    <g class="bob">
      <path d="M-27 -3 Q0 0 27 -4 Q24 6 15 9 H-16Z" fill="url(#hull)" stroke="#5f2f30" />
      <path d="M-24 0 Q0 3 25-1" fill="none" stroke="#fff2cb" stroke-width="1.8" />
      <path d="M-28 -4 Q0 -1 27 -5" fill="none" stroke="#ffbd75" stroke-width="2" stroke-linecap="round" />
      <path d="M3 -4v-15h6" stroke="#291d22" stroke-width="1.6" fill="none" />
      <circle cx="8" cy="-12" r="15" fill="url(#flareglow)" />
      <rect x="6" y="-16" width="4" height="7" rx="1" fill="#fff8c8" />
      <path d="M-23 -13L-6 5" stroke="#58372b" stroke-width="3" stroke-linecap="round" />
      <path d="M-23 -13L-6 5" stroke="#eec37d" stroke-width="1.6" stroke-linecap="round" />
    </g>
  </g>
  <path class="sea front" stroke="#7ce7ea" stroke-linecap="round" opacity=".8" d="M121 152h12m5 1h20m41-1h20m5 1h14m-74 6h26m-39 4h11m38 0h12" />
</svg>
</div>

<style>
  .seascape { position: relative; height: min(48vw, 200px); overflow: hidden; background: linear-gradient(#071324, #122e50); border-radius: 18px; border: 1px solid #2a485e; }
  svg { position: relative; display: block; width: 100%; height: 100%; }
  .star { fill: #dfe9f2; opacity: 0.6; }
  .bob { transform-origin: 0 4px; }
  @media (prefers-reduced-motion: no-preference) {
    .star { animation: twinkle var(--star-time) var(--ease-swell) calc(var(--phase) * var(--star-time) / -5) infinite alternate; }
    .sea.back { animation: swell var(--swell-time) var(--ease-swell) infinite alternate; }
    .sea.front { animation: swell var(--wave-time) var(--ease-swell) infinite alternate-reverse; }
    .bob { animation: bob var(--bob-time) var(--ease-swell) infinite; }
    .halo { animation: flicker var(--pulse-time) var(--ease-swell) infinite alternate; }
  }
  @keyframes twinkle { from { opacity: 0.25; } to { opacity: 0.75; } }
  @keyframes swell { from { transform: translateX(-14px); } to { transform: translateX(14px); } }
  @keyframes bob {
    0%, 100% { transform: translateY(0) rotate(-3deg); }
    50% { transform: translateY(2.5px) rotate(3deg); }
  }
  .chute { stroke: #e6f0f6; stroke-opacity: 0.35; stroke-width: 0.8; }
  .halo { transform-origin: center; transform-box: fill-box; }
  @keyframes flicker {
    0% { opacity: 0.75; transform: scale(0.92); }
    40% { opacity: 1; transform: scale(1.05); }
    100% { opacity: 0.85; transform: scale(0.97); }
  }
  .trail { fill: none; stroke: #ffd59a; stroke-width: 1.6; stroke-linecap: round; opacity: 0; }
  .burst {
    fill: none;
    stroke: #fff0c2;
    stroke-width: 1.5;
    opacity: 0;
    transform-box: fill-box;
    transform-origin: center;
  }
  /* The burst, flare and confirmation all arrive when the trail reaches the top. */
  @media (prefers-reduced-motion: no-preference) {
    .reveal { animation: shoot var(--launch-time) var(--ease); }
    .trail { animation: vanish var(--pulse-time) var(--ease-away) var(--launch-time) backwards; }
    .fresh { animation: fade-in var(--panel-time) var(--ease) var(--launch-time) backwards; }
    .burst { animation: burst calc(2 * var(--scene-duration)) var(--ease) var(--launch-time); }
  }
  @keyframes shoot { from { transform: translateY(var(--rise)); } }
  @keyframes vanish { from { opacity: 1; } }
  @keyframes burst {
    0% { opacity: 1; transform: scale(0.5); }
    100% { opacity: 0; transform: scale(5); }
  }
</style>
