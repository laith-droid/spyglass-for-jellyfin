<script lang="ts">
  import { ApiError, getMe, getSetup, logout, type Me } from './lib/api';
  import { driveOnline, OFFLINE_REASON, watchDrive } from './lib/driveHealth.js';
  import { track } from './lib/events';
  import { installMethod, installSkipped, isStandalone, skipInstall } from './lib/installGuide.js';
  import InstallScreen from './lib/InstallScreen.svelte';
  import Guide from './lib/Guide.svelte';
  import Login from './lib/Login.svelte';
  import { disablePush } from './lib/push';
  import Setup from './lib/Setup.svelte';
  import Shell from './lib/Shell.svelte';
  import Skeleton from './lib/Skeleton.svelte';
  import WelcomeGuide from './lib/WelcomeGuide.svelte';
  import { welcomeSeen } from './lib/welcomeGuide.js';
  import { tvMode, tvParts } from './lib/tvSeam';
  import WhoIsWatching from './lib/WhoIsWatching.svelte';

  // TV mode always starts at "Who's watching?", even with a session open.
  const tv = tvMode();
  const TV = tv ? tvParts() : null;
  const home = () => history.replaceState(null, '', location.pathname + location.search);

  // 'loading' until /api/me answers; then either the signed-in user or null (show sign-in).
  let me = $state<Me | null | 'loading'>(tv ? null : 'loading');
  let loadError = $state('');
  // A server nobody has configured yet shows the setup wizard instead of sign-in.
  let setupNeeded = $state(false);

  async function load() {
    me = 'loading';
    loadError = '';
    try {
      const signedIn = await getMe();
      if (!signedIn) setupNeeded = (await getSetup()).needed;
      me = signedIn;
    } catch (e) {
      loadError = e instanceof Error ? e.message : 'Could not load Spyglass.';
      me = null;
    }
  }
  if (tv) home();
  else load();

  // Before sign-in, phones and tablets in a browser first see how to install Spyglass (an installed iPhone
  // app may not share Safari's sign-in). Never when installed, on a computer or TV, or after "Continue in browser".
  let offerInstall = $state(
    installMethod({
      ua: navigator.userAgent,
      touchPoints: navigator.maxTouchPoints ?? 0,
      standalone: isStandalone(),
      prompt: 'waiting',
    }) !== 'none' && !installSkipped(),
  );

  function continueInBrowser() {
    skipInstall();
    offerInstall = false;
  }

  // The welcome guide follows a sign-in on a device that has not finished or skipped it yet
  // (not a page load with a session already open). Quarters can show it again.
  let showWelcome = $state(false);
  function signedIn(m: Me) {
    me = m;
    showWelcome = !welcomeSeen();
    if (tv) location.hash = '#/spyglass';
  }

  function picked(m: Me) {
    me = m;
    location.hash = '#/spyglass';
  }

  // Back to "Who's watching?". A reload, so nothing of the last person's is left in memory.
  function switchAccounts() {
    home();
    location.reload();
  }

  // Guest drive state, re-checked every minute while the page is visible.
  $effect(() => watchDrive());

  // One visit per signed-in page load (the server keeps it to one per half hour).
  let visited = false;
  $effect(() => {
    if (me && me !== 'loading' && !visited) {
      visited = true;
      track('visit', location.pathname + (isStandalone() ? ' app' : ''));
    }
  });

  // The guest guide takes the whole page, so it prints as the guide alone.
  const atGuide = () => location.hash === '#/guide';
  let guideOpen = $state(atGuide());
  // Banners and the welcome cards stay off it, or they would print into a guest's PDF.
  let guide = $derived(guideOpen && !tv && me !== null && me !== 'loading' && me.role === 'admin');

  let signOutError = $state('');

  // Only drop to the sign-in screen once the server has ended the session (or it had already
  // expired: 401). Otherwise the cookie is still valid, so stay signed in and say what went wrong.
  async function signOut() {
    signOutError = '';
    // This device stops getting the signed-out user's notifications (best effort).
    await disablePush().catch(() => {});
    try {
      await logout();
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) {
        signOutError = `Could not sign out. ${e instanceof Error ? e.message : ''}`.trim();
        return;
      }
    }
    if (tv) return switchAccounts();
    me = null;
    location.hash = '';
  }
</script>

<svelte:window onhashchange={() => (guideOpen = atGuide())} />

{#if TV}<TV.TvClose />{/if}

{#if $driveOnline === false && !guide}
  <p class="banner fog" role="status">{OFFLINE_REASON}</p>
{/if}

{#if me === 'loading'}
  <div class="loading" aria-busy="true" aria-label="Loading">
    <Skeleton height="2.6rem" />
    <div class="poster-grid">
      {#each [1, 2, 3, 4, 5, 6] as n (n)}
        <Skeleton poster />
      {/each}
    </div>
  </div>
{:else if me}
  {#if signOutError && !guide}
    <p class="banner" role="alert">{signOutError}</p>
  {/if}
  {#if guide}
    <Guide />
  {:else}
    <Shell {me} onSignOut={signOut} onSwitch={switchAccounts} />
  {/if}
  {#if showWelcome && !guide}
    <WelcomeGuide onclose={() => (showWelcome = false)} />
  {/if}
{:else if tv}
  <WhoIsWatching onPicked={picked} onSignedIn={signedIn} />
{:else if setupNeeded && !loadError}
  <Setup ondone={load} />
{:else if offerInstall && !loadError}
  <InstallScreen oncontinue={continueInBrowser} />
{:else}
  {#if loadError}
    <p class="banner" role="alert">{loadError} <button class="btn" onclick={load}>Retry</button></p>
  {/if}
  <Login onSignedIn={signedIn} />
{/if}

<style>
  .banner { margin: 0; background: var(--coral-deep); color: #ffe3df; padding: 0.6rem 1rem; text-align: center; font-size: 0.9rem; }
  .banner.fog { background: linear-gradient(90deg, #3a3018, #2a2a24, #3a3018); color: #f8e6b8; border-bottom: 1px solid #6b5a2a; }
  .banner .btn { margin-left: 0.5rem; padding: 0.2rem 0.7rem; font-size: 0.8rem; }
  .loading { padding: 1rem; display: flex; flex-direction: column; gap: 1rem; max-width: 960px; margin: 0 auto; }
</style>
