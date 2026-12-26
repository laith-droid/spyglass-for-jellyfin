<script lang="ts">
  import Harbour from './Harbour.svelte';
  const id = $props.id();
</script>

<div class="nightfall" aria-hidden="true">
  <svg width="100%" height="100%">
    <pattern id={id} width="421" height="310" patternUnits="userSpaceOnUse" fill="#c2ddff">
      <path d="M86 40l1 4 3 1-3 1-1 4-1-4-3-1 3-1zM354 149l1 3 2 1-2 1-1 3-1-3-2-1 2-1z"/>
      <path stroke="#a3ddff" stroke-width="1.6" stroke-linecap="round" d="M16 60h.1M393 202h.2M47 198h.4M375 96h.8M176 232h.2M139 84h.6M324 244h.5M288 32h.3"/>
      <path stroke="#95b4e9" d="M40 112h1M91 143h1M221 60h1M310 75h1M123 169h1M231 290h1M61 302h1M9 211h1M346 212h1M169 209h1M270 146h1M193 13h1M229 137h1M391 10h1M272 271h1M113 248h1M17 119h1M242 218h1M363 111h1"/>
    </pattern>
    <rect width="100%" height="100%" fill="url(#{id})"/>
  </svg>
  <div class="shore"><Harbour /></div>
</div>

<style>
  .nightfall { position: absolute; inset: 0; z-index: -1; pointer-events: none; overflow: hidden; background: radial-gradient(ellipse 70% 58% at 50% 15%, #15385a, transparent), var(--abyss); }
  svg { opacity: .75; mask-image: linear-gradient(#000, #0004 44%, transparent 75%, #000 90%); }
  .shore { position: absolute; bottom: 0; width: 100%; height: clamp(13rem, 35svh, 21rem); }
  @media (min-width: 760px) { .shore { height: min(49svh, 32rem); } }
  @media (prefers-reduced-motion: no-preference) {
    .shore { animation: high-tide var(--scene-duration) var(--ease); }
  }
  @keyframes high-tide { from { opacity: .45; transform: translateY(14px); } }
</style>
