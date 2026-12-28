<script lang="ts">
  // First-time setup, shown instead of sign-in while the server has no settings (backend: app/api/setup.py).
  import {
    checkSetupCode, connectJellyfin, connectSeerr, finishSetup, type ArrChoice, type ArrFound, type JellyfinFound,
  } from './api';
  import Nightfall from './Nightfall.svelte';
  import { tidyCode, tidyUrl } from './setup.js';
  import SetupArr from './SetupArr.svelte';
  import Wordmark from './Wordmark.svelte';

  interface Props { ondone: () => void }
  let { ondone }: Props = $props();

  const TITLES = ['Set up Spyglass', 'Connect Jellyfin', 'Connect Radarr', 'Connect Sonarr', 'Last details', 'Ready to sail'];
  let step = $state(0);
  let busy = $state(false);
  let error = $state('');
  let heading = $state<HTMLHeadingElement | null>(null);

  let code = $state('');
  let jellyfin = $state({ url: '', username: '', password: '' });
  let found = $state<JellyfinFound | null>(null);
  const blank = (): { url: string; key: string; found: ArrFound | null; choice: ArrChoice } => ({
    url: '', key: '', found: null, choice: { guest_root: '', main_root: '', guest_profile: 0, main_profile: 0 },
  });
  let radarr = $state(blank());
  let sonarr = $state(blank());
  let publicUrl = $state('');
  let seerr = $state({ on: false, url: '', key: '' });
  let result = $state<{ guest_drive_online: boolean; notifications: boolean } | null>(null);

  const secure = location.protocol === 'https:';
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';

  // Each new step moves focus to its title, so a screen reader reads it out.
  $effect(() => {
    if (step > 0) heading?.focus();
  });

  function go(to: number) {
    error = '';
    step = to;
    window.scrollTo(0, 0);
  }

  async function attempt(work: () => Promise<void>) {
    if (busy) return;
    busy = true;
    error = '';
    try {
      await work();
    } catch (e) {
      error = e instanceof Error ? e.message : 'Something went wrong. Try again.';
    } finally {
      busy = false;
    }
  }

  function address(typed: string, example: string): string {
    const url = tidyUrl(typed);
    if (!url) throw new Error(`That address does not look right. Example: ${example}`);
    return url;
  }

  const submitCode = (e: SubmitEvent) => {
    e.preventDefault();
    attempt(async () => {
      await checkSetupCode(code);
      go(1);
    });
  };

  const submitJellyfin = (e: SubmitEvent) => {
    e.preventDefault();
    attempt(async () => {
      jellyfin.url = address(jellyfin.url, 'http://media-server:8096');
      found = await connectJellyfin(code, jellyfin.url, jellyfin.username.trim(), jellyfin.password);
      jellyfin.password = '';
      publicUrl ||= jellyfin.url;
      go(2);
    });
  };

  const submitLast = (e: SubmitEvent) => {
    e.preventDefault();
    attempt(async () => {
      publicUrl = address(publicUrl, 'https://jellyfin.example.com');
      if (seerr.on) {
        seerr.url = address(seerr.url, 'http://media-server:5055');
        await connectSeerr(code, seerr.url, seerr.key.trim());
      }
      result = await finishSetup(code, {
        jellyfin_public_url: publicUrl,
        spyglass_url: location.origin,
        timezone,
        radarr: radarr.choice,
        sonarr: sonarr.choice,
        use_seerr: seerr.on,
      });
      go(5);
    });
  };
</script>

<main class="setup">
  <Nightfall />
  <div class="panel">
    <Wordmark size={step === 0 ? 'large' : 'small'} />
    {#if step > 0 && step < 5}
      <p class="count">Step {step} of 4<span class="track" aria-hidden="true" style:--progress={step / 4}></span></p>
    {/if}
    <h1 tabindex="-1" bind:this={heading}>{TITLES[step]}</h1>

    {#if step === 0}
      <p class="lead">This takes about five minutes. First, prove this is your server: enter the setup code from Spyglass's log.</p>
      <pre><code>docker logs spyglass</code></pre>
      <p class="note">No command line? Your server's app page shows the same log.</p>
      <form onsubmit={submitCode}>
        <label>Setup code
          <input class="code" value={code} oninput={(e) => (code = e.currentTarget.value = tidyCode(e.currentTarget.value))}
            autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="XXXX-XXXX-XXXX-XXXX" required />
        </label>
        {#if error}<p class="error" role="alert">{error}</p>{/if}
        <button class="btn primary" type="submit" disabled={busy || code.length < 19}>{busy ? 'Checking…' : 'Start'}</button>
      </form>
    {:else if step === 1}
      <p class="lead">Sign in with a Jellyfin administrator account. You'll be the admin in Spyglass too.</p>
      <form onsubmit={submitJellyfin}>
        <label>Jellyfin address
          <input bind:value={jellyfin.url} inputmode="url" autocapitalize="none" spellcheck="false" placeholder="http://media-server:8096" required />
          <small>As this server reaches it. Inside Docker, "localhost" is Spyglass itself.</small>
        </label>
        <label>Username
          <input bind:value={jellyfin.username} autocomplete="username" autocapitalize="none" spellcheck="false" required />
        </label>
        <label>Password
          <input type="password" bind:value={jellyfin.password} autocomplete="current-password" />
          <small>Used once to make an API key. Spyglass never saves it.</small>
        </label>
        {#if error}<p class="error" role="alert">{error}</p>{/if}
        <div class="nav">
          <button class="btn" type="button" onclick={() => go(0)}>Back</button>
          <button class="btn primary" type="submit" disabled={busy || !jellyfin.url.trim() || !jellyfin.username.trim()}>{busy ? 'Connecting…' : 'Connect'}</button>
        </div>
      </form>
    {:else if step === 2}
      <p class="ok" role="status">Connected to {found?.server} as {found?.admin}</p>
      <p class="lead">Radarr downloads the movies guests request.</p>
      <SetupArr kind="radarr" {code} bind:form={radarr} onnext={() => go(3)} onback={() => go(1)} />
    {:else if step === 3}
      <p class="lead">Sonarr downloads the shows, one season at a time.</p>
      <SetupArr kind="sonarr" {code} bind:form={sonarr} onnext={() => go(4)} onback={() => go(2)} />
    {:else if step === 4}
      <form onsubmit={submitLast}>
        <label>Jellyfin address for your guests
          <input bind:value={publicUrl} inputmode="url" autocapitalize="none" spellcheck="false" required />
          <small>What a guest's phone uses to reach Jellyfin. Play buttons open it.</small>
        </label>
        <label class="check"><input type="checkbox" bind:checked={seerr.on} /> I use Seerr</label>
        {#if seerr.on}
          <p class="note">Optional. It adds trending titles, filters and actor pages to search.</p>
          <label>Seerr address
            <input bind:value={seerr.url} inputmode="url" autocapitalize="none" spellcheck="false" placeholder="http://media-server:5055" required />
          </label>
          <label>API key
            <input type="password" bind:value={seerr.key} autocomplete="off" required />
            <small>In Seerr: Settings, General.</small>
          </label>
        {/if}
        {#if !secure}
          <p class="note warn">You opened Spyglass without HTTPS, so phones can't install it or get notifications. If you plan to use HTTPS, open Spyglass at that address and finish setup there.</p>
        {/if}
        {#if error}<p class="error" role="alert">{error}</p>{/if}
        <div class="nav">
          <button class="btn" type="button" onclick={() => go(3)}>Back</button>
          <button class="btn primary" type="submit" disabled={busy}>{busy ? 'Saving…' : 'Finish'}</button>
        </div>
      </form>
    {:else}
      <p class="lead">Spyglass is set up. Sign in with your Jellyfin account, then open the Bridge to add guests. Everyone starts with no space, you too, so set each person's there.</p>
      {#if result && !result.guest_drive_online}
        <p class="note warn">Radarr or Sonarr can't open its guest folder, so requests are paused. Check that folder there; Spyglass notices by itself when it is back.</p>
      {/if}
      <button class="btn primary wide" onclick={ondone}>Go to sign-in</button>
    {/if}
  </div>
</main>

<style>
  .setup { position: relative; isolation: isolate; min-height: 100dvh; box-sizing: border-box; display: grid; place-items: center;
    padding: max(2rem, env(safe-area-inset-top)) 1.25rem max(11rem, 22svh); }
  .panel { width: min(100%, 27rem); }
  .panel > :global(.wordmark) { display: flex; justify-content: center; }
  h1 { margin: 1.1rem 0 0.5rem; font-size: 1.5rem; text-align: center; outline: none; }
  .lead { margin: 0 0 1.2rem; color: #acc5d9; text-align: center; text-wrap: balance; line-height: 1.45; }
  pre { margin: 0 0 1.2rem; padding: 0.7rem; border-radius: 12px; background: var(--abyss); border: 1px solid var(--line); text-align: center; overflow-x: auto; color: var(--sea-glass); }
  .panel :global(form) { display: flex; flex-direction: column; gap: 1rem; }
  .panel :global(form + form), .panel :global(.ok + form) { margin-top: 1rem; }
  .panel :global(label) { display: flex; flex-direction: column; gap: 0.4rem; font-size: 0.9rem; font-weight: 700; color: #cedfed; min-width: 0; }
  .panel :global(select), .panel :global(label input:not([type='checkbox'])) { width: 100%; min-width: 0; }
  .panel :global(small) { font-weight: 500; font-size: 0.82rem; color: var(--mist); line-height: 1.4; }
  .check { flex-direction: row !important; align-items: center; min-height: 44px; }
  .check input { width: 1.25rem; height: 1.25rem; accent-color: var(--jelly-blue); }
  .code { text-align: center; letter-spacing: 0.08em; font-variant-numeric: tabular-nums; }
  .panel :global(.pair) { display: grid; grid-template-columns: 1fr 1fr; gap: 0.8rem; }
  .panel :global(.full-name) { display: none; overflow-wrap: anywhere; }
  /* Phones: one quality select per row, with long names written out in full. */
  @media (max-width: 759px) {
    .panel :global(.pair) { grid-template-columns: minmax(0, 1fr); }
    .panel :global(.full-name) { display: block; }
  }
  .panel :global(.nav) { display: flex; justify-content: space-between; gap: 0.8rem; margin-top: 0.3rem; }
  .panel :global(.nav .btn:not(.primary)) { background-color: var(--deep); }
  .panel :global(.nav .primary) { flex: 1; max-width: 15rem; }
  .panel :global(.error) { margin: 0; padding: 0.6rem 0.8rem; border-radius: 10px; background: var(--coral-deep); color: #ffd9d4; }
  .panel :global(.ok) { margin: 0.8rem 0; text-align: center; font-weight: 700; color: var(--kelp); }
  .panel :global(.note) { margin: 0; color: var(--mist); font-size: 0.88rem; line-height: 1.45; }
  .warn { padding: 0.7rem 0.85rem; border-radius: 10px; background: #2a2413; color: #f8e6b8 !important; }
  .count { margin: 1rem auto 0; width: 9rem; text-align: center; color: var(--mist); font-size: 0.85rem; }
  .track { display: block; height: 3px; margin-top: 0.45rem; border-radius: 3px; background: linear-gradient(90deg, var(--sea-glass) calc(var(--progress) * 100%), var(--shallow) 0); }
  .wide { width: 100%; margin-top: 1rem; }
  @media (min-width: 760px) {
    .setup { padding-bottom: max(4rem, 9svh); }
    .panel { background: linear-gradient(163deg, #18334cdb, #091929f7 65%); border: 1px solid #34516c; border-radius: 28px; padding: 2rem 2.5rem 2.3rem; box-shadow: 0 20px 60px #0004, inset 0 1px #ffffff0c; }
  }
</style>
