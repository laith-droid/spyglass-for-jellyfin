<script lang="ts">
  // The sea meets the sky at 68%. Stretch the coast to the viewport, not the lantern or moon.
  let { moon = false }: { moon?: boolean } = $props();
  const id = $props.id();
</script>

<div class="harbour" aria-hidden="true">
  <svg class="coast" viewBox="0 0 520 200" preserveAspectRatio="none">
    <defs>
      <linearGradient id="{id}-sea" x2="0" y2="1">
        <stop stop-color="#2795ab"/><stop offset=".16" stop-color="#185580"/>
        <stop offset=".58" stop-color="#0d3256"/><stop offset="1" stop-color="#071829"/>
      </linearGradient>
      <pattern id="{id}-ripple" width="160" height="31" patternUnits="userSpaceOnUse">
        <path d="M3 3h15l-6 1H2 M51 9h30l-23 1 M87 5h6l5 .6H87 M126 22h24l-7 1h-18 M37 28h11l2 .7H39 M5 18h25l-12 1H5 M62 22h9l4 .6H62" fill="#79eafa" opacity=".3"/>
        <path d="M70 14h45l-15 1H83 M27 11h18l-7 .7H21 M131 6h28l-14 1.5h-9 M88 26h34l-12 2H95" fill="#06172b" opacity=".4"/>
      </pattern>
    </defs>
    <!-- Two distant ridges, then the near headlands. -->
    <path fill="#315985" d="M0 88l33 11 25 3 55 16 32-5 24 5 8-1 32 7 39 4 35 6 31-8 28-3 15-6 20 2 23-6 11 1 58-16 51 1v43H0Z"/>
    <path fill="#173756" d="M0 94l75 14 52 11 19 1 41 8 20 1 42 8H0M520 91l-65 18-31 7-17 6-25 1-22 6-36 3-16 6h212Z"/>
    <path fill="#0b233c" d="M520 107l-26 4-17 9-20 2-6 5-29 1-8 5-45 4h151Z"/>
    <path fill="#ffcf83" d="M449 130h2v1.6h-2zM456 129h3v2h-3zM469 126h2v2h-2zM476 126h2v2h-2zM483 122h3v2h-3zM497 120h1.5v1.5H497zM429 133h2v1h-2z"/>
    <rect y="136" width="520" height="65" fill="url(#{id}-sea)"/>
    <path fill="#081b30" d="M0 106l10 4 7 6 34-4 11 4 25-3 8 6 12 2 11 6 16 1 6 4 12 2 4 4 39 4-81 1-68 6-46-1Z"/>
    <path fill="#0a2138" d="M520 128l-44 8-55 3 30 2 29 1 40 9Z"/>
    <path fill="#041528" opacity=".6" d="M0 146l131-4-7 2-51 3 10 2-57 4 18 2-44 4M520 143l-45-1-14 2 32 3-5 1 32 6"/>
    <rect class="wave-drift" x="-160" y="144" width="680" height="56" fill="url(#{id}-ripple)"/>
    <path fill="#ffcb7d" opacity=".6" d="M72 146h11l-7 1M74 149h6l-3 1M71 153h5l-2 .8M77 156h6l-3 1M70 160h4v1h-4M76 165h6l-3 .7"/>
  </svg>
  <svg class="beacon" viewBox="0 0 100 100">
    <defs>
      <linearGradient id="{id}-light">
        <stop stop-color="#ffde9b" stop-opacity=".48"/><stop offset="1" stop-color="#ffdfaa" stop-opacity="0"/>
      </linearGradient>
      <radialGradient id="{id}-bloom"><stop stop-color="#fff1b6"/><stop offset=".26" stop-color="#ffbf62" stop-opacity=".55"/><stop offset="1" stop-color="#ffb04c" stop-opacity="0"/></radialGradient>
    </defs>
    <path class="beam" fill="url(#{id}-light)" d="M51 29l207-57v58L51 35Z"/>
    <path fill="#94acc5" d="M43 40h14l6 53H37Z"/>
    <path fill="#122d4a" d="M43 40h8v52H37Z"/>
    <path fill="#c05a4a" d="M41 53h17l1.7 13H40Z"/>
    <path fill="#682f3a" d="M41 53h10v13H40Z"/>
    <path fill="#07192b" d="M31 85h8v-6h7v10h17l2-5 7 5 8 1 7 5H12l9-4 7-1ZM37 36h26v5H37zM42 26v10h16V26h4L50 16 38 26Z"/>
    <path stroke="#07192b" stroke-width="2" d="M50 20v-9M38 37v-6m24 6v-6"/>
    <path fill="#ffcb71" d="M53 47h2v4h-2zM53 70h3v5h-3z"/>
    <circle cx="50" cy="31" r="32" fill="url(#{id}-bloom)"/>
    <rect x="45" y="27" width="10" height="9" rx="1" fill="#fff7cc"/>
  </svg>
  {#if moon}
    <svg class="moon" viewBox="0 0 100 200">
      <path fill="#fff5cf" d="M54 23a12 12 0 1 0 8 18 11 11 0 0 1-8-18"/>
      <path fill="#ffe6af" opacity=".75" d="M38 137h25l-6 1H42M41 140h11l2 1H41M52 143h10l-6 1H45M36 147h18l-3 1H37M51 152h16l-9 1H47M35 157h14l-4 1h-7M54 164h8l-5 1h-4M41 170h9l-4 1Z"/>
    </svg>
  {/if}
</div>

<style>
  .harbour, .coast { position: absolute; inset: 0; width: 100%; height: 100%; overflow: hidden; pointer-events: none; }
  .harbour { background: radial-gradient(ellipse 80% 53% at 54% 69%, #6483b1, #205782 42%, transparent 100%); }
  .wave-drift { --period: calc(2 * var(--drift-time)); --travel: 160px; }
  .beacon, .moon { position: absolute; width: auto; transform: translateX(-50%); overflow: visible; }
  .beacon { left: 15%; height: 31%; bottom: 38%; }
  .beam { transform-origin: 51px 32px; }
  @media (prefers-reduced-motion: no-preference) {
    .beam { animation: light-up calc(2 * var(--scene-duration)) var(--ease) var(--state-time) backwards; }
  }
  @keyframes light-up { from { opacity: 0; transform: rotate(12deg) scaleX(.3); } }
  .moon { left: 81%; height: 100%; background: radial-gradient(circle at 50% 17%, #ffe6af45, transparent 24%); }
</style>
