<script lang="ts">
  import Horizon from '../lib/Horizon.svelte';
  // Log: server-wide notices (All hands), the user's own messages (For you) and the answers to
  // their flares (Rescued / Lost at sea), newest first. Opening the page marks them read.
  import { dismissAnnouncement, getAnnouncements, markAnnouncementsRead, type Announcement } from '../lib/api';
  import { track } from '../lib/events';
  import Skeleton from '../lib/Skeleton.svelte';
  import { logWords } from '../lib/states';
  import { entryLink } from '../lib/titlePage.js';
  import { unread } from '../lib/unread';
  import { entryTabindex, tvOnly } from '../lib/tv.js';
  import { tvMode } from '../lib/tvSeam';
  import { disablePush, enablePush, needsInstall, pushState, type PushState } from '../lib/push';

  // On TV every entry takes focus, so the remote reads the Log entry by entry; Dismiss is one press further.
  const tv = tvMode();

  let items = $state<Announcement[] | null>(null);
  let error = $state('');

  async function load() {
    error = '';
    try {
      items = await getAnnouncements();
      const newest = items[0];
      if (newest && items.some((a) => !a.read)) {
        unread.set((await markAnnouncementsRead(newest.id)).unread);
      }
    } catch (e) {
      error = (e as Error).message;
    }
  }
  load();
  track('log_view');

  let dismissError = $state('');
  async function dismiss(a: Announcement) {
    dismissError = '';
    try {
      await dismissAnnouncement(a.id);
      items = (items ?? []).filter((x) => x.id !== a.id);
    } catch (e) {
      dismissError = (e as Error).message;
    }
  }

  // Notifications on this device (see lib/push.ts). 'loading' until the state is known.
  let push = $state<PushState | 'loading'>('loading');
  let pushBusy = $state(false);
  let pushError = $state('');
  const iosNeedsInstall = needsInstall();

  pushState()
    .then((s) => (push = s))
    .catch(() => (push = 'unsupported'));

  async function togglePush() {
    pushBusy = true;
    pushError = '';
    try {
      push = push === 'on' ? await disablePush() : await enablePush();
    } catch (e) {
      pushError = (e as Error).message || 'Could not change notifications.';
    } finally {
      pushBusy = false;
    }
  }

  // Entries (newest first) grouped by local day, headed "Today", "Yesterday" or e.g. "Dec 9".
  function dayLabel(d: Date, now: Date): string {
    const start = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const diff = Math.round((start(now) - start(d)) / 86_400_000);
    if (diff === 0) return 'Today';
    if (diff === 1) return 'Yesterday';
    const opts: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric' };
    if (d.getFullYear() !== now.getFullYear()) opts.year = 'numeric';
    return d.toLocaleDateString(undefined, opts);
  }
  let days = $derived.by(() => {
    const now = new Date();
    const groups: { key: string; label: string; items: Announcement[] }[] = [];
    for (const a of items ?? []) {
      const d = new Date(a.created_at);
      const key = `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
      const last = groups[groups.length - 1];
      if (last && last.key === key) last.items.push(a);
      else groups.push({ key, label: dayLabel(d, now), items: [a] });
    }
    return groups;
  });

  const when = (iso: string) =>
    new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
</script>

<section>
  <h2>Log</h2>
  {#if push === 'on' || push === 'off'}
    <div class="push card-panel">
      <span>Notifications on this device are <strong>{push}</strong>.</span>
      <button class="btn" onclick={togglePush} disabled={pushBusy}>{push === 'on' ? 'Turn off' : 'Turn on'}</button>
    </div>
  {:else if push === 'blocked'}
    <p class="push card-panel">Notifications are blocked for this app in your device settings.</p>
  {:else if push === 'unsupported' && iosNeedsInstall}
    <p class="push card-panel">To get notifications on iPhone, add Spyglass to your Home Screen (iOS 16.4 or later) and open it from there.</p>
  {/if}
  {#if pushError}
    <p class="error" role="alert">{pushError}</p>
  {/if}
  {#if error}
    <p class="error" role="alert">{error} <button class="btn" onclick={load}>Retry</button></p>
  {/if}
  {#if items === null && !error}
    <div class="stack" aria-busy={tv ? 'true' : undefined}><Skeleton height="4rem" /><Skeleton height="4rem" /></div>
  {:else if items && items.length === 0}
    <Horizon book />
    <p class="empty"><span>The log is empty.</span> Notices and answers to your flares will show here.</p>
  {:else if items}
    <div class="days fade-in" data-tv-first={tvOnly(tv)}>
      {#each days as day (day.key)}
        <h3 class="day">{day.label}</h3>
        <ol>
          {#each day.items as a (a.id)}
            {@const w = logWords(a)}
            {@const link = entryLink(a)}
            <li class="card-panel" class:unread={!a.read} class:read={a.read} class:linked={link} tabindex={entryTabindex(tv, link)}>
              <span class="tagline {w.tone}">
                {#if !a.read}<span class="dot" role="img" aria-label="Unread"></span>{/if}{w.tagline}
              </span>
              <!-- The link's ::after covers the card; Dismiss sits above it. -->
              <strong class="caption">
                {#if link}<a class="open" href={link}>{a.title}</a>{:else}{a.title}{/if}
              </strong>
              {#if a.body}<p>{a.body}</p>{/if}
              <time datetime={a.created_at}>{when(a.created_at)}</time>
              {#if link}<span class="go" aria-hidden="true">Open show ›</span>{/if}
              {#if a.read}
                <button type="button" class="btn dismiss" onclick={() => dismiss(a)}>Dismiss</button>
              {/if}
            </li>
          {/each}
        </ol>
      {/each}
    </div>
    {#if dismissError}<p class="error" role="alert">{dismissError}</p>{/if}
  {/if}
</section>

<style>
  .stack { display: grid; gap: 0.6rem; }
  ol { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 0.6rem; }
  li { display: grid; gap: 0.2rem; }
  /* Unread: the glow and a dot. Read: quiet, no glow, muted text. */
  li.unread {
    border-color: #b36fd066;
    background: linear-gradient(110deg, #241e3e, var(--deep) 64%);
    box-shadow: inset 3px 0 0 var(--glow), 0 0 18px #b36fd01f;
  }
  li.read { background: transparent; box-shadow: none; }
  /* A linked entry: the whole card opens the title, so the ring and the press show on the card. */
  li.linked { position: relative; isolation: isolate; }
  .open { color: inherit; text-decoration: none; }
  /* Above the body text, whose opacity would otherwise paint it over the link. */
  .open::after { content: ''; position: absolute; inset: 0; z-index: 1; border-radius: 14px; }
  li.linked:has(.open:active) { border-color: var(--sea-glass); }
  .open:focus-visible { outline: none; }
  .open:focus-visible::after { outline: 2px solid var(--sea-glass); outline-offset: 2px; }
  .go { font-size: 0.8rem; font-weight: 800; color: var(--sea-glass); }
  li.linked .dismiss { position: relative; z-index: 2; }
  .dot { box-shadow: 0 0 9px #c284fa99; }
  p.empty { color: var(--mist); text-align: center; margin: 0.75rem auto; max-width: 21rem; text-wrap: balance; opacity: 1; line-height: 1.5; }
  .empty span { display: block; font-size: clamp(1.15rem, 3vw, 1.38rem); color: var(--foam); font-weight: 800; margin-bottom: 0.4rem; }
  li.read .caption, li.read p { color: var(--mist); font-weight: 600; opacity: 1; }
  .dot { display: inline-block; width: 7px; height: 7px; margin-right: 0.4rem; border-radius: 50%; background: var(--glow); vertical-align: 0.1em; }
  .days { display: flex; flex-direction: column; }
  .day { margin: 1.1rem 0 0.5rem; font-size: 0.78rem; font-weight: 800; letter-spacing: 0.06em; text-transform: uppercase; color: var(--mist); }
  .day:first-child { margin-top: 0.25rem; }
  .caption { font-size: 0.98rem; }
  p { margin: 0.2rem 0; white-space: pre-line; overflow-wrap: anywhere; color: var(--foam); opacity: 0.9; }
  time { font-size: 0.75rem; color: var(--mist); }
  .dismiss { justify-self: end; min-height: 44px; min-width: 44px; padding: 0.4rem 1rem; font-size: 0.85rem; }
  .push { display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; margin: 0 0 1rem; font-size: 0.85rem; color: var(--mist); }
  .push .btn { font-size: 0.8rem; padding: 0.3rem 0.8rem; }
</style>
