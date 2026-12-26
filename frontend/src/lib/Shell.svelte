<script lang="ts">
  // Signed-in layout: header with the wordmark only (name and Sign out live in Quarters), the current page, bottom navigation.
  // Routing is the URL hash (#/spyglass, #/deck, #/quarters, #/flare, #/log; #/bridge for admins), so the
  // server only serves one page. Older links (#/search, #/locker, #/help, #/news, #/admin) still work.
  // Only the first path segment picks the tab; pages may use the rest (#/bridge/12).
  import type { Component } from 'svelte';
  import type { Me } from './api';
  import Spyglass from '../pages/Spyglass.svelte';
  import Deck from '../pages/Deck.svelte';
  import Quarters from '../pages/Quarters.svelte';
  import Flare from '../pages/Flare.svelte';
  import Log from '../pages/Log.svelte';
  import Bridge from '../pages/Bridge.svelte';
  import Icon, { type IconName } from './Icon.svelte';
  import Wordmark from './Wordmark.svelte';
  import { unread, watchUnread } from './unread';
  import { openFlares, watchFlares } from './flares';
  import { tvMode, tvParts } from './tvSeam';
  import { parseTitlePath } from './titlePage.js';

  interface Props { me: Me; onSignOut: () => void; onSwitch: () => void }
  let { me, onSignOut, onSwitch }: Props = $props();

  interface Tab { path: string; label: string; icon: IconName; page: Component }
  const guestTabs: Tab[] = [
    { path: 'spyglass', label: 'Spyglass', icon: 'spyglass', page: Spyglass },
    { path: 'deck', label: 'Deck', icon: 'deck', page: Deck },
    { path: 'quarters', label: 'Quarters', icon: 'porthole', page: Quarters },
    { path: 'flare', label: 'Flare', icon: 'flare', page: Flare },
    { path: 'log', label: 'Log', icon: 'log', page: Log },
  ];
  // Admins also get the Bridge; the server answers 403 to guests whatever the UI shows.
  const bridgeTab: Tab = { path: 'bridge', label: 'Bridge', icon: 'wheel', page: Bridge };
  // TV mode has no Bridge: admin work stays on the phone.
  const tv = tvMode();
  const TV = tv ? tvParts() : null;
  let tabs = $derived(me.role === 'admin' && !tv ? [...guestTabs, bridgeTab] : guestTabs);

  const OLD: Record<string, string> = { search: 'spyglass', locker: 'quarters', help: 'flare', news: 'log', admin: 'bridge' };
  const current = () => {
    const first = location.hash.replace(/^#\/?/, '').split('/')[0] ?? '';
    return OLD[first] ?? first;
  };
  let route = $state(current());
  let tab = $derived(tabs.find((t) => t.path === route) ?? tabs[0]!);
  let Page = $derived(tab.page);

  let navigated = $state(false);
  // TV's title page covers the screen, so the page it arrives in must not slide: a transform there would
  // size the title page to that box instead of the screen.
  const coversScreen = () => tv && parseTitlePath(location.hash) !== null;
  let covered = $state(coversScreen());
  $effect(() => {
    const onHash = () => {
      const next = current();
      if (next !== route) navigated = true;
      route = next;
      covered = coversScreen();
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  });

  // Unread Log entries and burning flares for the tab badges, while the page is visible.
  $effect(() => watchUnread());
  $effect(() => watchFlares());
</script>

<div class="shell">
  <!-- TV mode's menu comes before the page, so the page can dim while it is open (tv.css). -->
  {#if TV}<TV.TvRail {me} route={tab.path} {onSwitch} />{/if}

  <header>
    <a class="home" href="#/spyglass" aria-label="Spyglass, search"><Wordmark /></a>
  </header>

  <!-- On TV a page with nothing to select still holds the remote's focus. -->
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <main tabindex={tv ? -1 : undefined}>
    <!-- Key by tab, not hash: opening a title must keep the search state and scroll position. -->
    {#key tab.path}
      <div class:navigated={navigated && !covered}>
        {#if Page === Spyglass}
          <!-- Admins add a missing main-library season; guests ask for it (the server checks the role too). -->
          <Spyglass admin={me.role === 'admin'} />
        {:else if Page === Quarters}
          <Quarters name={me.name} {onSignOut} />
        {:else}
          <Page />
        {/if}
      </div>
    {/key}
  </main>

  {#if !tv}
    <nav aria-label="Main" style:--count={tabs.length} style:--index={tabs.indexOf(tab)}>
      <span class="indicator" aria-hidden="true"></span>
      {#each tabs as t (t.path)}
        <a href={`#/${t.path}`} class:active={t === tab} aria-current={t === tab ? 'page' : undefined}>
          <span class="icon">
            <Icon name={t.icon} size={26} />
            {#if t.path === 'log' && $unread > 0}
              <span class="badge" aria-label={`${$unread} unread`}>{$unread > 9 ? '9+' : $unread}</span>
            {/if}
            {#if t.path === 'flare' && $openFlares > 0}
              <span class="dot" aria-label={`${$openFlares} flare${$openFlares > 1 ? 's' : ''} burning`}></span>
            {/if}
          </span>
          <span>{t.label}</span>
        </a>
      {/each}
    </nav>
  {/if}

  {#if TV}<TV.TvNote />{/if}
</div>

<style>
  .shell { min-height: 100dvh; display: flex; flex-direction: column; }
  header {
    position: sticky;
    top: 0;
    z-index: 2;
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: calc(env(safe-area-inset-top) + 0.25rem) max(1rem, (100% - 928px) / 2) 0.25rem;
    background: linear-gradient(105deg, #10273cdb, #0a192be6 65%);
    backdrop-filter: blur(16px);
    border-bottom: 1px solid #87d9ff26;
    box-shadow: 0 5px 22px #030f1a30;
  }
  .home { display: inline-flex; align-items: center; min-height: 44px; text-decoration: none; }
  main {
    flex: 1;
    width: 100%;
    max-width: 960px;
    box-sizing: border-box;
    margin: 0 auto;
    padding: 1rem 1rem calc(6rem + env(safe-area-inset-bottom));
  }
  nav {
    position: fixed;
    bottom: 0;
    left: 0;
    right: 0;
    z-index: 2;
    display: grid;
    grid-template-columns: repeat(var(--count), 1fr);
    --icon-inset: 0.5rem;
    padding-bottom: env(safe-area-inset-bottom);
    background: linear-gradient(180deg, #142c42f2, #0b1d2ff5);
    backdrop-filter: blur(16px);
    border-top: 1px solid #35536c;
    box-shadow: 0 -8px 32px #01091566;
  }
  @media (min-width: 680px) {
    main { padding-top: 1.4rem; }
    nav {
      --gutter: max(0px, (100% - 46rem) / 2);
      padding-inline: var(--gutter);
    }
  }
  nav a {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.1rem;
    min-height: 44px;
    padding: var(--icon-inset) 0 0.35rem;
    color: var(--mist);
    text-decoration: none;
    font-size: 0.74rem;
    font-weight: 700;
  }
  /* One track cell travels with selection. The icon, label and badges stay put. */
  .indicator {
    position: absolute;
    pointer-events: none;
    top: var(--icon-inset);
    left: var(--gutter, 0px);
    width: calc((100% - 2 * var(--gutter, 0px)) / var(--count));
    transform: translateX(calc(100% * var(--index)));
  }
  .indicator::before, .icon { width: 3.4rem; height: 2rem; }
  .indicator::before {
    content: '';
    display: block;
    margin: auto;
    border-radius: 999px;
    background: linear-gradient(125deg, #00c8ff55, #347ff044);
    box-shadow: inset 0 1px 1px #6ae3ff63, inset 0 0 0 1px #37c1ff33, 0 1px 18px #00a4dc26;
  }
  nav a.active, nav a:hover { color: var(--foam); }
  .active .icon { filter: drop-shadow(0 0 4px #48c9ff55); }
  .icon {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }
  @media (prefers-reduced-motion: no-preference) {
    .indicator { transition: transform var(--entry-time) var(--ease-gauge); }
    .navigated { animation: arrive var(--entry-time) var(--ease); }
  }
  @keyframes arrive { from { opacity: 0.6; transform: translateY(6px); } }
  .badge {
    position: absolute;
    top: -0.1rem;
    right: 0.2rem;
    min-width: 1.1rem;
    padding: 0 0.25rem;
    box-sizing: border-box;
    border-radius: 999px;
    background: var(--glow);
    color: #12041a;
    font-size: 0.65rem;
    font-weight: 800;
    line-height: 1.1rem;
    text-align: center;
  }
  .dot {
    position: absolute;
    top: 0.2rem;
    right: 0.75rem;
    width: 0.55rem;
    height: 0.55rem;
    border-radius: 50%;
    background: var(--coral);
    box-shadow: 0 0 6px var(--coral);
  }
</style>
