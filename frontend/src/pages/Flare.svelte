<script lang="ts">
  // Flare (the help desk): pick a movie or a show (all of it, one season or one episode) from the
  // library, one or more problems and an optional short note, then send up a flare. Open flares burn in the sky above the dinghy
  // until they are answered; the answer goes to the user's Log. Notes are plain text.
  import {
    getEpisodes,
    dismissTicket,
    getTickets,
    openTicket,
    searchLibrary,
    type LibraryEpisode,
    type LibraryTitle,
    type Ticket,
    type TicketIssue,
  } from '../lib/api';
  import Skeleton from '../lib/Skeleton.svelte';
  import FlareScene from '../lib/FlareScene.svelte';
  import { openFlares } from '../lib/flares';
  import { motionTime } from '../lib/motion';
  import { isBurning, ISSUES, issueWords, ticketWords } from '../lib/states';
  import { tvMode } from '../lib/tvSeam';

  // On TV the search box and the note open the keyboard on Select only (tv/tvType.js).
  const tv = tvMode();

  const NOTE_MAX = 500;
  type Scope = 'series' | 'season' | 'episode';
  const scopes: { value: Scope; label: string }[] = [
    { value: 'series', label: 'Whole show' },
    { value: 'season', label: 'One season' },
    { value: 'episode', label: 'One episode' },
  ];

  let query = $state('');
  let titles = $state<LibraryTitle[] | null>(null);
  let searching = $state(false);
  let searchError = $state('');

  let picked = $state<LibraryTitle | null>(null);
  let episodes = $state<LibraryEpisode[] | null>(null);
  let episodesError = $state('');
  let scope = $state<Scope>('series');
  let seasonId = $state('');
  let episodeId = $state('');
  let chosen = $state<TicketIssue[]>([]);
  let note = $state('');
  let sending = $state(false);
  let formError = $state('');
  let sent = $state('');

  let tickets = $state<Ticket[] | null>(null);
  let listError = $state('');

  // The flare just sent (its trail is shooting up) and whether to show "Flare sent".
  let launching = $state<number | null>(null);
  let sentShown = $state(false);
  let burning = $derived((tickets ?? []).filter(isBurning));
  let answered = $derived((tickets ?? []).filter((t) => !isBurning(t)));
  let sky = $derived(burning.map((t) => ({ id: t.id, title: t.title, caption: ticketWords(t.status).caption })));
  $effect(() => {
    if (tickets) openFlares.set(burning.length);
  });

  // Search the library after a short pause in typing; a newer query cancels the one in flight.
  $effect(() => {
    const term = query.trim();
    if (picked || term.length < 2) {
      titles = null;
      searching = false;
      searchError = '';
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      searching = true;
      searchError = '';
      searchLibrary(term, controller.signal)
        .then((r) => (titles = r))
        .catch((e: Error) => {
          if (!controller.signal.aborted) searchError = e.message;
        })
        .finally(() => {
          if (!controller.signal.aborted) searching = false;
        });
    }, 400);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  });

  async function pick(t: LibraryTitle) {
    unpick();
    picked = t;
    sent = '';
    formError = '';
    if (t.kind === 'series') {
      try {
        const list = await getEpisodes(t.id);
        if (picked?.id !== t.id) return; // another title was picked meanwhile
        episodes = list;
        episodeId = list[0]?.id ?? '';
        seasonId = list.find((e) => e.season_id)?.season_id ?? '';
      } catch (e) {
        if (picked?.id === t.id) episodesError = (e as Error).message;
      }
    }
  }

  function unpick() {
    picked = null;
    episodes = null;
    episodesError = '';
    scope = 'series';
    seasonId = '';
    episodeId = '';
  }

  // The seasons that have episodes in the library (the list is already in season order).
  const seasonName = (n: number | null) => (n === null ? 'Unknown season' : n === 0 ? 'Specials' : `Season ${n}`);
  let seasons = $derived([
    ...new Map((episodes ?? []).flatMap((e) => (e.season_id ? [[e.season_id, seasonName(e.season)] as const] : []))),
  ]);

  const episodeLabel = (e: LibraryEpisode) => {
    const code =
      e.season !== null && e.episode !== null
        ? `S${String(e.season).padStart(2, '0')}E${String(e.episode).padStart(2, '0')}`
        : '';
    return [code, e.title].filter(Boolean).join(' · ');
  };

  // What the flare is about. A whole show needs no episode list, but a show known to be empty has nothing.
  let itemId = $derived.by(() => {
    if (!picked) return '';
    if (picked.kind === 'movie') return picked.id;
    if (episodes?.length === 0) return '';
    return scope === 'series' ? picked.id : scope === 'season' ? seasonId : episodeId;
  });

  // What is still needed before it can be sent.
  let missing = $derived(
    !itemId && !chosen.length
      ? 'Pick a title and tick at least one problem to send.'
      : !itemId
        ? 'Pick a title to send.'
        : !chosen.length
          ? 'Tick at least one problem to send.'
          : '',
  );
  // The line above the button. Only TV names everything: phones and computers only mention the problem.
  let hint = $derived(tv ? missing : chosen.length ? '' : 'Tick at least one problem to send.');

  async function submit(ev: SubmitEvent) {
    ev.preventDefault();
    if (sending) return;
    if (missing) {
      // Only on TV, where the button can be pressed too early: go to what is missing.
      const first = itemId ? 'input[type="checkbox"]' : 'input[type="search"], [data-tv-back]';
      (ev.currentTarget as HTMLFormElement).querySelector<HTMLElement>(first)?.focus({ preventScroll: true });
      return;
    }
    sending = true;
    formError = '';
    try {
      // Sent in the form's order, whatever order they were ticked in.
      const issues = ISSUES.map((i) => i.value).filter((v) => chosen.includes(v));
      const t = await openTicket(itemId, issues, note);
      tickets = [t, ...(tickets ?? [])];
      sent = `Flare sent for ${t.title}.`;
      launching = t.id;
      sentShown = true;
      setTimeout(() => (launching = null), motionTime('--launch-time') + motionTime('--pulse-time'));
      setTimeout(() => (sentShown = false), 4500);
      unpick();
      query = '';
      chosen = [];
      note = '';
    } catch (e) {
      formError = (e as Error).message;
    } finally {
      sending = false;
    }
  }

  async function loadTickets() {
    listError = '';
    try {
      tickets = await getTickets();
    } catch (e) {
      listError = (e as Error).message;
    }
  }
  loadTickets();

  async function dismiss(t: Ticket) {
    listError = '';
    try {
      await dismissTicket(t.id);
      tickets = (tickets ?? []).filter((x) => x.id !== t.id);
    } catch (e) {
      listError = (e as Error).message;
    }
  }

  const when = (iso: string) => new Date(iso).toLocaleDateString(undefined, { dateStyle: 'medium' });
</script>

<section class={tv ? 'flare-page' : undefined}>
  <h2>Flare</h2>
  <div class="scene">
    <FlareScene flares={sky} {launching} />
    {#if sentShown}
      <p class="sent" role="status">
        <span class="headline">Flare sent</span>
        <span>We'll look at it. You'll see the answer in your Log.</span>
      </p>
    {/if}
  </div>

  <form class="card-panel" class:sinking={launching !== null} onsubmit={submit}>
    <p class="intro">Something wrong with a title? Pick it from the library and tell us what's missing.</p>
    {#if picked}
      <div class="picked">
        <strong>{picked.title}{picked.year ? ` (${picked.year})` : ''}</strong>
        <button type="button" class="link" data-tv-back onclick={unpick}>Change</button>
      </div>
      {#if picked.kind === 'series'}
        {#if episodes?.length === 0}
          <p class="empty">No episodes of this show are in the library.</p>
        {:else}
          <fieldset>
            <legend>Which part?</legend>
            {#each scopes as s (s.value)}
              <label class="choice"><input type="radio" name="scope" bind:group={scope} value={s.value} /> {s.label}</label>
            {/each}
          </fieldset>
          {#if scope !== 'series'}
            {#if episodesError}
              <p class="error" role="alert">{episodesError}</p>
            {:else if episodes === null}
              <Skeleton height="2.6rem" />
            {:else if scope === 'season' && seasons.length === 0}
              <p class="empty" role="status">We can't list this show's seasons. Pick Whole show or One episode.</p>
            {:else if scope === 'season'}
              <label>
                Season
                <select bind:value={seasonId}>
                  {#each seasons as [id, name] (id)}
                    <option value={id}>{name}</option>
                  {/each}
                </select>
              </label>
            {:else}
              <label>
                Episode
                <select bind:value={episodeId}>
                  {#each episodes as e (e.id)}
                    <option value={e.id}>{episodeLabel(e)}</option>
                  {/each}
                </select>
              </label>
            {/if}
          {/if}
        {/if}
      {/if}
    {:else}
      <label>
        Title
        <input type="search" bind:value={query} placeholder="Search the library" autocomplete="off"
          inputmode={tv ? 'none' : undefined} data-tv-type={tv ? '' : undefined} enterkeyhint={tv ? 'done' : undefined} />
      </label>
      {#if searchError}<p class="error" role="alert">{searchError}</p>{/if}
      {#if searching && titles === null}
        <Skeleton height="2.6rem" />
      {:else if titles && titles.length === 0}
        <p class="empty">Nothing in the library matches.</p>
      {:else if titles}
        <ul class="titles">
          {#each titles as t (t.id)}
            <li>
              <button type="button" onclick={() => pick(t)}>
                {t.title}{t.year ? ` (${t.year})` : ''}
                <span class="kind">{t.kind === 'movie' ? 'Movie' : 'Show'}</span>
              </button>
            </li>
          {/each}
        </ul>
      {/if}
    {/if}

    <fieldset>
      <legend>What's wrong?</legend>
      {#each ISSUES as i (i.value)}
        <label class="choice"><input type="checkbox" bind:group={chosen} value={i.value} /> {i.label}</label>
      {/each}
    </fieldset>

    <label>
      Note (optional)
      <textarea bind:value={note} maxlength={NOTE_MAX} rows="3" placeholder="e.g. which language"
        inputmode={tv ? 'none' : undefined} data-tv-type={tv ? '' : undefined} enterkeyhint={tv ? 'done' : undefined}></textarea>
    </label>
    <span class="count">{note.length}/{NOTE_MAX}</span>

    {#if formError}<p class="error" role="alert">{formError}</p>{/if}
    {#if sent && !sentShown}<p class="ok" role="status">{sent}</p>{/if}
    {#if hint}<p class="hint" id="flare-hint">{hint}</p>{/if}
    <!-- A remote can't land on a disabled button, so on TV it only says it is not ready. -->
    <button type="submit" class="btn primary send" disabled={!tv && (!!missing || sending)}
      aria-disabled={tv && (!!missing || sending) ? 'true' : undefined} aria-describedby={hint ? 'flare-hint' : undefined}>
      {sending ? 'Sending…' : 'Send up a flare'}
    </button>
  </form>

  <h3>Your flares</h3>
  {#if listError}
    <p class="error" role="alert">{listError} <button class="btn" onclick={loadTickets}>Retry</button></p>
  {/if}
  {#if tickets === null && !listError}
    <Skeleton height="3.5rem" />
  {:else if tickets && tickets.length === 0}
    <p class="empty">No flares yet. The sea is calm.</p>
  {:else if tickets}
    <ul class="tickets">
      {#each [...burning, ...answered] as t (t.id)}
        {@const w = ticketWords(t.status)}
        <li class="card-panel" class:burning={isBurning(t)}>
          <strong class="ttitle">{t.title}</strong>
          <span class="tagline {w.tone}">{w.tagline}</span>
          <span class="caption">{w.caption} · {issueWords(t)}</span>
          <span class="meta"><time datetime={t.created_at}>{when(t.created_at)}</time></span>
          {#if t.note}<p class="note">{t.note}</p>{/if}
          {#if !isBurning(t)}
            <button type="button" class="btn dismiss" onclick={() => dismiss(t)}>Dismiss</button>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  section { max-width: 44rem; margin: auto; }
  .scene { position: relative; }
  .sent {
    position: absolute;
    left: 0;
    right: 0;
    top: 23%;
    margin: 0;
    padding: 0.5rem;
    background: radial-gradient(ellipse closest-side, #051323d9 50%, transparent 140%);
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.15rem;
    text-align: center;
    font-size: 0.85rem;
    color: var(--foam);
    text-shadow: 0 2px 8px #000;
  }
  .headline { font-size: 1.3rem; font-weight: 800; color: #ffe2a8; }
  form {
    position: relative;
    z-index: 1;
    margin: -1.1rem 0.4rem 0;
    display: flex;
    flex-direction: column;
    gap: 0.7rem;
    background: rgba(15, 31, 46, 0.92);
    backdrop-filter: blur(6px);
  }
  @media (prefers-reduced-motion: no-preference) {
    .sent { animation: surface var(--scene-duration) var(--ease) var(--launch-time) backwards; }
    form { transition: transform var(--scene-duration) var(--ease), opacity var(--scene-duration) var(--ease); }
    form.sinking { transform: translateY(18px); opacity: 0.6; }
  }
  .intro { color: #b6cbdb; margin: 0; font-size: 0.9rem; }
  label { display: flex; flex-direction: column; gap: 0.3rem; font-size: 0.9rem; font-weight: 600; color: var(--mist); }
  textarea { resize: vertical; }
  fieldset { min-width: 0; border: 0; padding: 0; margin: 0; }
  legend { font-weight: 700; font-size: 0.9rem; padding: 0; margin-bottom: 0.3rem; }
  .choice { flex-direction: row; min-height: 44px; align-items: center; cursor: pointer; gap: 0.45rem; padding: 0 0.6rem; color: var(--foam); border-radius: 10px; font-weight: 500; }
  .choice:has(:checked) { color: #98e6ff; background: #12334b; box-shadow: inset 0 0 0 1px #235c7a; }
  .choice input { margin: 0; accent-color: var(--jelly-blue); width: 16px; height: 16px; }
  @media (min-width: 640px) {
    fieldset { display: flex; justify-content: space-between; flex-wrap: wrap; }
  }
  @media (max-width: 639px) {
    form { gap: .55rem; margin-inline: 0; }
    textarea { height: 4rem; }
  }
  .hint { margin: 0; font-size: 0.85rem; color: var(--mist); }
  .count { font-size: 0.75rem; color: var(--mist); align-self: flex-end; margin-top: -0.5rem; }
  .picked { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; }
  .link { font: inherit; font-weight: 700; color: var(--sea-glass); background: none; border: none; cursor: pointer; }
  ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 0.45rem; }
  .titles button {
    width: 100%;
    text-align: left;
    font: inherit;
    color: var(--foam);
    background: var(--abyss);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 0.55rem 0.7rem;
    cursor: pointer;
    display: flex;
    justify-content: space-between;
    gap: 0.5rem;
  }
  .kind { color: var(--mist); font-size: 0.8rem; }
  .send { padding: 0.7rem; }
  .tickets li { display: grid; gap: 0.15rem; }
  .tickets li.burning { border-color: #6b5a2a; box-shadow: inset 3px 0 0 var(--brass); }
  .dismiss { justify-self: end; min-height: 44px; min-width: 44px; padding: 0.4rem 1rem; font-size: 0.85rem; }
  .ttitle { margin-bottom: 0.2rem; }
  .meta { font-size: 0.78rem; color: var(--mist); }
  .note { margin: 0.35rem 0 0; white-space: pre-line; overflow-wrap: anywhere; color: var(--mist); }
  .ok { margin: 0; }
</style>
