<script lang="ts">
  // Quarters: the porthole (storage use, water level), the user's requests with their state
  // (tagline + plain caption), and the titles aboard (each removable).
  import {
    askForSpace,
    getDeckSetting,
    getLocker,
    getRequests,
    getSpaceRequest,
    getUsage,
    setDeckSetting,
    type LockerItem,
    type RequestStatus,
    type SpaceRequest,
    type Usage,
  } from '../lib/api';
  import { pollWhileVisible } from '../lib/poller.js';
  import RemoveSheet from '../lib/RemoveSheet.svelte';
  import Skeleton from '../lib/Skeleton.svelte';
  import Thumb from '../lib/Thumb.svelte';
  import AnchorButton from '../lib/AnchorButton.svelte';
  import { anchorTarget } from '../lib/deck.js';
  import type { IconName } from '../lib/Icon.svelte';
  import Porthole from '../lib/Porthole.svelte';
  import { requestWords } from '../lib/states';
  import { formatGB } from '../lib/storageBar.js';
  import { getPlayTarget, isAppleTouch, playLink, setPlayTarget, type PlayTarget } from '../lib/playTarget.js';
  import PlaySheet from '../lib/PlaySheet.svelte';
  import WatchLink from '../lib/WatchLink.svelte';
  import { installMethod, isStandalone } from '../lib/installGuide.js';
  import InstallScreen from '../lib/InstallScreen.svelte';
  import WelcomeGuide from '../lib/WelcomeGuide.svelte';
  import { setContext } from 'svelte';
  import { titlePath } from '../lib/titlePage.js';
  import { heroData, STILL_ANCHOR } from '../tv/tvHero.js';
  import { tvMode, tvParts } from '../lib/tvSeam';

  // TV mode: the hero shows the title the remote is on, and anchors are only marks (they are given on the
  // title page).
  const tv = tvMode();
  const TvHero = tv ? tvParts().TvHero : null;
  if (tv) setContext(STILL_ANCHOR, true);

  /** `data-hero` for a row, on TV only. */
  function heroOf(movie: boolean, tmdbId: number | null, tvdbId: number | null, title: string) {
    const id = movie ? tmdbId : tvdbId;
    if (!tv || !id) return undefined;
    return heroData(titlePath(movie ? 'movie' : 'series', id) ?? '', title);
  }

  // The account line at the bottom: who is signed in, and Sign out (moved here from the header).
  interface Props { name?: string; onSignOut?: () => void }
  let { name = '', onSignOut }: Props = $props();

  // "Show my name on the Deck": off hides everything this person added from the Deck, not just their name.
  let showName = $state<boolean | null>(null);
  let showNameError = $state('');
  let showNameSaved = $state(false);
  getDeckSetting()
    .then((s) => (showName = s.show_name))
    .catch((e: Error) => (showNameError = e.message));

  async function pickShowName(on: boolean) {
    const before = showName;
    showName = on;
    showNameError = '';
    showNameSaved = false;
    try {
      showName = (await setDeckSetting(on)).show_name;
      showNameSaved = true;
      setTimeout(() => (showNameSaved = false), 1600);
    } catch (e) {
      showName = before;
      showNameError = (e as Error).message;
    }
  }

  // The welcome guide again, on request. Finishing it on iPhone/iPad picks Swiftfin, so re-read the choice.
  let showWelcome = $state(false);
  function welcomeClosed() {
    showWelcome = false;
    if (appleTouch) playTarget = getPlayTarget();
  }

  // Phones and tablets in a browser (not the installed app, not a computer or TV): a link to the install screen.
  const canInstall =
    installMethod({
      ua: navigator.userAgent,
      touchPoints: navigator.maxTouchPoints ?? 0,
      standalone: isStandalone(),
      prompt: 'waiting',
    }) !== 'none';
  let showInstall = $state(false);

  // iPhone/iPad only: where "Play in Jellyfin" opens titles (also asked on the first Play).
  const appleTouch = isAppleTouch();
  let playTarget = $state<PlayTarget | null>(appleTouch ? getPlayTarget() : null);

  function pickTarget(target: PlayTarget) {
    playTarget = target;
    setPlayTarget(target);
  }

  // Tapping a title opens it in Jellyfin like "Play in Jellyfin": everyone but iPhone/iPad gets the website.
  let openTarget = $derived<PlayTarget | null>(appleTouch ? playTarget : 'web');
  // The title waiting on "Where do you watch?".
  type Watchable = { play_url: string | null; app_url: string | null };
  let choosingFor = $state<Watchable | null>(null);

  function chosen(target: PlayTarget | null) {
    const hit = choosingFor;
    choosingFor = null;
    if (!target || !hit) return;
    pickTarget(target);
    const link = playLink(hit, target);
    if (!link) return;
    // The app link in the same window: a new tab from the home-screen app can leave a blank page.
    if (link.app) window.location.href = link.href;
    else window.open(link.href, '_blank', 'noopener');
  }

  let usage = $state<Usage | null>(null);
  let items = $state<LockerItem[] | null>(null);
  let error = $state('');
  let itemsError = $state('');
  let removing = $state<LockerItem | null>(null);
  let requests = $state<RequestStatus[] | null>(null);
  let requestsError = $state('');

  // Requests in the order people care about: moving, waiting, in trouble, done.
  const ORDER: Record<RequestStatus['state'], number> = {
    downloading: 0,
    waiting: 1,
    queued: 2,
    failed: 3,
    ready: 4,
  };
  const STATUS_ICON: Record<RequestStatus['state'], IconName> = {
    queued: 'clock',
    downloading: 'sail',
    waiting: 'anchor',
    ready: 'check',
    failed: 'flare',
  };
  let sorted = $derived(requests ? [...requests].sort((a, b) => ORDER[a.state] - ORDER[b.state]) : null);
  // The hero before any row has had focus.
  let firstHero = $derived.by(() => {
    const r = sorted?.[0];
    if (r) return heroOf(r.media_type === 'movie', r.tmdb_id, r.tvdb_id, r.title);
    const item = items?.[0];
    return item ? heroOf(item.kind === 'movie', item.tmdb_id, item.tvdb_id, item.title) : undefined;
  });
  // Goes up each time something new is Boarded: the porthole sends up bubbles.
  let bubbles = $state(0);

  // Asking for more space: one waiting request at a time; an admin answers in the Log.
  const NOTE_MAX = 500;
  // undefined = not loaded yet; null = nothing waiting.
  let spaceAsk = $state<SpaceRequest | null | undefined>(undefined);
  let asking = $state(false);
  let askGB = $state<number | null>(null);
  let askNote = $state('');
  let askError = $state('');
  let askSending = $state(false);

  getSpaceRequest()
    .then((r) => (spaceAsk = r))
    .catch(() => (spaceAsk = null));

  async function sendAsk() {
    if (askGB != null && (!Number.isFinite(askGB) || askGB <= 0)) {
      askError = 'Enter how many GB, or leave it empty.';
      return;
    }
    askSending = true;
    askError = '';
    try {
      spaceAsk = await askForSpace(askGB ?? null, askNote.trim());
      asking = false;
      askGB = null;
      askNote = '';
    } catch (e) {
      askError = (e as Error).message;
    } finally {
      askSending = false;
    }
  }

  async function loadUsage() {
    try {
      usage = await getUsage();
      error = '';
    } catch (e) {
      error = (e as Error).message;
    }
  }

  function loadItems() {
    getLocker()
      .then((list) => {
        items = list;
        itemsError = '';
      })
      .catch((e: Error) => (itemsError = e.message));
  }

  async function loadRequests() {
    const count = (list: RequestStatus[], ...states: RequestStatus['state'][]) =>
      list.filter((r) => states.includes(r.state)).length;
    const previous = requests;
    try {
      requests = await getRequests();
      requestsError = '';
    } catch (e) {
      // Keep the last list on screen; just say it is out of date.
      requestsError = (e as Error).message;
      return;
    }
    if (!previous) return;
    // Files landed since the last poll (the request is waiting for Jellyfin or ready): they now
    // count on disk instead of as reserved, so the bar moves.
    const landed = count(requests, 'waiting', 'ready') > count(previous, 'waiting', 'ready');
    // A title Jellyfin now lists for the guest: the bubbles celebrate it.
    if (count(requests, 'ready') > count(previous, 'ready')) bubbles += 1;
    if (landed) await loadUsage();
  }

  $effect(() => {
    // Usage and owned titles load once per visit and again after a removal.
    loadUsage();
    loadItems();
    // Requests: at most every 30 seconds, and only while this page is open and visible.
    return pollWhileVisible(loadRequests);
  });

  function closed(removed: boolean) {
    removing = null;
    if (removed) {
      loadUsage();
      loadItems();
      loadRequests();
    }
  }

  function label(r: RequestStatus): string {
    return r.media_type === 'season' ? `${r.title} · Season ${r.season_number}` : r.title;
  }
</script>

<!-- The gold anchor on a small poster's corner. A season's anchor is its show's. -->
{#snippet anchor(onServer: boolean, movie: boolean, tmdbId: number | null, tvdbId: number | null)}
  {@const target = anchorTarget(onServer, movie, tmdbId, tvdbId)}
  {#if target}
    <span class="corner"><AnchorButton overlay kind={target.kind} id={target.id} /></span>
  {/if}
{/snippet}

{#if TvHero && (sorted === null || items === null || sorted.length > 0 || items.length > 0)}
  <TvHero fallback={firstHero} />
{/if}

<!-- data-tv-top: in TV mode, focus in here shows the page from the top, porthole included. -->
<section data-tv-top>
  <h2>Quarters</h2>
  {#if error}
    <p class="empty" role="alert">{error}</p>
  {:else if usage}
    <Porthole movies={usage.movies} tv={usage.tv} reserved={usage.reserved} budget={usage.budget} {bubbles} />
  {:else}
    <div class="porthole-skeleton" aria-busy="true" aria-label="Loading storage use">
      <Skeleton width="160px" height="160px" />
      <Skeleton width="50%" height="0.85rem" />
    </div>
  {/if}
  {#if tv && spaceAsk === undefined}
    <!-- The remote's first focus waits for this answer, so it does not land further down. -->
    <span aria-busy="true" hidden></span>
  {:else if spaceAsk}
    <!-- In TV mode this is where the remote starts, rather than on the first Remove. -->
    <p class="asked" role="status" tabindex={tv ? 0 : undefined} data-tv-first={tv ? '' : undefined}>
      Asked for more space{spaceAsk.bytes ? ` · ${formatGB(spaceAsk.bytes)}` : ''}. An admin will answer in your Log.
    </p>
  {:else if spaceAsk === null}
    {#if asking}
      <form class="ask card-panel" onsubmit={(e) => { e.preventDefault(); sendAsk(); }}>
        <label class="gb">
          How many more GB? (optional)
          <input type="number" min="0" step="any" inputmode="decimal" bind:value={askGB} oninput={() => (askError = '')} />
        </label>
        <label>
          Note (optional)
          <textarea bind:value={askNote} maxlength={NOTE_MAX} rows="2" placeholder="e.g. what you'd like to fit"></textarea>
        </label>
        <span class="count">{askNote.length}/{NOTE_MAX}</span>
        {#if askError}<p class="error" role="alert">{askError}</p>{/if}
        <div class="actions">
          <button type="submit" class="btn primary" disabled={askSending}>{askSending ? 'Sending…' : 'Ask'}</button>
          <button type="button" class="btn" data-tv-back onclick={() => { asking = false; askError = ''; }}>Cancel</button>
        </div>
        <p class="hint">An admin decides. Your space stays the same until they do.</p>
      </form>
    {:else}
      <div class="askrow"><button class="btn" onclick={() => (asking = true)}>Ask for more space</button></div>
    {/if}
  {/if}
</section>

<section>
  <h3>Requests</h3>
  {#if requestsError}
    <p class="empty" role="status">{requestsError}</p>
  {/if}
  {#if sorted === null}
    {#if !requestsError}
      <div class="stack" aria-busy="true" aria-label="Loading requests">
        <Skeleton height="3.2rem" />
        <Skeleton height="3.2rem" />
      </div>
    {/if}
  {:else if sorted.length === 0}
    <p class="empty">Nothing requested yet. Use the Spyglass to find something.</p>
  {:else}
    <ul class="requests">
      {#each sorted as r, index (r.id)}
        {@const w = requestWords(r)}
        <li
          class="card-panel fade-in"
          style:--step={Math.min(index, 5)}
          data-hero={heroOf(r.media_type === 'movie', r.tmdb_id, r.tvdb_id, r.title)}
        >
          <span class="art">
            <Thumb src={r.poster_url} icon={STATUS_ICON[r.state]} tone={w.tone} />
            <!-- Only what is on the server: still on its way gets none. -->
            {@render anchor(r.state === 'ready', r.media_type === 'movie', r.tmdb_id, r.tvdb_id)}
          </span>
          <div class="body">
            <!-- Only the show title shrinks to an ellipsis; "· Season N" always stays visible.
                 Ready and listed in Jellyfin: the title opens it there. -->
            <WatchLink hit={r} target={openTarget} onchoose={() => (choosingFor = r)} label={label(r)}>
              <span class="title">
                <span class="name">{r.title}</span>{#if r.media_type === 'season'}<span class="season"
                    >{` · Season ${r.season_number}`}</span
                  >{/if}
              </span>
            </WatchLink>
            <!-- A new state surfaces once. Progress updates move just the wake. -->
            {#key r.state}
              <div class="status">
                <span class="tagline {w.tone}">{w.tagline}</span>
                <span class="caption">{w.caption}</span>
                {#if r.state === 'downloading'}
                  <span class="voyage" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={r.progress ?? 0}
                    aria-label="Download progress of {label(r)}">
                    <span class="wake" style:--progress={(r.progress ?? 0) / 100}></span>
                  </span>
                {/if}
              </div>
            {/key}
          </div>
        </li>
      {/each}
    </ul>
  {/if}
</section>

<section>
  <h3>Aboard</h3>
  {#if itemsError}
    <p class="empty" role="alert">{itemsError}</p>
  {:else if items && items.length === 0}
    <p class="empty">Your quarters are empty. Use the Spyglass to find something.</p>
  {:else if items}
    <ul class="items fade-in">
      {#each items as item (item.id)}
        <li data-hero={heroOf(item.kind === 'movie', item.tmdb_id, item.tvdb_id, item.title)}>
          <span class="art">
            <Thumb src={item.poster_url} />
            {@render anchor(!!item.play_url, item.kind === 'movie', item.tmdb_id, item.tvdb_id)}
          </span>
          <!-- The title opens it in Jellyfin; Remove stays its own button beside it. -->
          <WatchLink
            hit={item}
            target={openTarget}
            onchoose={() => (choosingFor = item)}
            label={item.kind === 'season' ? `${item.title} · Season ${item.season_number}` : item.title}
          >
            <span class="title">
              <span class="label">{item.title}</span>{#if item.kind === 'season'}<span class="muted">{` · Season ${item.season_number}`}</span>{/if}
            </span>
          </WatchLink>
          <span class="muted">{formatGB(item.size)}</span>
          <button class="btn remove" onclick={() => (removing = item)} aria-label={`Remove ${item.title}${item.kind === 'season' ? `, season ${item.season_number}` : ''}`}>Remove</button>
        </li>
      {/each}
    </ul>
  {:else}
    <div class="stack" aria-busy="true" aria-label="Loading titles"><Skeleton height="2.5rem" /></div>
  {/if}
</section>

<section>
  <label class="deck-name" class:saved={showNameSaved}>
    <input
      type="checkbox"
      checked={showName ?? true}
      disabled={showName === null}
      onchange={(e) => pickShowName(e.currentTarget.checked)}
    />
    Show my name on the Deck
  </label>
  {#if showName === false}
    <p class="hint">Off: the titles you add stay off the Deck and its leaderboard. Anchors you give still count.</p>
  {/if}
  {#if showNameError}<p class="hint err" role="alert">{showNameError}</p>{/if}
</section>

{#if appleTouch}
  <section>
    <fieldset class="play-target">
      <legend>Open titles in</legend>
      <label><input type="radio" name="play-target" checked={playTarget === 'app'} onchange={() => pickTarget('app')} /> Swiftfin app</label>
      <label><input type="radio" name="play-target" checked={playTarget === 'jellyfin'} onchange={() => pickTarget('jellyfin')} /> Jellyfin app</label>
      <label><input type="radio" name="play-target" checked={playTarget === 'web'} onchange={() => pickTarget('web')} /> Jellyfin website</label>
    </fieldset>
    {#if playTarget === 'app'}
      <p class="hint">Swiftfin must be installed and signed in to your account.</p>
    {:else if playTarget === 'jellyfin'}
      <p class="hint">Opens the app; find the title there.</p>
    {/if}
  </section>
{/if}

<!-- Focus the link first (Safari doesn't on a click), so closing the guide brings focus back to it. -->
<p class="install-link"><button class="linkish" onclick={(e) => { e.currentTarget.focus(); showWelcome = true; }}>Show the welcome guide</button></p>
{#if canInstall}
  <p class="install-link next"><button class="linkish" onclick={(e) => { e.currentTarget.focus(); showInstall = true; }}>Add Spyglass to your home screen</button></p>
{/if}

{#if onSignOut}
  <section class="account" aria-label="Account">
    <p>Signed in as <strong>{name}</strong></p>
    <button class="btn" onclick={onSignOut}>Sign out</button>
  </section>
{/if}

{#if removing}
  <RemoveSheet item={removing} onclose={closed} />
{/if}

{#if choosingFor}
  <PlaySheet onclose={chosen} />
{/if}

{#if showInstall}
  <InstallScreen oncontinue={() => (showInstall = false)} />
{/if}

{#if showWelcome}
  <WelcomeGuide onclose={welcomeClosed} />
{/if}

<style>
  .porthole-skeleton { display: grid; justify-items: center; gap: 0.6rem; }
  .porthole-skeleton :global(.skeleton:first-child) { border-radius: 50%; }
  .stack { display: grid; gap: 0.5rem; }
  /* The anchor hangs off the small poster's corner, so most of the picture stays visible. */
  .art { position: relative; flex: none; display: flex; }
  .corner { position: absolute; top: -12px; right: -14px; z-index: 1; }
  /* TV's mark is wider: it grows leftwards from the poster's edge, so it never covers the title beside it. */
  :global(html.tv) .corner { right: 0; }
  /* Ask for more space: a quiet button under the porthole, a small form when open. */
  .askrow { display: flex; justify-content: center; margin-top: 0.75rem; }
  .asked { text-align: center; color: var(--mist); font-size: 0.85rem; margin: 0.75rem 0 0; }
  /* TV mode's focus ring hugs the words. */
  :global(html.tv) .asked { width: fit-content; margin-inline: auto; border-radius: 8px; }
  .ask { display: grid; gap: 0.5rem; margin-top: 0.75rem; }
  .ask label { display: grid; gap: 0.3rem; font-weight: 600; color: var(--mist); font-size: 0.85rem; }
  .ask .gb input { width: 8rem; }
  .ask textarea { resize: vertical; width: 100%; box-sizing: border-box; }
  .ask .count { justify-self: end; color: var(--mist); font-size: 0.75rem; }
  .ask .error { margin: 0; }
  .ask .actions { display: flex; flex-wrap: wrap; gap: 0.5rem; }
  .ask .hint { margin: 0; color: var(--mist); font-size: 0.8rem; }
  .requests { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.6rem; }
  .requests li { display: flex; align-items: center; gap: 0.75rem; min-width: 0; }
  .requests .body, .status { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.15rem; }
  .requests .body { flex: 1; min-width: 0; }
  .requests li:has(.sailing) { background: linear-gradient(110deg, #0e354d, var(--deep)); border-color: #225675; }
  .requests li:has(.capsized) { background: linear-gradient(110deg, #2c202c, var(--deep)); border-color: #563343; }
  .requests li:has(.boarded) { background: linear-gradient(110deg, #102e34, var(--deep)); border-color: #21484f; }
  .sailing { color: #51cefa; }
  .status .caption { font-variant-numeric: tabular-nums; }
  .requests .title { display: flex; min-width: 0; font-weight: 700; margin-bottom: 0.2rem; }
  .requests .name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .requests .season { flex-shrink: 0; white-space: pre; color: var(--mist); font-weight: 600; }
  /* Download progress as a boat's wake across the water. */
  .voyage { display: block; height: 6px; margin-top: 0.45rem; border-radius: 3px; background: #0a1826; overflow: hidden; }
  .wake {
    display: block;
    height: 100%;
    border-radius: 3px;
    background: linear-gradient(90deg, #067cb6, var(--jelly-blue) 75%, #8bf8ff);
    box-shadow: 2px 0 9px #45caff66;
    transform-origin: left;
    transform: scaleX(clamp(0, var(--progress), 1));
  }
  @media (prefers-reduced-motion: no-preference) {
    .status { animation: status-rise var(--state-time) var(--ease); }
    .wake { transition: transform var(--scene-duration) var(--ease-gauge); }
    @starting-style { .wake { transform: scaleX(0); } }
  }
  .items { list-style: none; margin: 0; padding: 0; }
  .items li {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 0.65rem 0;
    border-bottom: 1px solid var(--line);
  }
  .items .title { flex: 1; min-width: 0; overflow-wrap: anywhere; font-weight: 600; }
  .muted { color: var(--mist); font-size: 0.85rem; font-weight: 500; }
  .items .muted { white-space: nowrap; }
  .remove { font-size: 0.8rem; padding: 0.3rem 0.8rem; }
  /* Open titles in: a small three-choice setting, iPhone and iPad only. */
  .play-target { display: flex; flex-wrap: wrap; gap: 0.4rem 1.2rem; border: 0; margin: 0; padding: 0; }
  .play-target legend { padding: 0; margin-bottom: 0.4rem; font-weight: 600; color: var(--mist); font-size: 0.85rem; }
  .play-target label { display: flex; align-items: center; gap: 0.4rem; min-height: 44px; }
  .deck-name { display: flex; align-items: center; gap: 0.6rem; min-height: 44px; border-radius: 8px; }
  .deck-name input { width: 1.2rem; height: 1.2rem; accent-color: var(--brass); }
  .hint.err { color: var(--coral); }
  @media (prefers-reduced-motion: no-preference) {
    .deck-name.saved { animation: deck-saved 700ms var(--ease); }
  }
  @keyframes deck-saved { 0% { opacity: 0.4; transform: scale(0.98); } }
  .hint { margin: 0.25rem 0 0; color: var(--mist); font-size: 0.8rem; }
  /* Add to home screen: a quiet link at the end, only in a phone or tablet browser. */
  .account {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    margin-top: 1.75rem;
    padding-top: 1rem;
    border-top: 1px solid var(--line);
    color: var(--mist);
  }
  .account p { margin: 0; min-width: 0; overflow-wrap: anywhere; }
  .account strong { color: var(--foam); }
  .account .btn { white-space: nowrap; }
  .install-link { margin: 1.75rem 0 0; text-align: center; }
  .install-link.next { margin-top: 0.25rem; }
  .linkish {
    min-height: 44px;
    border: 0;
    background: none;
    color: var(--sea-glass);
    font: inherit;
    font-size: 0.9rem;
    text-decoration: underline;
    cursor: pointer;
  }
  .remove { color: #ff9f95; }
  .askrow .btn { color: #8ae0ff; border-color: #2b6b8b; background-color: #12344d99; }
</style>
