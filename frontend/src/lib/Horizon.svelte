<script lang="ts">
  // Companion illustrations for the two quiet empty states. The brass and the lens
  // echo the app icon. Both silhouettes share a patch of moonlit water.
  let { book = false, compact = false }: { book?: boolean; compact?: boolean } = $props();
</script>

<div class="horizon" class:compact aria-hidden="true">
  <svg viewBox="0 0 400 234">
    <defs>
      <linearGradient id="gold" x2="0" y2="1">
        <stop stop-color="#ffd273"/><stop offset=".23" stop-color="#fff3bc"/>
        <stop offset=".48" stop-color="#f6bc59"/><stop offset=".8" stop-color="#b46824"/>
        <stop offset="1" stop-color="#f0ac4b"/>
      </linearGradient>
      <linearGradient id="barrel" x2="0" y2="1">
        <stop stop-color="#1d6890"/><stop offset=".2" stop-color="#4badd4"/>
        <stop offset=".5" stop-color="#215481"/><stop offset=".85" stop-color="#122f56"/>
        <stop offset="1" stop-color="#2e6186"/>
      </linearGradient>
      <linearGradient id="lens" x2=".85" y2=".85">
        <stop stop-color="#8bf7ef"/><stop offset=".42" stop-color="#559eef"/>
        <stop offset=".75" stop-color="#7145c4"/><stop offset="1" stop-color="#e997f4"/>
      </linearGradient>
      <linearGradient id="shoal" x2="0" y2="1">
        <stop stop-color="#0a7a9b" stop-opacity=".85"/><stop offset="1" stop-color="#153553" stop-opacity="0"/>
      </linearGradient>
      <radialGradient id="haze"><stop stop-color="#217aa5" stop-opacity=".56"/><stop offset="1" stop-color="#155286" stop-opacity="0"/></radialGradient>
      <path id="star" d="M0-9Q1-1 7 0Q1 1 0 9Q-1 1-7 0Q-1-1 0-9"/>
    </defs>
    <!-- Open the view out from the centre like the field of a lens. -->
    <clipPath id="field"><circle class="field" cx="200" cy="128" r="245" /></clipPath>
    <g clip-path="url(#field)">
    <ellipse cx="200" cy="128" rx="195" ry="115" fill="url(#haze)"/>
    <g fill="#95d7ef">
      <path stroke="#93ceea" stroke-width="2" stroke-linecap="round" d="M62 91h.1 M119 107h.6 M165 39h.2 M144 72h.4 M230 20h.2 M313 93h.4 M319 48h.6 M181 84h.5 M289 133h1 M352 112h.2 M232 126h.4 M88 131h.2"/>
      <use href="#star" x="92" y="74"/><use href="#star" x="306" y="116"/>
      <use href="#star" transform="translate(200 54) scale(.58)" fill="#ffdd82"/>
      <use href="#star" transform="translate(340 69) scale(.55)"/>
    </g>
    <path fill="#26547b" opacity=".54" d="M6 173q19-3 38-16l16 6 26-13 11 3 10-4 41 17 27 7ZM244 174l38-14 10 2 23-14 22 6 15-10 70 28Z"/>
    <path fill="#0b2a48" d="M0 175v-33l41 15 19 1 34 8 40 9ZM256 175l55-11 33-3 41-12 32 4v22Z"/>
    <g class="wave-drift far">
      <path d="M0 174q25-8 50 0t50 0t50 0t50 0t50 0t50 0t50 0t50 0t50 0t50 0v56H0Z" fill="url(#shoal)"/>
      <path d="M0 174q25-8 50 0t50 0t50 0t50 0t50 0t50 0t50 0t50 0t50 0t50 0" fill="none" stroke="#59d9d4" stroke-width="1.8"/>
      {#each [0, 100, 200, 300, 400] as x (x)}
        <path transform="translate({x})" d="M18 179h18m-21 4h9m31-3h12" stroke="#a9dfdf" opacity=".7"/>
      {/each}
    </g>
    <g class="wave-drift near">
      <path d="M-120 191q30-10 60 0t60 0t60 0t60 0t60 0t60 0t60 0t60 0t60 0" fill="none" stroke="#37b6df" stroke-width="2.5"/>
    </g>
    <path stroke="#44dedd" stroke-linecap="round" stroke-width="2" opacity=".55" d="M98 201h21m12 7h40m27-5h17m21 5h36m6-9h19m-129 18h21"/>
    <g transform="translate(200 100)">
      {#if book}
        <g class="book">
          <path d="M-75-38Q-30-46 0-24Q30-46 75-38L82 51Q37 40 9 58Q0 64-9 58Q-37 40-82 51Z" fill="url(#barrel)" stroke="#67cbec" stroke-width="2"/>
          <path d="M-68-46Q-22-56 0-33Q22-56 68-46L74 44Q34 35 0 52Q-34 35-74 44Z" fill="#f6dba1" stroke="#b77c3f" stroke-width="3"/>
          {#each [-1, 1] as side (side)}
            <g transform="scale({side} 1)">
              <path fill="#fff1cc" d="M0-33Q23-59 65-50L70 36Q26 29 0 50Z"/>
              <path fill="none" stroke="#a37449" stroke-width="3" opacity=".6" stroke-linecap="round" d="M13-19q16-10 38-9M13-5q16-10 36-9M13 9q18-10 41-9M13 23q13-8 25-8"/>
            </g>
          {/each}
          <path d="M0-33V51" stroke="#c38f59" stroke-width="3"/>
          <path d="M31 35l16-2 2 36-9-6-7 7Z" fill="#ef7955"/>
        </g>
      {:else}
        <g class="scope" stroke="#714125" stroke-width="1.4">
          <rect x="-98" y="-10" width="43" height="20" rx="4" fill="url(#gold)"/>
          <rect x="-103" y="-14" width="12" height="28" rx="4" fill="url(#barrel)" stroke="#e7a44a" stroke-width="2.5"/>
          <rect x="-66" y="-16" width="60" height="32" rx="5" fill="url(#gold)"/>
          <rect x="-59" y="-16" width="4" height="32" rx="2" fill="#75461f" opacity=".62"/>
          <rect x="-17" y="-23" width="58" height="46" rx="6" fill="url(#gold)"/>
          <path fill="url(#barrel)" d="M-6-23h43v46H-6Z"/>
          <rect x="34" y="-29" width="59" height="58" rx="7" fill="url(#gold)"/>
          <path fill="url(#barrel)" d="M43-29h39v58H43Z"/>
          <path d="M49-28v56m26-56v56" stroke="#66c7e6" opacity=".52"/>
          <rect x="82" y="-33" width="17" height="66" rx="6" fill="url(#gold)"/>
          <ellipse cx="98" rx="12" ry="32" fill="#392542" stroke="#ffe093" stroke-width="3"/>
          <ellipse cx="99" rx="8" ry="27" fill="url(#lens)" stroke="none"/>
          <path d="M99-20q4 7 3 15" fill="none" stroke="#dbfffe" stroke-width="3" stroke-linecap="round"/>
          <g transform="translate(87 -25)"><use class="glint" href="#star" fill="white" stroke="none"/></g>
        </g>
      {/if}
    </g>
    </g>
  </svg>
</div>

<style>
  .horizon { display: grid; justify-items: center; margin: clamp(1rem, 8svh, 7rem) 0 0; }
  svg { width: min(100%, 27rem); mask-image: linear-gradient(90deg, transparent, black 23% 77%, transparent); }
  .compact { margin: 0; }
  .compact svg { width: 9rem; }
  .far { --travel: -100px; --period: var(--drift-time); }
  .near { --travel: 120px; --period: calc(var(--drift-time) * 1.25); }
  .scope { transform: rotate(-24deg); }
  .book { transform: rotate(-7deg); }
  .glint { transform-origin: 0 0; }
  @media (prefers-reduced-motion: no-preference) {
    .field { transform-origin: 200px 128px; animation: field-of-view var(--scene-duration) var(--ease); }
    .scope { animation: sight var(--scene-duration) var(--ease); }
    .glint { animation: glint var(--turn-time) var(--ease) var(--panel-time) backwards; }
    .book { animation: open-book var(--scene-duration) var(--ease); }
  }
  @keyframes field-of-view { from { transform: scale(.3); } }
  @keyframes sight { from { transform: translate(-8px, 9px) rotate(-12deg) scale(.88); } }
  @keyframes glint { from { transform: scale(0); } 42% { transform: scale(1.65); } }
  @keyframes open-book { from { transform: translateY(8px) rotate(-12deg) scaleX(.7); } }
</style>
