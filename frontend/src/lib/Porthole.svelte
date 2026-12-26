<script lang="ts">
  // The porthole at the top of Quarters (docs/design.md section 5): it takes on water as the
  // user's storage fills. Movies water at the bottom, TV on top, requests on their way as a
  // lighter layer above. The surface waves, sloshes when the level changes, a fish (sometimes a
  // jellyfish) swims by every 30-90 s, and bubbles rise when `bubbles` goes up (something Boarded).
  // Animation runs only while the page is visible, at most ~30 fps; reduced motion = still water.
  import { prefersReducedMotion } from 'svelte/motion';
  import { motionTime } from './motion';
  import StorageBar from './StorageBar.svelte';
  import { formatGB } from './storageBar.js';

  interface Props { movies: number; tv: number; reserved?: number; budget: number; bubbles?: number }
  let { movies, tv, reserved = 0, budget, bubbles = 0 }: Props = $props();

  const C = 100; // centre
  const R = 84; // inner radius of the glass
  const BOTTOM = C + R;
  const HEIGHT = 2 * R;

  let used = $derived(movies + tv + reserved);
  let over = $derived(budget > 0 && used > budget);
  // Fractions of the porthole, scaled so over-budget fills it exactly instead of overflowing.
  let scale = $derived(Math.max(used, budget));
  let target = $derived(scale > 0 && budget > 0 ? used / scale : 0);
  let reduced = $derived(prefersReducedMotion.current);

  const fillTime = motionTime('--scene-duration');
  const waveTime = motionTime('--wave-time');
  const bubbleTime = motionTime('--bob-time');
  const bubbleStep = motionTime('--state-time');
  let phase = $state(0);
  let level = $state(0); // shown fill, 0..1
  let amp = $state(2.6);
  let now = $state(0);

  interface Creature { kind: 'fish' | 'jelly'; start: number; dur: number; y: number; x: number; dir: 1 | -1 }
  let creature = $state<Creature | null>(null);
  let nextCreature = 0;
  interface Bubble { x: number; start: number; r: number; wobble: number }
  let rising = $state<Bubble[]>([]);
  let seenBubbles: number | null = null; // set on the first run, so bubbles only follow a change

  const surfaceY = (fill: number) => BOTTOM - fill * HEIGHT;

  // Slide one repeating profile instead of rebuilding each path every frame. Three
  // 132-unit waves cover the glass through one full wavelength of travel.
  const profile = 'M0 0q33 -2 66 0t66 0t66 0t66 0t66 0t66 0V200H0Z';
  let water = $derived(reduced ? 'M0 0H396V200H0Z' : profile);
  function wave(fill: number, height: number, offset: number): string {
    const x = -132 * ((phase + offset) % 1);
    return `translate(${x} ${surfaceY(fill)}) scale(1 ${height})`;
  }

  let topFill = $derived(level);
  let tvFill = $derived(used > 0 ? level * ((movies + tv) / used) : 0);
  let movieFill = $derived(used > 0 ? level * (movies / used) : 0);

  function schedule(t: number) {
    nextCreature = t + 30_000 + Math.random() * 60_000;
  }

  function spawn(t: number) {
    const top = surfaceY(level) + 14;
    if (BOTTOM - 14 - top < 20) return; // not enough water to swim in
    const jelly = Math.random() < 0.2;
    creature = {
      kind: jelly ? 'jelly' : 'fish',
      start: t,
      dur: motionTime(jelly ? '--float-time' : '--swim-time'),
      y: top + Math.random() * (BOTTOM - 14 - top),
      x: 60 + Math.random() * 80,
      dir: Math.random() < 0.5 ? 1 : -1,
    };
  }

  $effect(() => {
    // New bubbles each time the counter goes up.
    if (seenBubbles !== null && bubbles > seenBubbles && !reduced) {
      const t = performance.now();
      rising = [
        ...rising,
        ...Array.from({ length: 9 }, (_, i) => ({
          x: 70 + Math.random() * 60,
          start: t + i * bubbleStep,
          r: 2 + Math.random() * 3,
          wobble: Math.random() * Math.PI * 2,
        })),
      ];
    }
    seenBubbles = bubbles;
  });

  $effect(() => {
    if (reduced) {
      level = target;
      amp = 2.6;
      rising = [];
      creature = null;
      return;
    }
    // Sample StorageBar's CSS curve on our existing clock. A targetless effect
    // gives us the browser's eased progress without a second render loop.
    const fill = new KeyframeEffect(null, [], {
      duration: fillTime,
      easing: getComputedStyle(document.documentElement).getPropertyValue('--ease-gauge'),
      fill: 'both',
    });
    const clock = new Animation(fill);
    let from = 0;
    let to = 0;
    let started = 0;
    let raf = 0;
    let last = 0;
    schedule(performance.now() - 20_000); // first visitor a little sooner
    const tick = (t: number) => {
      raf = requestAnimationFrame(tick);
      if (t - last < 33) return;
      if (target !== to) {
        from = level;
        to = target;
        started = t;
      }
      if (level !== to) {
        clock.currentTime = t - started;
        const p = fill.getComputedTiming().progress ?? 1;
        level = p === 1 ? to : from + (to - from) * p;
        // Slosh at mid-fill, but never overshoot the reported level.
        amp = 2.6 + Math.min(7, Math.abs(to - from) * 24) * Math.sin(p * Math.PI);
      }
      last = t;
      now = t;
      phase = t / waveTime;
      if (creature && t - creature.start > creature.dur) {
        creature = null;
        schedule(t);
      }
      if (!creature && t > nextCreature) {
        spawn(t);
        if (!creature) schedule(t);
      }
      if (rising.length && rising.every((b) => t - b.start > bubbleTime)) rising = [];
    };
    const start = () => {
      cancelAnimationFrame(raf);
      last = performance.now();
      raf = requestAnimationFrame(tick);
    };
    const onVisibility = () => (document.visibilityState === 'visible' ? start() : cancelAnimationFrame(raf));
    document.addEventListener('visibilitychange', onVisibility);
    if (document.visibilityState === 'visible') start();
    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  });

  // Creature position for the current frame.
  let pos = $derived.by(() => {
    if (!creature) return null;
    const p = Math.min(1, (now - creature.start) / creature.dur);
    if (creature.kind === 'fish') {
      const x = creature.dir === 1 ? -20 + p * 240 : 220 - p * 240;
      return { x, y: creature.y + Math.sin(p * Math.PI * 4) * 3, flip: creature.dir === -1, pulse: 1, p };
    }
    const top = surfaceY(level) + 16;
    const y = BOTTOM + 10 - p * (BOTTOM + 10 - top);
    return { x: creature.x + Math.sin(p * Math.PI * 3) * 6, y, flip: false, pulse: 1 + Math.sin(p * Math.PI * 16) * 0.12, p };
  });

  const bolts = Array.from({ length: 8 }, (_, i) => {
    const a = (i / 8) * Math.PI * 2 + Math.PI / 8;
    return { x: C + 95 * Math.cos(a), y: C + 95 * Math.sin(a) };
  });
</script>

<figure class="porthole">
  <svg viewBox="0 0 200 200" role="img" aria-label={`${formatGB(used)} used of ${formatGB(budget)}`}>
    <defs>
      <clipPath id="glass"><circle cx={C} cy={C} r={R} /></clipPath>
      <radialGradient id="shade" cx=".5" cy=".46" r=".45">
        <stop offset=".55" stop-color="#071831" stop-opacity=".12" />
        <stop offset=".88" stop-color="#03132c" stop-opacity=".32" />
        <stop offset="1" stop-color="#001329" stop-opacity=".75" />
      </radialGradient>
      <linearGradient id="rim" x2=".24" y2="1">
        <stop stop-color="#fff1ae"/><stop offset=".28" stop-color="#df9f43"/>
        <stop offset=".5" stop-color="#9c612c"/><stop offset=".76" stop-color="#ffcf72"/><stop offset="1" stop-color="#945124"/>
      </linearGradient>
      <linearGradient id="sky" x2="0" y2="1">
        <stop stop-color="#0c1932"/><stop offset=".7" stop-color="#1b5074"/><stop offset="1" stop-color="#1487a5"/>
      </linearGradient>
      <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="6" height="6" fill="#4fd1c5" opacity="0.18" />
        <rect width="3" height="6" fill="#e6f0f6" opacity="0.22" />
      </pattern>
      <radialGradient id="jellyglow" cx="0.5" cy="0.5" r="0.5">
        <stop offset="0" stop-color="#d9a3f0" stop-opacity="0.7" />
        <stop offset="1" stop-color="#b36fd0" stop-opacity="0" />
      </radialGradient>
    </defs>

    <circle cx={C} cy={C} r="99" fill="#16273a" stroke="url(#rim)" stroke-width="1.5" />
    <circle cx={C} cy={C} r="92" fill="#091525" stroke="#081525" />
    <g clip-path="url(#glass)">
      <rect width="200" height="200" fill="url(#sky)" />
      <path d="M128 37a10 10 0 1 0 9 15 10 10 0 0 1-9-15" fill="#ffe7a3" />
      <path stroke="#b5eaff" stroke-linecap="round" stroke-width="2" d="M86 46h.1M113 33h.1M104 59h1M157 83h.1M62 68h.8M149 63h.2M43 93h.1M34 110h.5M64 49h.1M64 154h.5M116 132h.1"/>
      {#if topFill > 0.002}
        {#if reserved > 0}
          <clipPath id="incoming"><path d={water} transform={wave(topFill, amp, 0)} /></clipPath>
          <rect width="200" height="200" clip-path="url(#incoming)" fill="url(#hatch)" />
        {/if}
        {#if tv > 0}
          <path d={water} transform={wave(tvFill, reserved > 0 ? amp * 0.5 : amp, 0.1)} fill="var(--sea-glass)" />
        {/if}
        {#if movies > 0}
          <path d={water} transform={wave(movieFill, movieFill >= topFill - 0.001 ? amp : amp * 0.4, 0.22)} fill="var(--jelly-blue)" />
        {/if}
        <rect width="200" height="200" fill="url(#shade)" />
      {/if}

      {#if pos && creature?.kind === 'fish'}
        <g transform={`translate(${pos.x} ${pos.y}) scale(${pos.flip ? -1 : 1} 1)`} class="creature">
          <path d="M-9 0 C-4 -6 6 -6 9 0 C6 6 -4 6 -9 0 Z M-9 0 L-15 -5 L-14 0 L-15 5 Z" />
          <circle cx="5" cy="-1.2" r="0.9" class="eye" />
        </g>
      {/if}
      {#if pos && creature?.kind === 'jelly'}
        <g transform={`translate(${pos.x} ${pos.y}) scale(${pos.pulse} ${2 - pos.pulse})`}>
          <circle r="16" fill="url(#jellyglow)" />
          <path d="M-8 0 A8 7 0 0 1 8 0 Q5 2 3 0.5 Q0 2 -3 0.5 Q-5 2 -8 0Z" fill="#d9a3f0" opacity="0.9" />
          <path d="M-4 1 q-1.5 5 0.5 9 M0 1.5 q1.5 5 -0.5 10 M4 1 q-1.5 5 0.5 8" stroke="#d9a3f0" stroke-width="1" fill="none" opacity="0.8" />
        </g>
      {/if}
      {#each rising as b, i (i)}
        {@const p = (now - b.start) / bubbleTime}
        {#if p > 0 && p < 1}
          <circle
            transform={`translate(${b.x + Math.sin(p * 8 + b.wobble) * 3} ${BOTTOM - p * (BOTTOM - surfaceY(level))})`}
            r={b.r}
            class="bubble"
            opacity={1 - p * 0.6}
          />
        {/if}
      {/each}

      <path d="M35 71 A72 72 0 0 1 85 31 M163 131 A72 72 0 0 1 139 158" stroke="#b6f4ff" stroke-opacity="0.22" stroke-width="4" fill="none" stroke-linecap="round" />
      <path d="M43 69A67 67 0 0 1 65 45" stroke="#fff" stroke-opacity="0.38" stroke-width="2" fill="none" stroke-linecap="round" />
    </g>

    <circle cx={C} cy={C} r={R + 4} fill="none" class="rim" class:over stroke-width="7" />
    {#each bolts as b, i (i)}<circle cx={b.x} cy={b.y} r="2.6" class="bolt" />{/each}

    <text x={C} y={C - 7} class="amount">{budget > 0 ? formatGB(used) : '—'}</text>
    <text x={C} y={C + 12} class="unit">{budget > 0 ? (over ? `over by ${formatGB(used - budget)}` : `used of ${formatGB(budget)}`) : 'no space yet'}</text>
  </svg>

  {#if budget > 0}
    <!-- A straight scale for the same amounts as the glass and its caption. -->
    <div class="depth" aria-hidden="true">
      <StorageBar {movies} {tv} {reserved} {budget} compact />
    </div>
  {/if}
  <figcaption>
    {#if budget > 0}
      <span><i class="dot movies"></i>Movies <strong>{formatGB(movies)}</strong></span>
      <span><i class="dot tv"></i>TV <strong>{formatGB(tv)}</strong></span>
      {#if reserved}<span><i class="dot reserved"></i>On the way <strong>{formatGB(reserved)}</strong></span>{/if}
      {#if over}<span class="of danger">of {formatGB(budget)} · new requests paused</span>{/if}
    {:else}
      <span class="of">You have no space set yet. Ask the admins to give your quarters some room.</span>
    {/if}
  </figcaption>
</figure>

<style>
  .porthole {
    margin: 0 auto 0.5rem;
    display: flex;
    flex-direction: column;
    align-items: center;
    background: radial-gradient(ellipse min(80%, 22rem) 126px at 50% 88px, #0066985c, transparent);
  }
  svg { width: min(168px, 60vw); height: auto; overflow: visible; filter: drop-shadow(0 7px 12px #01091788); }
  @media (min-width: 680px) {
    .porthole { margin-top: -1.5rem; }
  }
  .rim { stroke: url(#rim); }
  .rim.over { stroke: var(--coral); }
  .bolt { fill: url(#rim); stroke: #0b1826; stroke-width: 1; }
  path[fill='var(--sea-glass)'], path[fill='var(--jelly-blue)'] { stroke: #b8ffff; stroke-width: 1.5; vector-effect: non-scaling-stroke; }
  .creature path { fill: none; stroke: var(--foam); stroke-opacity: 0.75; stroke-width: 1.3; stroke-linejoin: round; }
  .eye { fill: var(--foam); opacity: 0.8; }
  .bubble { fill: none; stroke: var(--foam); stroke-width: 1; }
  text { text-anchor: middle; fill: var(--foam); paint-order: stroke; stroke: #02070d; stroke-opacity: 0.45; stroke-width: 3px; }
  .amount { font-size: 28px; font-weight: 800; }
  .unit { font-size: 14px; font-weight: 700; stroke-opacity: 0.65; }
  .depth { width: min(100%, 22rem); margin-top: 0.55rem; }
  strong { color: var(--foam); }
  figcaption {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 0.25rem 1rem;
    margin-top: 0.7rem;
    color: var(--mist);
    font-size: 0.82rem;
    text-align: center;
  }
  @media (max-width: 399px) {
    figcaption { column-gap: 0.55rem; font-size: 0.8rem; }
  }
  .dot { display: inline-block; width: 0.6rem; height: 0.6rem; border-radius: 50%; margin-right: 0.25rem; vertical-align: 0.05em; }
  .dot.movies { background: var(--jelly-blue); }
  .dot.tv { background: var(--sea-glass); }
  .dot.reserved { background: repeating-linear-gradient(45deg, #4fd1c566 0 3px, #e6f0f633 3px 6px); }
  .of { color: var(--foam); }
  .danger { color: var(--coral); font-weight: 700; }
</style>
