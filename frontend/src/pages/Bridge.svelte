<script lang="ts">
  // Bridge (admins only): efficient and analytical, built to scale to many accounts
  // (docs/design.md section 6). The fleet list has one row per account with a slim depth gauge;
  // opening a row (#/bridge/<id>) shows the options that apply to that user only: budget, their
  // flares (resolve → verdict in their Log), their titles (promote) and a notice just for them.
  // Below the fleet: recommendations, asks for main-library seasons, server-wide notices and every
  // guest title.
  import {
    addFleetUser,
    declineSpace,
    decideRecommendation,
    decideSeasonAsk,
    getSeasonAsks,
    type AdminSeasonAsk,
    getAdminUsers,
    getJellyfinUsers,
    getEstimateAccuracy,
    getGuestTitles,
    getPendingRecommendations,
    getUserTickets,
    postAnnouncement,
    promoteTitle,
    resolveTicket,
    setBudget,
    type AdminRecommendation,
    type AdminUser,
    type EstimateAccuracy,
    type GuestTitle,
    type JellyfinUser,
    type Ticket,
  } from '../lib/api';
  import Icon from '../lib/Icon.svelte';
  import Skeleton from '../lib/Skeleton.svelte';
  import StorageBar from '../lib/StorageBar.svelte';
  import { formatGB } from '../lib/storageBar.js';
  import { isBurning, issueWords, ticketWords } from '../lib/states';
  import { keyChange } from '../lib/keyChange.js';
  import { untrack } from 'svelte';

  // Decimal GB, the same unit formatGB shows, so the field and the usage line agree.
  const GB = 1e9;

  let users = $state<AdminUser[] | null>(null);
  let usersError = $state('');
  let recs = $state<AdminRecommendation[] | null>(null);
  let recsError = $state('');
  let deciding = $state<number | null>(null);
  let titles = $state<GuestTitle[] | null>(null);
  let titlesError = $state('');
  let titlesNote = $state('');
  let promoting = $state<string | null>(null);
  let asks = $state<AdminSeasonAsk[] | null>(null);
  let asksError = $state('');
  let askBusy = $state<number | null>(null);
  let declineDrafts = $state<Record<number, string>>({});
  const titleKey = (t: GuestTitle) => `${t.media_type}-${t.tmdb_id ?? t.tvdb_id}`;

  async function loadUsers() {
    try {
      users = await getAdminUsers();
      usersError = '';
    } catch (e) {
      usersError = (e as Error).message;
    }
  }
  async function loadRecs() {
    try {
      recs = await getPendingRecommendations();
      recsError = '';
    } catch (e) {
      recsError = (e as Error).message;
    }
  }
  async function loadTitles() {
    try {
      titles = await getGuestTitles();
      titlesError = '';
    } catch (e) {
      titlesError = (e as Error).message;
    }
  }
  // Read-only line about how good the size estimates are; hidden until it loads.
  let accuracy = $state<EstimateAccuracy | null>(null);
  getEstimateAccuracy()
    .then((a) => (accuracy = a))
    .catch(() => {});

  function accuracyText(a: EstimateAccuracy): string {
    if (!a.tuned_at) return 'Estimates: not tuned yet.';
    const date = new Date(a.tuned_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
    const downloads = `${a.n} download${a.n === 1 ? '' : 's'}`;
    if (a.error === null) return `Estimates: no finished downloads to measure yet, last tuned ${date}.`;
    return `Estimates: typical error ${Math.round(a.error * 100)}% over ${downloads}, last tuned ${date}.`;
  }

  loadUsers();
  loadRecs();
  loadAsks();
  loadTitles();

  // #/bridge → fleet; #/bridge/<id> → that account.
  const selectedFromHash = () => {
    const id = Number(location.hash.replace(/^#\/?/, '').split('/')[1]);
    return Number.isInteger(id) && id > 0 ? id : null;
  };
  let selectedId = $state(selectedFromHash());
  $effect(() => {
    const onHash = () => (selectedId = selectedFromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  });
  let selected = $derived(users?.find((u) => u.id === selectedId) ?? null);

  // Fleet list ------------------------------------------------------------------------------
  const used = (u: AdminUser) => (u.movies ?? 0) + (u.tv ?? 0) + u.reserved;
  const ratio = (u: AdminUser) => (u.budget > 0 ? used(u) / u.budget : -1);
  let filter = $state('');
  let fleet = $derived(
    (users ?? [])
      .filter((u) => u.name.toLowerCase().includes(filter.trim().toLowerCase()))
      .sort((a, b) => ratio(b) - ratio(a) || a.name.localeCompare(b.name)),
  );
  let totals = $derived.by(() => {
    const list = users ?? [];
    return {
      accounts: list.length,
      used: list.reduce((n, u) => n + used(u), 0),
      budget: list.reduce((n, u) => n + u.budget, 0),
      flares: list.reduce((n, u) => n + u.open_flares, 0),
      unlisted: list.reduce((n, u) => n + u.not_in_jellyfin, 0),
      over: list.filter((u) => u.budget > 0 && used(u) > u.budget).length,
    };
  });

  // Add account: a Jellyfin user who is not in the fleet yet, with a budget, before they sign in.
  let adding = $state(false);
  let jfUsers = $state<JellyfinUser[] | null>(null);
  let jfError = $state('');
  let jfFilter = $state('');
  let pick = $state('');
  let addGB = $state<number | null>(null);
  let addNote = $state('');
  let addBusy = $state(false);
  let addOk = $state(false);
  let jfShown = $derived(
    (jfUsers ?? []).filter((j) => j.name.toLowerCase().includes(jfFilter.trim().toLowerCase())),
  );

  async function openAdd() {
    adding = !adding;
    if (!adding) return;
    jfUsers = null;
    jfError = '';
    jfFilter = '';
    pick = '';
    addGB = null;
    addNote = '';
    try {
      jfUsers = await getJellyfinUsers();
    } catch (e) {
      jfError = (e as Error).message;
    }
  }

  async function addAccount() {
    addOk = false;
    if (!pick) {
      addNote = 'Pick an account.';
      return;
    }
    if (addGB == null || !Number.isFinite(addGB) || addGB < 0) {
      addNote = 'Enter a size in GB (0 or more).';
      return;
    }
    addBusy = true;
    addOk = false;
    try {
      const { guest_libraries, warning, ...row } = await addFleetUser(pick, Math.round(addGB * GB));
      users = [...(users ?? []), row];
      jfUsers = (jfUsers ?? []).filter((j) => j.jellyfin_id !== pick);
      addNote = warning
        ? `${row.name} added. ${warning}`
        : `${row.name} added with ${formatGB(row.budget)}${guest_libraries ? '; guest libraries on in Jellyfin' : ''}.`;
      addOk = !warning;
      pick = '';
      addGB = null;
    } catch (e) {
      addNote = (e as Error).message;
    } finally {
      addBusy = false;
    }
  }

  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' });
  function ago(iso: string | null): string {
    if (!iso) return 'never';
    const days = Math.round((Date.parse(iso) - Date.now()) / 86_400_000);
    return Math.abs(days) < 1 ? 'today' : rtf.format(days, 'day');
  }
  const when = (iso: string) => new Date(iso).toLocaleDateString(undefined, { dateStyle: 'medium' });

  // One account ------------------------------------------------------------------------------
  let draft = $state<number | null>(null);
  let saving = $state(false);
  let budgetNote = $state('');
  let budgetOk = $state(false);
  let flares = $state<Ticket[] | null>(null);
  let flaresError = $state('');
  let verdicts = $state<Record<number, { verdict: 'rescued' | 'lost'; message: string }>>({});
  let resolving = $state<number | null>(null);
  let noticeTitle = $state('');
  let noticeBody = $state('');
  let noticeNote = $state('');
  let posting = $state(false);
  // Their waiting "more space" request: a larger budget grants it, Decline closes it.
  let spaceMessage = $state('');
  let spaceNote = $state('');
  let spaceOk = $state(false);
  let declining = $state(false);

  // Reset only when another account opens. Saving a budget sets `u.budget`, which re-runs this
  // effect; the id stays the same, so "Saved", the draft and the flares are left alone.
  const accountOpened = keyChange<number | null>();
  $effect(() => {
    const u = selected;
    if (!accountOpened(u?.id ?? null) || !u) return;
    untrack(() => {
      draft = Math.round((u.budget / GB) * 10) / 10;
      budgetNote = '';
      noticeNote = '';
      spaceMessage = '';
      spaceNote = '';
      flares = null;
      flaresError = '';
      getUserTickets(u.id)
        .then((list) => {
          flares = list;
          verdicts = Object.fromEntries(list.map((t) => [t.id, { verdict: 'rescued' as const, message: '' }]));
        })
        .catch((e: Error) => (flaresError = e.message));
    });
  });

  async function saveBudget(u: AdminUser) {
    if (draft == null || !Number.isFinite(draft) || draft < 0) {
      budgetOk = false;
      budgetNote = 'Enter a budget in GB (0 or more).';
      return;
    }
    saving = true;
    const budget = Math.round(draft * GB);
    try {
      const saved = await setBudget(u.id, budget, u.space_request ? spaceMessage.trim() : '');
      // A larger budget than before grants their waiting request (the server tells them in their Log).
      if (u.space_request && budget > u.budget) {
        u.space_request = null;
        spaceMessage = '';
        spaceOk = true;
        spaceNote = 'Granted. They’ll see it in their Log.';
      }
      u.budget = budget;
      budgetOk = !saved.warning;
      budgetNote = saved.warning || (saved.guest_libraries ? 'Saved · guest libraries on in Jellyfin' : 'Saved');
    } catch (e) {
      budgetOk = false;
      budgetNote = (e as Error).message;
    } finally {
      saving = false;
    }
  }

  async function declineAsk(u: AdminUser) {
    declining = true;
    try {
      await declineSpace(u.id, spaceMessage.trim());
      u.space_request = null;
      spaceMessage = '';
      spaceOk = true;
      spaceNote = 'Declined. They’ll see it in their Log.';
    } catch (e) {
      spaceOk = false;
      spaceNote = (e as Error).message;
    } finally {
      declining = false;
    }
  }

  async function resolve(u: AdminUser, t: Ticket) {
    const v = verdicts[t.id];
    if (!v) return;
    resolving = t.id;
    try {
      const done = await resolveTicket(t.id, v.verdict, v.message);
      flares = (flares ?? []).map((x) => (x.id === t.id ? done : x));
      u.open_flares = Math.max(0, u.open_flares - 1);
      flaresError = '';
    } catch (e) {
      flaresError = `${t.title}: ${(e as Error).message}`;
    } finally {
      resolving = null;
    }
  }

  async function postNotice(userId: number | null) {
    if (!noticeTitle.trim()) return;
    posting = true;
    try {
      await postAnnouncement(noticeTitle.trim(), noticeBody.trim(), userId);
      noticeNote = userId === null ? 'Posted to everyone’s Log.' : 'Posted to their Log.';
      noticeTitle = '';
      noticeBody = '';
    } catch (e) {
      noticeNote = (e as Error).message;
    } finally {
      posting = false;
    }
  }

  async function promote(t: GuestTitle) {
    const who = t.owners.join(', ');
    const what = t.media_type === 'series' ? 'the whole series' : 'it';
    if (!confirm(`Move ${t.title} to the main library? This moves ${what} and frees ${who}'s space.`)) return;
    promoting = titleKey(t);
    titlesNote = '';
    try {
      const done = await promoteTitle(t);
      titles = (titles ?? []).filter((x) => titleKey(x) !== titleKey(t));
      titlesNote = `${done.title} joined the main library. It can take a minute or two to show up in Jellyfin.${done.warning ? ' ' + done.warning : ''}`;
      titlesError = '';
      loadUsers();
    } catch (e) {
      titlesError = `${t.title}: ${(e as Error).message}`;
    } finally {
      promoting = null;
    }
  }

  // Asks for missing seasons of main-library shows. Approve adds the season (one search); Decline
  // tells everyone who asked, with the optional message. A failed approve leaves it waiting with why.
  // (The ask state is declared at the top, before the load calls run.)
  async function loadAsks() {
    try {
      asks = await getSeasonAsks();
      asksError = '';
    } catch (e) {
      asksError = (e as Error).message;
    }
  }

  async function decideAsk(a: AdminSeasonAsk, decision: 'approve' | 'decline') {
    askBusy = a.id;
    try {
      await decideSeasonAsk(a.id, decision, declineDrafts[a.id] ?? '');
      asks = (asks ?? []).filter((x) => x.id !== a.id);
      asksError = '';
    } catch (e) {
      asksError = `${a.title}, season ${a.season_number}: ${(e as Error).message}`;
      loadAsks();
    } finally {
      askBusy = null;
    }
  }

  async function decide(rec: AdminRecommendation, decision: 'approve' | 'decline') {
    deciding = rec.id;
    try {
      await decideRecommendation(rec.id, decision);
      recs = (recs ?? []).filter((r) => r.id !== rec.id);
      recsError = '';
    } catch (e) {
      recsError = `${rec.title}: ${(e as Error).message}`;
    } finally {
      deciding = null;
    }
  }
</script>

{#snippet titleRow(t: GuestTitle)}
  <li class="row-plain">
    <div class="grow">
      <strong>{t.title}</strong> <span class="tag">{t.media_type === 'movie' ? 'Movie' : 'Series'}</span>
      <div class="sub">
        {t.owners.join(', ')}{t.seasons.length ? ` · season${t.seasons.length > 1 ? 's' : ''} ${t.seasons.join(', ')}` : ''}
      </div>
    </div>
    <button class="btn" disabled={promoting === titleKey(t)} onclick={() => promote(t)}>
      {promoting === titleKey(t) ? 'Moving…' : 'Move to main library'}
    </button>
  </li>
{/snippet}

{#if selectedId !== null}
  <!-- One account -->
  <a class="back" href="#/bridge"><Icon name="back" size={18} /> Fleet</a>
  {#if users === null}
    <Skeleton height="6rem" />
  {:else if !selected}
    <p class="empty">No such account.</p>
  {:else}
    {@const u = selected}
    <section>
      <h2>{u.name} {#if u.role === 'admin'}<span class="tag">admin</span>{/if}</h2>
      {#if u.movies === null}
        <p class="empty">Usage unknown right now (Radarr/Sonarr not reachable).</p>
      {:else}
        <StorageBar movies={u.movies ?? 0} tv={u.tv ?? 0} reserved={u.reserved} budget={u.budget} />
      {/if}
      <p class="sub">Last request: {ago(u.last_request_at)}</p>
    </section>

    <section class="panel">
      <h3>Budget</h3>
      {#if u.space_request}
        {@const ask = u.space_request}
        <div class="ask">
          <div>
            <strong>Asks for {ask.bytes ? `${formatGB(ask.bytes)} more` : 'more space'}</strong>
            <span class="sub"> · {when(ask.created_at)}</span>
          </div>
          {#if ask.note}<blockquote>{ask.note}</blockquote>{/if}
          <input bind:value={spaceMessage} maxlength="1000" placeholder="Message for their Log (optional)" aria-label="Message for their Log" />
          <div class="inline">
            <span class="sub grow">Save a larger budget below to grant it.</span>
            <button class="btn" type="button" disabled={declining} onclick={() => declineAsk(u)}>{declining ? 'Declining…' : 'Decline'}</button>
          </div>
        </div>
      {/if}
      {#if spaceNote}<p class:ok={spaceOk} class:error={!spaceOk} role="status">{spaceNote}</p>{/if}
      <form class="inline" onsubmit={(e) => { e.preventDefault(); saveBudget(u); }}>
        <label>GB <input type="number" min="0" step="0.1" inputmode="decimal" bind:value={draft} oninput={() => (budgetNote = '')} /></label>
        <button class="btn primary" type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
        {#if budgetNote}<span class:ok={budgetOk} class:error={!budgetOk} role="status">{budgetNote}</span>{/if}
      </form>
    </section>

    <section class="panel">
      <h3>Flares</h3>
      {#if flaresError}<p class="error" role="alert">{flaresError}</p>{/if}
      {#if flares === null}
        {#if !flaresError}<Skeleton height="3rem" />{/if}
      {:else if flares.length === 0}
        <p class="empty">No flares from {u.name}.</p>
      {:else}
        <ul class="list">
          {#each flares as t (t.id)}
            {@const w = ticketWords(t.status)}
            <li class="row-plain column">
              <div><strong>{t.title}</strong> <span class="tagline {w.tone}">{w.tagline}</span></div>
              <div class="sub">{issueWords(t)} · {when(t.created_at)} · {w.caption}</div>
              {#if t.note}<blockquote>{t.note}</blockquote>{/if}
              {#if isBurning(t) && verdicts[t.id]}
                <form class="resolve" onsubmit={(e) => { e.preventDefault(); resolve(u, t); }}>
                  <select bind:value={verdicts[t.id]!.verdict} aria-label="Verdict">
                    <option value="rescued">Rescued (fixed)</option>
                    <option value="lost">Lost at sea (can't fix)</option>
                  </select>
                  <input bind:value={verdicts[t.id]!.message} maxlength="1000" placeholder="Message for their Log (optional)" />
                  <button class="btn primary" type="submit" disabled={resolving === t.id}>
                    {resolving === t.id ? 'Sending…' : 'Resolve'}
                  </button>
                </form>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
    </section>

    <section class="panel">
      <h3>Titles</h3>
      {#if titlesError}<p class="error" role="alert">{titlesError}</p>{/if}
      {#if titlesNote}<p class="ok" role="status">{titlesNote}</p>{/if}
      {#if titles === null}
        <Skeleton height="2.5rem" />
      {:else}
        {@const mine = titles.filter((t) => t.owners.includes(u.name))}
        {#if mine.length === 0}
          <p class="empty">Nothing in {u.name}'s quarters.</p>
        {:else}
          <ul class="list">{#each mine as t (titleKey(t))}{@render titleRow(t)}{/each}</ul>
        {/if}
      {/if}
    </section>

    <section class="panel">
      <h3>Notice for {u.name}</h3>
      <form class="notice" onsubmit={(e) => { e.preventDefault(); postNotice(u.id); }}>
        <input bind:value={noticeTitle} maxlength="200" placeholder="Title" aria-label="Notice title" />
        <textarea bind:value={noticeBody} maxlength="4000" rows="2" placeholder="Message (optional)" aria-label="Notice message"></textarea>
        <div class="inline">
          <button class="btn primary" type="submit" disabled={posting || !noticeTitle.trim()}>Post to their Log</button>
          {#if noticeNote}<span class="sub" role="status">{noticeNote}</span>{/if}
        </div>
      </form>
    </section>
  {/if}
{:else}
  <!-- The fleet -->
  <section>
    <h2>Bridge</h2>
    <dl class="totals">
      <div><dt>Accounts</dt><dd>{users ? totals.accounts : '–'}</dd></div>
      <div><dt>Used</dt><dd>{users ? `${formatGB(totals.used)} / ${formatGB(totals.budget)}` : '–'}</dd></div>
      <div><dt>Over budget</dt><dd class:alert={totals.over > 0}>{users ? totals.over : '–'}</dd></div>
      <div><dt>Flares burning</dt><dd class:warn={totals.flares > 0}>{users ? totals.flares : '–'}</dd></div>
      {#if totals.unlisted > 0}
        <div><dt>Not in Jellyfin after a day</dt><dd class="warn">{totals.unlisted}</dd></div>
      {/if}
      <div><dt>Recs</dt><dd>{recs ? recs.length : '–'}</dd></div>
      <div><dt>Season asks</dt><dd>{asks ? asks.length : '–'}</dd></div>
    </dl>
    {#if accuracy}<p class="sub accuracy">{accuracyText(accuracy)}</p>{/if}

    <div class="fleethead">
      <h3>Fleet</h3>
      <a class="btn guide" href="#/guide">Guest guide</a>
      <button class="btn" aria-expanded={adding} aria-controls="add-account" onclick={openAdd}>
        {adding ? 'Close' : 'Add account'}
      </button>
    </div>
    {#if adding}
      <div class="addpanel" id="add-account">
        <p class="sub">Give someone on Jellyfin space before they first sign in.</p>
        {#if jfError}
          <p class="error" role="alert">{jfError}</p>
        {:else if jfUsers === null}
          <Skeleton height="3rem" />
        {:else if jfUsers.length === 0 && !addNote}
          <p class="empty">Everyone on Jellyfin is already in the fleet.</p>
        {:else}
          <form class="addform" onsubmit={(e) => { e.preventDefault(); addAccount(); }}>
            {#if jfUsers.length === 0}
              <p class="empty">Everyone on Jellyfin is already in the fleet.</p>
            {:else}
              <input type="search" bind:value={jfFilter} placeholder="Find on Jellyfin" aria-label="Find on Jellyfin" />
              <div class="picklist" role="radiogroup" aria-label="Jellyfin accounts">
                {#each jfShown as j (j.jellyfin_id)}
                  <label class="pickrow" class:picked={pick === j.jellyfin_id}>
                    <input type="radio" name="jf-pick" value={j.jellyfin_id} bind:group={pick} onchange={() => (addNote = '')} />
                    {j.name}
                  </label>
                {:else}
                  <p class="empty">No account matches.</p>
                {/each}
              </div>
              <div class="inline">
                <label>GB <input type="number" min="0" step="0.1" inputmode="decimal" bind:value={addGB} oninput={() => (addNote = '')} /></label>
                <button class="btn primary" type="submit" disabled={addBusy || !pick}>{addBusy ? 'Adding…' : 'Add'}</button>
              </div>
            {/if}
            {#if addNote}<p class:ok={addOk} class:error={!addOk} role="status">{addNote}</p>{/if}
          </form>
        {/if}
      </div>
    {/if}
    <input class="find" type="search" bind:value={filter} placeholder="Find an account" aria-label="Find an account" />
    {#if usersError}<p class="error" role="alert">{usersError}</p>{/if}
    {#if users === null}
      {#if !usersError}<div class="stack"><Skeleton height="3rem" /><Skeleton height="3rem" /></div>{/if}
    {:else if fleet.length === 0}
      <p class="empty">{users.length ? 'No account matches.' : 'No accounts yet. Use Add account to give someone on Jellyfin space.'}</p>
    {:else}
      <div class="fleet fade-in" role="table" aria-label="Accounts">
        <div class="fhead" role="row">
          <span role="columnheader">Account</span><span role="columnheader">Storage</span>
          <span role="columnheader" class="num">Used</span><span role="columnheader" class="num">Flares</span>
          <span role="columnheader" class="num">Last request</span>
        </div>
        {#each fleet as u (u.id)}
          {@const isOver = u.budget > 0 && used(u) > u.budget}
          <a class="frow" class:over={isOver} href={`#/bridge/${u.id}`} role="row">
            <span class="name" role="cell">
              <span class="nm">{u.name}{#if u.role === 'admin'} <span class="tag">admin</span>{/if}</span>
              {#if u.space_request}<span class="asks">Asks for {u.space_request.bytes ? `${formatGB(u.space_request.bytes)} more` : 'more space'}</span>{/if}
              {#if u.not_in_jellyfin > 0}<span class="asks">{u.not_in_jellyfin === 1 ? '1 title' : `${u.not_in_jellyfin} titles`} downloaded but not in Jellyfin</span>{/if}
            </span>
            <span class="gauge" role="cell">
              {#if u.movies === null}<span class="sub">unknown</span>
              {:else if u.budget === 0}<span class="sub">no space set</span>
              {:else}<StorageBar movies={u.movies ?? 0} tv={u.tv ?? 0} reserved={u.reserved} budget={u.budget} compact />{/if}
            </span>
            <span class="num gb" role="cell">{formatGB(used(u)).replace(' GB', '')} / {formatGB(u.budget)}</span>
            <span class="num" role="cell">
              {#if u.open_flares > 0}<span class="flarecount"><Icon name="flare" size={14} />{u.open_flares}</span>{:else}<span class="sub">0</span>{/if}
            </span>
            <span class="num sub" role="cell">{ago(u.last_request_at)}</span>
          </a>
        {/each}
      </div>
    {/if}
  </section>

  <section>
    <h3>Recommendations</h3>
    {#if recsError}<p class="error" role="alert">{recsError}</p>{/if}
    {#if recs === null}
      {#if !recsError}<Skeleton height="3rem" />{/if}
    {:else if recs.length === 0}
      <p class="empty">No recommendations waiting.</p>
    {:else}
      <ul class="list">
        {#each recs as r (r.id)}
          <li class="row-plain">
            <div class="grow">
              <strong>{r.title}</strong> <span class="tag">{r.media_type === 'movie' ? 'Movie' : 'Series'}</span>
              <div class="sub">From {r.user_name}</div>
              {#if r.note}<blockquote>{r.note}</blockquote>{/if}
            </div>
            <div class="inline">
              <button class="btn primary" disabled={deciding === r.id} onclick={() => decide(r, 'approve')}>Approve</button>
              <button class="btn" disabled={deciding === r.id} onclick={() => decide(r, 'decline')}>Decline</button>
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  </section>

  <section>
    <h3>Season asks</h3>
    <p class="sub">Missing seasons of main-library shows that guests asked for. Approving adds the season to the main library; it uses no one's space.</p>
    {#if asksError}<p class="error" role="alert">{asksError}</p>{/if}
    {#if asks === null}
      {#if !asksError}<Skeleton height="3rem" />{/if}
    {:else if asks.length === 0}
      <p class="empty">No season asks waiting.</p>
    {:else}
      <ul class="list">
        {#each asks as a (a.id)}
          <li class="row-plain">
            <div class="grow">
              <strong>{a.title}, season {a.season_number}</strong> <span class="tag">{formatGB(a.estimate)}</span>
              <div class="sub">Asked by {a.askers.map((p) => p.name).join(', ')}</div>
              {#each a.askers.filter((p) => p.note) as p (p.name)}
                <blockquote>{p.name}: {p.note}</blockquote>
              {/each}
              {#if a.error}<p class="error" role="status">Last approve failed: {a.error}</p>{/if}
              <input
                bind:value={declineDrafts[a.id]}
                maxlength="1000"
                placeholder="Message if you decline (optional)"
                aria-label={`Message to the guests if you decline ${a.title}, season ${a.season_number}`}
              />
            </div>
            <div class="inline">
              <button class="btn primary" disabled={askBusy === a.id} onclick={() => decideAsk(a, 'approve')}>Approve</button>
              <button class="btn" disabled={askBusy === a.id} onclick={() => decideAsk(a, 'decline')}>Decline</button>
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  </section>

  <section>
    <h3>Notice to all hands</h3>
    <form class="notice" onsubmit={(e) => { e.preventDefault(); postNotice(null); }}>
      <input bind:value={noticeTitle} maxlength="200" placeholder="Title, e.g. Maintenance tonight 11 pm" aria-label="Notice title" />
      <textarea bind:value={noticeBody} maxlength="4000" rows="2" placeholder="Message (optional)" aria-label="Notice message"></textarea>
      <div class="inline">
        <button class="btn primary" type="submit" disabled={posting || !noticeTitle.trim()}>Post to everyone's Log</button>
        {#if noticeNote}<span class="sub" role="status">{noticeNote}</span>{/if}
      </div>
    </form>
  </section>

  <section>
    <details>
      <summary><h3>All guest titles {titles ? `(${titles.length})` : ''}</h3></summary>
      {#if titlesError}<p class="error" role="alert">{titlesError}</p>{/if}
      {#if titlesNote}<p class="ok" role="status">{titlesNote}</p>{/if}
      {#if titles === null}
        <Skeleton height="2.5rem" />
      {:else if titles.length === 0}
        <p class="empty">No guest titles.</p>
      {:else}
        <ul class="list">{#each titles as t (titleKey(t))}{@render titleRow(t)}{/each}</ul>
      {/if}
    </details>
  </section>
{/if}

<style>
  section + section { margin-top: 1.5rem; }
  .stack { display: grid; gap: 0.5rem; }
  .sub { color: var(--mist); font-size: 0.82rem; }
  .tag {
    font-size: 0.68rem;
    font-weight: 700;
    color: var(--mist);
    border: 1px solid var(--line);
    border-radius: 6px;
    padding: 0 0.3rem;
    vertical-align: 0.15em;
  }
  .accuracy { margin: 0.6rem 0 0; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }

  /* Totals: numbers only. */
  /* Two compact rows of three: label above number, no boxes. */
  .totals { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.6rem 1.25rem; margin: 0; }
  .totals div { min-width: 0; }
  .totals { border-block: 1px solid var(--rim-light); padding-block: .75rem; font-variant-numeric: tabular-nums; }
  @media (min-width: 800px) {
    .totals { grid-template-columns: repeat(6, minmax(0, 1fr)); padding-block: 1rem; }
    .totals dd { font-size: 1.16rem; }
  }
  dt { overflow-wrap: anywhere; font-size: 0.68rem; font-weight: 700; color: var(--mist); text-transform: uppercase; letter-spacing: 0.05em; line-height: 1.2; }
  dd { margin: 0.1rem 0 0; font-size: 0.98rem; font-weight: 800; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
  dd.alert { color: var(--coral); }
  dd.warn { color: var(--brass); }

  .find { width: 100%; box-sizing: border-box; margin-bottom: 0.6rem; }

  /* Add account: a panel under the Fleet heading with a short, scrollable pick list. */
  .fleethead .guide { margin-left: auto; text-decoration: none; }
  .fleethead { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; }
  .addpanel { background: var(--deep); border: 1px solid var(--line); border-radius: 12px; padding: 0.75rem 0.9rem; margin-bottom: 0.75rem; }
  .addpanel .sub { margin: 0 0 0.5rem; }
  .addform { display: flex; flex-direction: column; gap: 0.5rem; }
  .addform input[type='search'] { width: 100%; box-sizing: border-box; }
  .addform p { margin: 0; }
  .picklist { max-height: 14rem; overflow-y: auto; border: 1px solid var(--line); border-radius: 10px; }
  .pickrow { display: flex; align-items: center; gap: 0.5rem; padding: 0.55rem 0.75rem; cursor: pointer; overflow-wrap: anywhere; }
  .pickrow + .pickrow { border-top: 1px solid var(--line); }
  .pickrow.picked { color: var(--sea-glass); font-weight: 700; }
  .picklist .empty { padding: 0.55rem 0.75rem; }

  /* Fleet: a table on wide screens, stacked rows on phones. */
  .fleet { --scene-duration: 0ms; border: 1px solid var(--rim-light); border-radius: 12px; overflow: hidden; box-shadow: var(--panel-shadow); background: #0c1c2c; }
  .frow, .pickrow { box-sizing: border-box; min-height: 44px; }
  .frow:nth-child(odd):not(.over):not(:hover) { background: #102336; }
  .frow:focus-visible { outline-offset: -3px; }
  .frow.over { box-shadow: inset 3px 0 var(--coral); }
  .back, details summary { min-height: 44px; line-height: 44px; }
  .fhead, .frow {
    display: grid;
    grid-template-columns: minmax(7rem, 1.2fr) minmax(6rem, 2fr) 7.5rem 4rem 6.5rem;
    align-items: center;
    gap: 0.75rem;
    padding: 0.6rem 0.9rem;
  }
  .fhead { font-size: 0.72rem; font-weight: 700; color: var(--mist); text-transform: uppercase; letter-spacing: 0.06em; background: var(--deep); }
  .frow { color: var(--foam); text-decoration: none; border-top: 1px solid var(--line); }
  .frow:hover { background: var(--deep); }
  .frow.over { background: #2a1416; }
  .frow.over .gb { color: var(--coral); font-weight: 700; }
  .name { font-weight: 700; min-width: 0; }
  .nm, .name .asks { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .gb { font-size: 0.85rem; }
  .flarecount { display: inline-flex; align-items: center; gap: 0.2rem; color: var(--brass); font-weight: 800; }
  @media (max-width: 719px) {
    .fhead { display: none; }
    .frow {
      grid-template-columns: 1fr auto;
      grid-template-areas: 'name gb' 'gauge gauge' 'last flares';
      gap: 0.35rem 0.75rem;
    }
    .name { grid-area: name; }
    .gb { grid-area: gb; }
    .gauge { grid-area: gauge; }
    .frow > .num:nth-child(4) { grid-area: flares; }
    .frow > .num:nth-child(5) { grid-area: last; text-align: left; }
  }

  .list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 0.5rem; }
  .row-plain {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.6rem;
    background: var(--deep);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 0.65rem 0.8rem;
  }
  .row-plain.column { flex-direction: column; align-items: stretch; gap: 0.25rem; }
  .grow { flex: 1; min-width: 12rem; }
  .inline { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; }
  .inline label { display: flex; align-items: center; gap: 0.4rem; font-weight: 600; color: var(--mist); }
  .inline input { width: 7rem; }
  /* A waiting "more space" request, above the Budget field. */
  .ask { display: flex; flex-direction: column; gap: 0.4rem; background: var(--deep); border: 1px solid var(--brass); border-radius: 10px; padding: 0.65rem 0.8rem; margin-bottom: 0.6rem; }
  .ask input { width: 100%; box-sizing: border-box; }
  .ask .grow { min-width: 0; }
  .name .asks { display: block; color: var(--brass); font-size: 0.75rem; font-weight: 700; }
  .resolve { display: flex; flex-wrap: wrap; gap: 0.4rem; margin-top: 0.4rem; }
  .resolve input { flex: 1; min-width: 10rem; }
  .notice { display: flex; flex-direction: column; gap: 0.5rem; }
  .panel { background: transparent; }
  blockquote { margin: 0.35rem 0 0; padding-left: 0.6rem; border-left: 2px solid var(--line); color: var(--mist); white-space: pre-wrap; overflow-wrap: anywhere; }
  .back { display: inline-flex; align-items: center; gap: 0.25rem; color: var(--sea-glass); text-decoration: none; font-weight: 700; margin-bottom: 0.5rem; }
  details summary { cursor: pointer; list-style: none; }
  details summary h3 { display: inline; }
  details summary::before { content: '▸ '; color: var(--mist); }
  details[open] summary::before { content: '▾ '; }
  .btn { font-size: 0.85rem; padding: 0.4rem 0.9rem; }
</style>
