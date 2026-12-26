<script lang="ts">
  // Placeholder while data loads: a shimmer that moves like light under water. `poster` gives the 2:3 card shape.
  interface Props { poster?: boolean; width?: string; height?: string }
  let { poster = false, width = '100%', height = '1rem' }: Props = $props();
</script>

<span
  class="skeleton"
  class:poster
  style:width
  style:height={poster ? undefined : height}
  aria-hidden="true"
></span>

<style>
  .skeleton {
    position: relative;
    display: block;
    overflow: hidden;
    border-radius: 6px;
    background: var(--shallow);
  }
  .poster {
    aspect-ratio: 2 / 3;
    border-radius: var(--card-radius);
    background: linear-gradient(155deg, #1a3b57, var(--deep));
    box-shadow: inset 0 0 0 1px #7fcbff12;
  }
  @media (prefers-reduced-motion: no-preference) {
    .skeleton::before {
      content: '';
      position: absolute;
      inset: 0;
      background: linear-gradient(110deg, transparent 15%, #8ea7ba20 50%, transparent 85%);
      animation: shimmer var(--pulse-time) var(--ease-swell) infinite;
    }
  }
  @keyframes shimmer {
    from { transform: translateX(-100%); }
    80%, to { transform: translateX(100%); }
  }
</style>
