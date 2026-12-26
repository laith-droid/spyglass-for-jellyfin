<script lang="ts">
  import Nightfall from './Nightfall.svelte';
  // Welcome guide: three full-screen cards after the first sign-in on a device (and from Quarters).
  // Skip is always there; Skip and Done both remember it on this device. Finishing on iPhone/iPad makes
  // Play open Swiftfin, since that is the app the guide just set up; Skip leaves that choice alone.
  import { getServer, getUsage } from './api';
  import { fullScreen } from './holdFocus.js';
  import { setPlayTarget } from './playTarget.js';
  import { tvMode } from './tvSeam';
  import { connectLine, markWelcomeSeen, spaceLine, TV_NOTE, watchApp } from './welcomeGuide.js';

  interface Props { onclose: () => void }
  let { onclose }: Props = $props();

  const ua = navigator.userAgent;
  const touchPoints = navigator.maxTouchPoints ?? 0;

  let space = $state('');
  let server = $state('');
  let serverError = $state(false);
  getUsage()
    .then((u) => (space = spaceLine(u.budget)))
    .catch(() => {});
  getServer()
    .then((s) => (server = s.url))
    .catch(() => (serverError = true));

  let app = $derived(watchApp(ua, touchPoints, server));

  // On a TV the phone/app install steps make no sense: two cards, welcome and how to use the remote.
  const tv = tvMode();
  const TOTAL = tv ? 2 : 3;
  let step = $state(0);
  let heading = $state<HTMLHeadingElement | null>(null);

  // Opening and each new card move focus to the card's title so a screen reader reads it out.
  // On a TV the remote's navigation puts focus on the primary button instead.
  $effect(() => {
    if (!tv) heading?.focus();
  });
  function go(to: number) {
    step = to;
  }

  function skip() {
    markWelcomeSeen();
    onclose();
  }

  function finish() {
    markWelcomeSeen();
    if (app.apple) setPlayTarget('app');
    onclose();
  }

  let copied = $state(false);
  let copyFailed = $state(false);
  async function copyServer() {
    try {
      await navigator.clipboard.writeText(server);
      copied = true;
      copyFailed = false;
    } catch {
      copied = false;
      copyFailed = true;
    }
  }

  function onkeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') skip();
  }
</script>

<svelte:window {onkeydown} />

<div class="welcome" class:tv use:fullScreen role="dialog" aria-modal="true" aria-labelledby="welcome-title" data-tv-dialog={tv ? '' : undefined}>
  <button class="skip" data-tv-back onclick={skip}>Skip</button>
  <div class="body">
    <Nightfall />
    <img class="icon" src="/icons/icon.svg" alt="" width="72" height="72" />

    {#if step === 0}
      <h1 id="welcome-title" tabindex="-1" bind:this={heading}>Welcome aboard</h1>
      <p class="lead">Search for a movie or show. If we have it, play it. If not, request it.</p>
      {#if space}<p class="space">{space}</p>{/if}
    {:else if tv}
      <h1 id="welcome-title" tabindex="-1" bind:this={heading}>Using the remote</h1>
      <p class="lead">Use the arrows to move around and Select to choose.</p>
      <p class="lead">Press Back to go up one step.</p>
    {:else if step === 1}
      <h1 id="welcome-title" tabindex="-1" bind:this={heading}>Get the app to watch on</h1>
      {#if app.kind === 'web'}
        <p class="lead">On this computer, watch on the Jellyfin website.</p>
        {#if app.href}
          <a class="btn primary big" href={app.href} target="_blank" rel="noopener noreferrer">Open the Jellyfin website</a>
        {:else if serverError}
          <p class="lead" role="alert">Couldn't load the Jellyfin address. Try again later.</p>
        {/if}
      {:else}
        <p class="lead">On this device, install <strong>{app.name}</strong>. It's free.</p>
        <a class="btn primary big" href={app.href} target="_blank" rel="noopener noreferrer">Get {app.name} on {app.where}</a>
        {#if app.also}
          <p class="note">Already use <a href={app.also.href} target="_blank" rel="noopener noreferrer">{app.also.name}</a>? It works too, but Play only opens the app, not the title.</p>
        {/if}
      {/if}
      <p class="note">{TV_NOTE}</p>
    {:else}
      <h1 id="welcome-title" tabindex="-1" bind:this={heading}>Connect it</h1>
      {#if !serverError}<p class="lead">{connectLine(app)}</p>{/if}
      {#if server}
        <div class="server">
          <code>{server}</code>
          <button class="btn" class:copied onclick={copyServer}>{copied ? 'Copied' : 'Copy'}</button>
        </div>
        <p class="sr-only" role="status">{copied ? 'Address copied' : ''}</p>
        {#if copyFailed}
          <label class="fallback">
            Copying isn't allowed here. Select the address and copy it yourself:
            <input readonly value={server} onfocus={(e) => e.currentTarget.select()} />
          </label>
        {/if}
      {:else if serverError}
        <p class="lead" role="alert">Couldn't load the server address. Try again later.</p>
      {:else}
        <p class="lead" aria-busy="true">Loading…</p>
      {/if}
      <p class="lead">Sign in with the same username and password you used here.</p>
    {/if}

    <p class="count">Step {step + 1} of {TOTAL}<span class="guide-track" aria-hidden="true" style:--progress={(step + 1) / TOTAL}></span></p>
    <div class="nav">
      <button class="btn" onclick={() => go(step - 1)} disabled={step === 0}>Back</button>
      {#if step < TOTAL - 1}
        <button class="btn primary" onclick={() => go(step + 1)}>Next</button>
      {:else}
        <button class="btn primary" onclick={finish}>{tv ? 'Got it' : 'Done'}</button>
      {/if}
    </div>
  </div>
</div>

<style>
  .welcome {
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
    padding: 3.5rem max(1rem, (100% - 348px) / 2) max(9rem, 20svh);
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: stretch;
    text-align: center;
    gap: 0.9rem;
  }
  .icon { align-self: center; width: 72px; height: 72px; border-radius: 22%; box-shadow: 0 8px 30px #00a4dc33; }
  h1 { margin: 0.4rem 0 0; font-size: 1.4rem; overflow-wrap: anywhere; }
  h1:focus { outline: none; }
  .lead { margin: 0; color: var(--mist); overflow-wrap: anywhere; }
  .lead strong { color: var(--foam); }
  .space { margin: 0; font-weight: 700; color: var(--sea-glass); padding: 0.8rem; background: var(--panel); box-shadow: var(--panel-shadow); border-radius: 12px; }
  @media (prefers-reduced-motion: no-preference) {
    h1, .lead { animation: surface var(--panel-time) var(--ease); }
    .icon { animation: surface var(--scene-duration) var(--ease); }
  }
  .note { margin: 0.4rem 0 0; color: var(--mist); font-size: 0.85rem; }
  .big { display: block; padding: 0.9rem; font-size: 1.05rem; min-height: 48px; box-sizing: border-box; text-decoration: none; }
  .server {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    gap: 0.5rem;
    padding: 0.8rem;
    border: 1px solid var(--line);
    border-radius: var(--sheet-radius);
    background: var(--deep);
  }
  .server code { min-width: 0; overflow-wrap: anywhere; font-size: 1rem; color: var(--foam); }
  .server .btn { min-height: 44px; min-width: 5rem; }
  .fallback { display: grid; gap: 0.35rem; text-align: left; color: var(--mist); font-size: 0.9rem; }
  .fallback input { width: 100%; box-sizing: border-box; }
  .count { margin: 0; color: var(--mist); font-size: 0.85rem; }
  .nav { display: flex; justify-content: center; gap: 0.6rem; }
  .nav .btn { min-width: 6.5rem; min-height: 44px; }
  /* Skip: always visible at the top right, whatever card is showing. */
  .skip {
    position: fixed;
    top: calc(0.5rem + env(safe-area-inset-top));
    right: 0.5rem;
    z-index: 1;
    min-height: 44px;
    padding: 0.4rem 0.9rem;
    border: 0;
    background: none;
    color: var(--mist);
    font: inherit;
    font-size: 0.95rem;
    text-decoration: underline;
    cursor: pointer;
  }
  /* TV: big text and big buttons, no phone-sized column. */
  .welcome.tv .body { padding: 4rem 20%; gap: 1.6rem; }
  .welcome.tv h1 { font-size: 3rem; }
  .welcome.tv .lead, .welcome.tv .space { font-size: 1.75rem; }
  .welcome.tv .count { font-size: 1.5rem; }
  .welcome.tv .nav { gap: 1.5rem; }
  .welcome.tv .nav .btn { min-height: 64px; min-width: 11rem; font-size: 1.5rem; }
  .welcome.tv .skip { min-height: 56px; font-size: 1.5rem; padding: 0.4rem 1.5rem; }
  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    margin: -1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
    white-space: nowrap;
  }
</style>
