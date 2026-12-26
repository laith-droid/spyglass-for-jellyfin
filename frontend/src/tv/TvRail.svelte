<script lang="ts">
  // TV mode's menu: a slim rail of icons on the left that opens to show the labels while the remote is in
  // it (styles in tv.css). Search and Home are both the Spyglass page. No Bridge: admin work stays on the
  // phone. The profile picture at the bottom goes to "Who's watching?".
  import type { Me } from '../lib/api';
  import Icon, { type IconName } from '../lib/Icon.svelte';
  import { openFlares } from '../lib/flares';
  import { pickFromRail, returnFromRail } from './tvNav';
  import { tvSearching } from './tvState';
  import { unread } from '../lib/unread';

  interface Props { me: Me; route: string; onSwitch: () => void }
  let { me, route, onSwitch }: Props = $props();

  interface Item { path: string; label: string; icon: IconName; ask?: 'search' | 'home' }
  const items: Item[] = [
    { path: 'spyglass', label: 'Search', icon: 'spyglass', ask: 'search' },
    { path: 'spyglass', label: 'Home', icon: 'home', ask: 'home' },
    { path: 'deck', label: 'Deck', icon: 'deck' },
    { path: 'quarters', label: 'Quarters', icon: 'porthole' },
    { path: 'flare', label: 'Flare', icon: 'flare' },
    { path: 'log', label: 'Log', icon: 'log' },
  ];

  const isCurrent = (i: Item) => i.path === route && (!i.ask || (i.ask === 'search') === $tvSearching);

  let open = $state(false);
  let picture = $state(true);

  function pick(event: MouseEvent, item: Item) {
    event.preventDefault();
    const hash = `#/${item.path}`;
    // The open page's own item just closes the rail; a title page under it goes to the page itself.
    if (isCurrent(item) && location.hash === hash) returnFromRail();
    else pickFromRail(hash, item.ask ?? null);
  }
</script>

<nav
  class="rail"
  class:open
  aria-label="Main"
  data-tv-rail
  onfocusin={() => (open = true)}
  onfocusout={(e) => (open = e.currentTarget.contains(e.relatedTarget as Node | null))}
>
  {#each items as item (item.label)}
    <a
      href={`#/${item.path}`}
      class:current={isCurrent(item)}
      aria-current={isCurrent(item) ? 'page' : undefined}
      onclick={(e) => pick(e, item)}
    >
      <span class="icon">
        <Icon name={item.icon} />
        {#if item.path === 'log' && $unread > 0}
          <span class="badge" aria-label={`${$unread} unread`}>{$unread > 9 ? '9+' : $unread}</span>
        {/if}
        {#if item.path === 'flare' && $openFlares > 0}
          <span class="dot" aria-label={`${$openFlares} flare${$openFlares > 1 ? 's' : ''} burning`}></span>
        {/if}
      </span>
      <span class="label">{item.label}</span>
    </a>
  {/each}
  <button type="button" class="profile" onclick={onSwitch}>
    <span class="face" aria-hidden="true">
      {me.name.slice(0, 1).toUpperCase()}
      {#if picture}
        <!-- The id keeps one account's picture from being shown for the next on the same TV. -->
        <img src={`/api/img/me?u=${encodeURIComponent(me.jellyfin_id)}`} alt="" onerror={() => (picture = false)} />
      {/if}
    </span>
    <span class="label">Switch account</span>
  </button>
</nav>
