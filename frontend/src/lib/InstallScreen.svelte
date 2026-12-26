<script lang="ts">
  import Nightfall from './Nightfall.svelte';
  // Guided install: full screen, only the steps for the device in hand, one step at a time.
  // Shown before sign-in (an installed iPhone app may not share Safari's sign-in) and from Quarters.
  import { installMethod, installSteps, isStandalone, stepParts, type PromptState } from './installGuide.js';
  import { installDevice, track } from './events';
  import { fullScreen } from './holdFocus.js';
  import { appInstalled, installPrompt, promptInstall } from './installPrompt';

  interface Props { oncontinue: () => void }
  let { oncontinue }: Props = $props();

  const ua = navigator.userAgent;
  const touchPoints = navigator.maxTouchPoints ?? 0;
  const standalone = isStandalone();
  track('install_view', installDevice(ua, touchPoints));

  // Android: give the browser about 3 seconds to offer its own prompt before showing the menu steps.
  let waited = $state(false);
  $effect(() => {
    const timer = setTimeout(() => (waited = true), 3000);
    return () => clearTimeout(timer);
  });

  let prompt: PromptState = $derived($installPrompt ? 'available' : waited ? 'none' : 'waiting');
  let method = $derived(installMethod({ ua, touchPoints, standalone, prompt }));
  let steps = $derived(installSteps(method, ua));
  let step = $state(0);
  let index = $derived(Math.min(step, Math.max(steps.length - 1, 0)));
  let current = $derived(steps[index]);

  // Android prompt: accepted shows "Installing…" until the browser says it is done.
  let accepted = $state(false);
  let installing = $state(false);
  async function install() {
    const event = $installPrompt;
    if (!event) return;
    installing = true;
    try {
      accepted = await promptInstall(event);
    } catch {
      // The prompt could not open: the menu steps take over.
    } finally {
      installing = false;
    }
  }

  // Inside another app's browser: copy the link so it can be pasted into Safari.
  let copied = $state(false);
  let copyFailed = $state(false);
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(location.href);
      copied = true;
      copyFailed = false;
    } catch {
      copyFailed = true;
    }
  }

  const homeScreen = $derived(method.startsWith('android') ? 'home screen' : 'Home Screen');
</script>

<div class="install" use:fullScreen role="dialog" aria-modal="true" aria-labelledby="install-title">
  <div class="body">
    <Nightfall />
    <img class="icon" src="/icons/icon.svg" alt="" width="88" height="88" />

    {#if $appInstalled || accepted}
      <h1 id="install-title">{$appInstalled ? 'Installed' : 'Installing…'}</h1>
      <p class="lead" role="status">
        {$appInstalled ? 'Installed. Open Spyglass from your home screen.' : 'Spyglass is being added to your home screen.'}
      </p>
    {:else if method === 'android-prompt'}
      <h1 id="install-title">Get the Spyglass app</h1>
      <p class="lead">It opens from your home screen like any other app.</p>
      <button class="btn primary big" onclick={install} disabled={installing}>Install Spyglass</button>
    {:else if method === 'android-wait'}
      <h1 id="install-title">Get the Spyglass app</h1>
      <p class="lead" aria-busy="true">One moment…</p>
    {:else if method === 'apple-in-app'}
      <h1 id="install-title">Open this page in Safari first</h1>
      <p class="lead">This app's own browser can't add Spyglass to your Home Screen. Copy the link, open Safari and paste it into the address bar.</p>
      <button class="btn primary big" class:copied onclick={copyLink}>{copied ? 'Link copied' : 'Copy link'}</button>
      {#if copyFailed}
        <label class="link">
          Copy this link:
          <input readonly value={location.href} onfocus={(e) => e.currentTarget.select()} />
        </label>
      {/if}
    {:else if current}
      <h1 id="install-title">Add Spyglass to your {homeScreen}</h1>
      <p class="lead">Then it opens like any other app.</p>
      <ol class="steps" aria-label="Steps">
        <li class="step" aria-current="step">
          <span class="num" aria-hidden="true">{index + 1}</span>
          <span class="symbol" aria-hidden="true">
            {#if current.icon === 'share'}
              <svg viewBox="0 0 24 24"><path d="M8.5 9H7a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-1.5 M12 3v11 M8.5 6.5L12 3l3.5 3.5" /></svg>
            {:else if current.icon === 'add'}
              <svg viewBox="0 0 24 24"><path d="M7 3.5h10A3.5 3.5 0 0 1 20.5 7v10a3.5 3.5 0 0 1-3.5 3.5H7A3.5 3.5 0 0 1 3.5 17V7A3.5 3.5 0 0 1 7 3.5z M12 8v8 M8 12h8" /></svg>
            {:else if current.icon === 'more'}
              <svg viewBox="0 0 24 24"><path class="dots" d="M5.5 12h.01 M12 12h.01 M18.5 12h.01" /></svg>
            {:else if current.icon === 'menu'}
              <svg viewBox="0 0 24 24"><path class="dots" d="M12 5.5v.01 M12 12v.01 M12 18.5v.01" /></svg>
            {:else if current.icon === 'app'}
              <img src="/icons/icon.svg" alt="" />
            {/if}
          </span>
          <span class="text">
            {#each stepParts(current.text) as part, i (i)}{#if part.bold}<strong>{part.text}</strong>{:else}{part.text}{/if}{/each}
          </span>
        </li>
      </ol>
      <p class="count">Step {index + 1} of {steps.length}<span class="guide-track" aria-hidden="true" style:--progress={(index + 1) / steps.length}></span></p>
      <div class="nav">
        <button class="btn" onclick={() => (step = index - 1)} disabled={index === 0}>Back</button>
        {#if index < steps.length - 1}
          <button class="btn primary" onclick={() => (step = index + 1)}>Next</button>
        {/if}
      </div>
    {/if}

    <button class="skip" onclick={oncontinue}>Continue in browser</button>
  </div>

  {#if current?.arrow && !$appInstalled && !accepted}
    <svg class="arrow {current.arrow}" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v15 M6 13l6 6 6-6" /></svg>
  {/if}
</div>

<style>
  .install {
    position: fixed;
    inset: 0;
    z-index: 20;
    overflow-y: auto;
    background: linear-gradient(to bottom, var(--abyss-top), var(--abyss) 60%), var(--abyss);
  }
  .body {
    box-sizing: border-box;
    min-height: 100%;
    position: relative;
    padding: 2.5rem max(1rem, (100% - 348px) / 2) max(9rem, 20svh);
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: stretch;
    text-align: center;
    gap: 0.9rem;
  }
  .icon { align-self: center; width: 88px; height: 88px; border-radius: 22%; box-shadow: 0 8px 30px #00a4dc33; }
  h1 { margin: 0.4rem 0 0; font-size: 1.4rem; overflow-wrap: anywhere; }
  .lead { margin: 0; color: var(--mist); }
  .big { padding: 0.9rem; font-size: 1.05rem; min-height: 48px; }
  .steps { list-style: none; margin: 0.6rem 0 0; padding: 0; }
  .step {
    display: grid;
    grid-template-columns: auto 1fr;
    grid-template-areas: 'num symbol' 'text text';
    align-items: center;
    gap: 0.9rem;
    padding: 1.2rem 1rem;
    border: 1px solid var(--line);
    border-radius: var(--sheet-radius);
    background: var(--panel);
    box-shadow: var(--panel-shadow);
    text-align: left;
  }
  .num {
    grid-area: num;
    display: grid;
    place-items: center;
    width: 2rem;
    height: 2rem;
    border-radius: 50%;
    background: var(--jelly-blue);
    color: #03121d;
    font-weight: 700;
  }
  .symbol { grid-area: symbol; display: flex; justify-content: flex-end; color: var(--jelly-blue); }
  .symbol svg { width: 44px; height: 44px; fill: none; stroke: currentColor; stroke-width: 1.75; stroke-linecap: round; stroke-linejoin: round; }
  .symbol .dots { stroke-width: 3.5; }
  .symbol img { width: 44px; height: 44px; border-radius: 22%; }
  .text { grid-area: text; font-size: 1.25rem; line-height: 1.45; overflow-wrap: anywhere; }
  .text strong { color: var(--foam); font-weight: 700; }
  .count { margin: 0; color: var(--mist); font-size: 0.85rem; }
  .nav { display: flex; justify-content: center; gap: 0.6rem; }
  .nav .btn { min-width: 6.5rem; min-height: 44px; }
  .link { display: grid; gap: 0.35rem; text-align: left; color: var(--mist); font-size: 0.9rem; }
  .skip {
    align-self: center;
    text-shadow: 0 1px 4px #030f1a;
    margin-top: 0.8rem;
    min-height: 44px;
    padding: 0.4rem 0.8rem;
    border: 0;
    background: none;
    color: var(--mist);
    font: inherit;
    font-size: 0.9rem;
    text-decoration: underline;
    cursor: pointer;
  }
  /* Points at Share where its spot is known: bottom middle (iPhone Safari before 26) or top right (iPad). */
  .arrow {
    position: fixed;
    width: 40px;
    height: 40px;
    fill: none;
    stroke: var(--brass);
    stroke-width: 2.25;
    stroke-linecap: round;
    stroke-linejoin: round;
    transform: rotate(var(--direction, 0deg));
  }
  .arrow.bottom { bottom: 0.75rem; left: calc(50% - 20px); }
  .arrow.top-right { top: 0.75rem; right: 1.25rem; --direction: 180deg; }
  @media (prefers-reduced-motion: no-preference) {
    .arrow { animation: nudge var(--pulse-time) var(--ease-swell) infinite alternate; }
    .step, .icon { animation: surface var(--panel-time) var(--ease); }
    .symbol svg, .symbol img { animation: symbol-in var(--state-time) var(--ease); }
  }
  @keyframes symbol-in {
    from { opacity: 0; transform: scale(.8); }
  }
  @keyframes nudge {
    from { transform: rotate(var(--direction, 0deg)) translateY(-6px); }
    to { transform: rotate(var(--direction, 0deg)) translateY(6px); }
  }
</style>
