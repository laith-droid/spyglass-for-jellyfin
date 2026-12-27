<script lang="ts">
  // Spyglass: one search box for movies, shows and actors, with a closed-by-default filter sheet. While
  // the box is empty it browses: the Trending and Popular rows, or one list of what matches the filters
  // (Recently added and Picked for you live on the Deck). Titles already on the server offer Play (into Jellyfin); movies offer
  // Request with the size estimate. Tapping a poster opens its title page (#/spyglass/<kind>/<id>),
  // where shows list each season with its own state and action; tapping a person opens their page
  // (#/spyglass/person/<id>) with the same cards. The search stays in memory under the page, so Back
  // returns to the same results and scroll position without searching again.
  import { tick } from 'svelte';
  import { prefersReducedMotion } from 'svelte/motion';
  import {
    addMainSeason,
    ApiError,
    askForSeason,
    getDiscover,
    getOnServer,
    getPerson,
    getServiceRows,
    getTitle,
    requestMovie,
    requestSeason,
    search,
    type HitState,
    type PersonHit,
    type PersonPage,
    type RequestResult,
    type SearchHit,
    type SeasonHit,
    type ServiceRow,
    type TitleDetails,
  } from '../lib/api';
  import FilterSheet from '../lib/FilterSheet.svelte';
  import { NO_FILTERS, activeCount, filterQuery, parsePersonPath, personPath, type Filters } from '../lib/filters.js';
  import PosterCard from '../lib/PosterCard.svelte';
  import AnchorButton from '../lib/AnchorButton.svelte';
  import Horizon from '../lib/Horizon.svelte';
  import PlayButton from '../lib/PlayButton.svelte';
  import RequestSheet from '../lib/RequestSheet.svelte';
  import { requestOptimistically } from '../lib/optimistic.js';
  import { titleCopies } from '../lib/titleCopies.js';
  import { track } from '../lib/events';
  import { createSearchScheduler } from '../lib/searchTiming.js';
  import AskSheet from '../lib/AskSheet.svelte';
  import Skeleton from '../lib/Skeleton.svelte';
  import TitlePage from '../lib/TitlePage.svelte';
  import { formatGB } from '../lib/storageBar.js';
  import { hitWords } from '../lib/states';
  import Icon from '../lib/Icon.svelte';
  import { driveOnline, requestBlockedReason } from '../lib/driveHealth.js';
  import PlaySheet from '../lib/PlaySheet.svelte';
  import { getPlayTarget, isAppleTouch, playLink, setPlayTarget, type PlayTarget } from '../lib/playTarget.js';
  import { parseTitlePath, titlePath } from '../lib/titlePage.js';
  import { tvMode, tvParts } from '../lib/tvSeam';
  import { ACTIONS, CHARACTERS, COLUMNS, press } from '../tv/tvKeys.js';
  import { railAsk, tvSearching } from '../tv/tvState';

  // A missing season of a main-library show: admins add it, guests ask for it.
  interface Props { admin?: boolean }
  let { admin = false }: Props = $props();

  // Only iPhone and iPad choose (Swiftfin, the Jellyfin app or the website); everyone else gets the website.
  const appleTouch = isAppleTouch();
  let playTarget = $state<PlayTarget | null>(appleTouch ? getPlayTarget() : 'web');
  // The title waiting on "Where do you watch?".
  let choosingFor = $state<Pick<SearchHit, 'play_url' | 'app_url'> | null>(null);

  function chosen(target: PlayTarget | null) {
    const hit = choosingFor;
    choosingFor = null;
    if (!target || !hit) return;
    setPlayTarget(target);
    playTarget = target;
    const link = playLink(hit, target);
    if (!link) return;
    // The app link in the same window: a new tab from the home-screen app can leave a blank page.
    if (link.app) window.location.href = link.href;
    else window.open(link.href, '_blank', 'noopener');
  }

  // Non-empty while requests cannot go through (guest drive offline): buttons disable and say why.
  let blocked = $derived(requestBlockedReason($driveOnline));

  let query = $state('');
  let results = $state<SearchHit[] | null>(null);
  let missing = $state<'movies' | 'shows' | null>(null);
  let loading = $state(false);
  let leaving = $state(false);
  let error = $state('');
  let people = $state<PersonHit[]>([]);
  let peopleFirst = $state(false);
  // The server could not apply every filter (Seerr out of reach), so the page says so.
  let limited = $state(false);

  // The filter sheet's state. It applies to typed searches and to Browse.
  let filters = $state<Filters>({ ...NO_FILTERS });
  let filtering = $derived(activeCount(filters) > 0);

  // "On the server": titles the server's own search finds for a typed description. Asked after the same
  // pause as the search, in parallel with it; the server gives up after a second, so a slow answer is
  // just no section. Old answers stay until a new term replaces them, so the section does not flicker.
  let onServer = $state<SearchHit[]>([]);
  $effect(() => {
    const term = query.trim();
    if (term.length < 2) {
      onServer = [];
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      getOnServer(term, controller.signal)
        .then((r) => {
          if (!controller.signal.aborted) onServer = r;
        })
        .catch(() => {
          if (!controller.signal.aborted) onServer = [];
        });
    }, 350);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  });

  // Browse rows (trending, popular movies, popular shows): read once when the page opens and kept, so
  // clearing the box shows them again without a request. A row that cannot be read is just absent.
  const ROWS = [
    ['trending', 'Trending'],
    ['movies', 'Popular movies'],
    ['shows', 'Popular shows'],
  ] as const;
  // TV mode starts from the rows saved for this account and replaces them as the fresh ones arrive.
  const tvData = tvMode() ? tvParts().tvData : null;
  const saved = tvData?.savedHome();
  let rows = $state<Record<'trending' | 'movies' | 'shows', SearchHit[]>>(
    saved?.rows ?? { trending: [], movies: [], shows: [] },
  );
  // Rows not answered yet: TV keeps a placeholder in each one's place, so nothing jumps.
  let waiting = $state({ trending: true, movies: true, shows: true });
  // TV mode waits for all of them, so focus starts on the first row's first poster.
  let rowsPending = $state<number>(ROWS.length);
  $effect(() => {
    const controller = new AbortController();
    for (const [row] of ROWS) {
      (tvData?.takeRow(row) ?? getDiscover(row, NO_FILTERS, controller.signal))
        .then((r) => (rows[row] = r.hits))
        .catch(() => {})
        .finally(() => {
          rowsPending -= 1;
          waiting[row] = false;
        });
    }
    return () => controller.abort();
  });

  // A row per streaming service, under those. Asked for only once they are in, so it never delays them.
  let serviceRows = $state<ServiceRow[]>(saved?.serviceRows ?? []);
  let servicesPending = $state(true);
  let topRowsIn = $derived(rowsPending === 0);
  $effect(() => {
    if (!topRowsIn) return;
    const controller = new AbortController();
    getServiceRows(controller.signal)
      .then((r) => (serviceRows = r))
      .catch(() => {})
      .finally(() => (servicesPending = false));
    return () => controller.abort();
  });

  $effect(() => {
    if (tvData && !servicesPending) tvData.keepHome({ rows, serviceRows });
  });

  // With filters set and nothing typed, Browse is one list of what matches them.
  let browsed = $state<SearchHit[] | null>(null);
  let browseLoading = $state(false);
  let browseError = $state('');
  $effect(() => {
    void filterQuery(filters);
    if (!filtering || query.trim().length >= 2) {
      browsed = null;
      browseLoading = false;
      browseError = '';
      return;
    }
    browseLoading = true;
    browseError = '';
    const controller = new AbortController();
    // A short pause so a few taps on the sheet make one request.
    const timer = setTimeout(() => {
      getDiscover('filtered', filters, controller.signal)
        .then((r) => (browsed = r.hits))
        .catch((e: Error) => {
          if (!controller.signal.aborted) browseError = e.message;
        })
        .finally(() => {
          if (!controller.signal.aborted) browseLoading = false;
        });
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  });

  // Search after a short pause in typing; a newer query cancels the one in flight.
  $effect(() => {
    const term = query.trim();
    void filterQuery(filters);
    if (term.length < 2) {
      results = null;
      missing = null;
      people = [];
      limited = false;
      loading = false;
      error = '';
      return;
    }
    // Reserve the grid during the debounce, without clearing previous results while refining.
    loading = true;
    error = '';
    return schedule(term);
  });

  const schedule = createSearchScheduler({
    search: async (term: string, signal?: AbortSignal) => {
      const r = await search(term, signal, filters);
      track('search', String(Array.isArray(r) ? r.length : r.hits.length));
      return r;
    },
    onResult: (r) => {
      // Older responses are just the list, without the partial-search notice.
      leaving = results === null && !prefersReducedMotion.current;
      results = Array.isArray(r) ? r : r.hits;
      people = Array.isArray(r) ? [] : (r.people ?? []);
      peopleFirst = !Array.isArray(r) && !!r.people_first;
      limited = !Array.isArray(r) && !!r.limited;
      missing = r.missing ?? null;
    },
    onError: (e: Error) => (error = e.message),
    onSettled: () => (loading = false),
  });

  // The title page this address points at (#/spyglass/<kind>/<id>), or null for the search.
  let route = $state(parseTitlePath(location.hash));
  // The person page this address points at (#/spyglass/person/<id>), or null.
  let personId = $state(parsePersonPath(location.hash));
  $effect(() => {
    const onHash = () => {
      route = parseTitlePath(location.hash);
      personId = parsePersonPath(location.hash);
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  });

  // A show Seerr knows without a TVDB id has only its TMDB id: it is listed, but has no page.
  const keyOf = (hit: Pick<SearchHit, 'kind' | 'tmdb_id' | 'tvdb_id'>) =>
    `${hit.kind}-${hit.kind === 'movie' ? hit.tmdb_id : (hit.tvdb_id ?? `t${hit.tmdb_id}`)}`;
  const pathOf = (hit: SearchHit) =>
    titlePath(hit.kind, hit.kind === 'movie' ? hit.tmdb_id : hit.tvdb_id) ?? '';

  // Where the results were scrolled to and which poster opened the page, kept for Back. Set only when
  // the page was opened from the results, so Back can step back in history; after a reload or a link
  // straight to the page there is nothing to go back to, and Back goes to an empty search instead.
  let returnTo = $state<{ scroll: number; href: string } | null>(null);

  function opened(href: string) {
    // From a person's page to a title, Back goes to the person; only the results remember their scroll.
    if (route === null && personId === null) returnTo = { scroll: window.scrollY, href };
  }

  function back() {
    if (returnTo) history.back();
    else location.hash = '#/spyglass';
  }

  // Back on the results (by any route: on-screen, browser, phone gesture, the tab): same scroll, and
  // focus on the poster that opened the page.
  let wasOnPage = false;
  $effect(() => {
    const onPage = route !== null || personId !== null;
    if (onPage && !wasOnPage) window.scrollTo(0, 0);
    if (!onPage && wasOnPage && returnTo) {
      const { scroll, href } = returnTo;
      returnTo = null;
      tick().then(() => {
        window.scrollTo(0, scroll);
        // TV mode's remote control finds the poster itself, in the row it was in (tvNav.ts).
        if (tvMode()) return;
        const link = [...document.querySelectorAll<HTMLAnchorElement>('a[data-title-link]')].find(
          (a) => a.dataset.titleLink === href,
        );
        link?.focus({ preventScroll: true });
      });
    }
    wasOnPage = onPage;
  });

  // TV mode's rail has two ways into this page: Search (the box) and Home (browsing, the box empty).
  const tv = tvMode();
  const TvHero = tv ? tvParts().TvHero : null;
  let tvMovies = $derived((results ?? []).filter((h) => h.kind === 'movie'));
  let tvShows = $derived((results ?? []).filter((h) => h.kind !== 'movie'));
  // The first row's place is still a placeholder: TV's focus waits for it.
  let firstRowPending = $derived.by(() => {
    const first = ROWS.find(([r]) => rows[r].length > 0 || waiting[r]);
    return !!first && rows[first[0]].length === 0;
  });
  let anyRow = $derived(ROWS.some(([r]) => rows[r].length > 0) || serviceRows.length > 0);
  // TV's hero belongs to browsing (the rows, or the filtered list), not to a typed search.
  // Search on TV is the letter grid on the left and the results on the right; Home is the hero and rows.
  let searchMode = $state(false);
  let tvGrid = $derived(tv && (searchMode || query.trim() !== ''));
  // Latch the grid on once a query arrives (voice into the box), so Delete/Clear never unmounts it under a focused key.
  // Only the rail's Home resets it.
  $effect(() => {
    if (tv && query.trim() !== '') searchMode = true;
  });
  let hero = $derived(
    tv && !tvGrid && (filtering ? browsed?.length !== 0 : rowsPending > 0 || anyRow),
  );
  let searchInput = $state<HTMLInputElement | null>(null);
  let keysEl = $state<HTMLElement | null>(null);
  // The letter last pressed; the rail's Search returns to it.
  let lastKey = '';
  function focusKeys() {
    const keys = keysEl?.querySelectorAll<HTMLElement>('button');
    const target = [...(keys ?? [])].find((b) => b.dataset.key === lastKey) ?? keys?.[0];
    target?.focus();
    return !!target;
  }
  $effect(() => {
    const ask = $railAsk;
    if (!ask) return;
    returnTo = null; // the rail chose where to go, not the poster last opened
    if (ask === 'home') {
      query = '';
      searchMode = false;
    } else {
      if (tv) searchMode = true;
      if (tv) {
        if (!focusKeys()) return; // a title or person page is still up; the letters are on their way
      } else {
        if (!searchInput) return; // a title or person page is still up; the box is on its way
        searchInput.focus();
      }
    }
    railAsk.set(null);
  });
  // Which of the two the rail marks: Search while in the box or grid, or with something typed.
  $effect(() => {
    if (!tv) return;
    const onFocus = (e: FocusEvent) => {
      if ((e.target as Element).closest('main'))
        tvSearching.set(e.target === searchInput || searchMode || query.trim() !== '');
    };
    document.addEventListener('focusin', onFocus);
    return () => {
      document.removeEventListener('focusin', onFocus);
      tvSearching.set(false);
    };
  });

  // The page's title: one lookup when the page opens (and on Retry), nothing in the background.
  let page = $state<TitleDetails | null>(null);
  let pageLoading = $state(false);
  let pageError = $state('');
  let pageNotFound = $state(false);
  let attempt = $state(0);

  $effect(() => {
    const r = route;
    void attempt;
    page = null;
    pageError = '';
    pageNotFound = false;
    if (!r) {
      pageLoading = false;
      return;
    }
    const controller = new AbortController();
    // TV mode: the hero has usually read this title already, so it shows at once and is checked again.
    const key = `${r.kind}:${r.id}`;
    const known = tvData?.titles.peek(key);
    const seen = () => track('request_open', r.kind === 'movie' ? 'movie' : 'season');
    if (known) {
      page = known;
      seen();
    }
    pageLoading = !known;
    (tvData ? tvData.titles.load(key) : getTitle(r.kind, r.id, controller.signal))
      .then((t) => {
        if (controller.signal.aborted) return;
        if (!known) seen();
        if (!known || JSON.stringify(known) !== JSON.stringify(t)) page = t;
      })
      .catch((e: Error) => {
        if (controller.signal.aborted) return;
        const gone = e instanceof ApiError && e.status === 404;
        if (known && !gone) return;
        page = null;
        if (gone) pageNotFound = true;
        else pageError = e.message;
      })
      .finally(() => {
        if (!controller.signal.aborted) pageLoading = false;
      });
    return () => controller.abort();
  });

  // The person's page: one read when it opens (and on Retry), nothing in the background.
  let person = $state<PersonPage | null>(null);
  let personLoading = $state(false);
  let personError = $state('');
  let personAttempt = $state(0);
  // What can be played now sits on top; the rest of the career shows 40 at a time, from what was fetched.
  const PERSON_STEP = 40;
  let personShown = $state(PERSON_STEP);
  const personOnServer = $derived((person?.hits ?? []).filter((h) => h.state === 'play'));
  const others = $derived((person?.hits ?? []).filter((h) => h.state !== 'play'));
  const shownOthers = $derived(others.slice(0, personShown));

  $effect(() => {
    const id = personId;
    void personAttempt;
    person = null;
    personShown = PERSON_STEP;
    personError = '';
    if (id === null) {
      personLoading = false;
      return;
    }
    const controller = new AbortController();
    personLoading = true;
    getPerson(id, controller.signal)
      .then((p) => (person = p))
      .catch((e: Error) => {
        if (!controller.signal.aborted) personError = e.message;
      })
      .finally(() => {
        if (!controller.signal.aborted) personLoading = false;
      });
    return () => controller.abort();
  });

  // The state as a poster badge; the words stay in its title and aria-label.
  function badgeOf(state: HitState) {
    const words = hitWords(state);
    if (!words) return null;
    // Titles on the server get no badge: the Play button says it. Only the Requested clock stays.
    if (state === 'play') return null;
    return { icon: 'clock' as const, tone: words.tone, label: words.caption };
  }

  // Every title the page holds: one can be in several rows and lists, and a request, add or ask has
  // to show on each copy (the title page itself is read fresh each time it opens).
  const held = (title: SearchHit): SearchHit[] => [
    title,
    ...(results ?? []),
    ...onServer,
    ...Object.values(rows).flat(),
    ...serviceRows.flatMap((r) => r.hits),
    ...(browsed ?? []),
    ...(person?.hits ?? []),
  ];

  // The movie or season whose confirm sheet is open. Once requested, `item` (the movie hit or the
  // season row) turns to "added", so it shows as charted without a new search.
  interface Requesting {
    title: string;
    estimate: number;
    guessed?: boolean;
    send: () => Promise<RequestResult>;
    item: { state: HitState };
    hit: SearchHit;
    season: number | null;
  }
  let requesting = $state<Requesting | null>(null);

  function requestMovieHit(hit: SearchHit) {
    const tmdbId = hit.tmdb_id;
    if (tmdbId == null) return;
    requesting = {
      title: hit.title,
      estimate: hit.estimate ?? 0,
      send: () => requestMovie(tmdbId),
      item: hit,
      hit,
      season: null,
    };
  }

  function requestSeasonHit(hit: SearchHit, s: SeasonHit) {
    const tvdbId = hit.tvdb_id;
    if (tvdbId == null) return;
    requesting = {
      title: `${hit.title}, Season ${s.number}`,
      estimate: s.estimate ?? 0,
      guessed: s.guessed,
      send: () => requestSeason(tvdbId, s.number),
      item: s,
      hit,
      season: s.number,
    };
  }

  // The receipt and the cards behind it should agree as soon as the server confirms.
  // Capture the items before awaiting: the guest can dismiss the sheet during a request.
  // Every copy flips to "added" at once and goes back if the server refuses (the sheet shows why).
  function sendRequest() {
    const pending = requesting!;
    const { items, shows } = titleCopies(held(pending.hit), pending.hit, pending.season);
    const targets = [...new Set([pending.item, ...items, ...shows])];
    // A request changes what a title answers: read it again next time.
    return requestOptimistically(targets, pending.send).finally(() => tvData?.titles.clear());
  }

  // The main-library season whose add (admin) or ask (guest) sheet is open.
  interface Asking { hit: SearchHit; season: SeasonHit }
  let asking = $state<Asking | null>(null);

  function sendAsk(note: string) {
    const { hit, season } = asking!;
    const tvdbId = hit.tvdb_id!;
    return admin ? addMainSeason(tvdbId, season.number) : askForSeason(tvdbId, season.number, note);
  }

  function closeAsk(done: boolean) {
    if (done) tvData?.titles.clear();
    if (done && asking) {
      const change = (item: { state: HitState; asked?: boolean }) => {
        if (admin) item.state = 'added';
        else item.asked = true;
      };
      change(asking.season);
      titleCopies(held(asking.hit), asking.hit, asking.season.number).items.forEach(change);
    }
    asking = null;
  }
</script>

{#if asking}
  <AskSheet
    title={`${asking.hit.title}, Season ${asking.season.number}`}
    estimate={asking.season.estimate ?? 0}
    guessed={asking.season.guessed}
    {admin}
    send={sendAsk}
    onclose={closeAsk}
  />
{/if}

{#if requesting}
  <RequestSheet
    title={requesting.title}
    estimate={requesting.estimate}
    guessed={requesting.guessed}
    send={sendRequest}
    onclose={() => (requesting = null)}
  />
{/if}

{#if choosingFor}
  <PlaySheet onclose={chosen} />
{/if}

{#snippet peopleList(compact: boolean)}
  <ul class="people" class:compact aria-label="People">
    {#each people as p (p.id)}
      {@const href = personPath(p.id) ?? ''}
      <li>
        <a class="person" {href} onclick={() => opened(href)} data-title-link={href}>
          <span class="photo">
            {#if p.photo}<img src={p.photo} alt="" loading="lazy" />{:else}{p.name.slice(0, 1)}{/if}
          </span>
          <span class="who">
            <strong>{p.name}</strong>
            {#if p.known_for}<small>{p.known_for}</small>{/if}
          </span>
        </a>
      </li>
    {/each}
  </ul>
{/snippet}

{#snippet card(hit: SearchHit, index?: number)}
  {@const href = pathOf(hit)}
  {@const badge = badgeOf(hit.state)}
  <PosterCard
    title={hit.title}
    subtitle={[hit.year || '', hit.kind === 'series' ? 'TV' : 'Movie'].filter(Boolean).join(' · ')}
    image={hit.poster ?? ''}
    {badge}
    {index}
    {href}
    onopen={() => opened(href)}
    hero={{ year: hit.year, overview: hit.overview }}
  >
    {#snippet corner()}
      {#if hit.anchorable}
        <AnchorButton overlay kind={hit.kind} id={(hit.kind === 'movie' ? hit.tmdb_id : hit.tvdb_id)!} />
      {/if}
    {/snippet}
    <!-- Keep the state in the same spot as the action it replaces. -->
    <div class="actions">
      {#if hit.state === 'play' && hit.play_url}
        <PlayButton {hit} target={playTarget} onchoose={() => (choosingFor = hit)} small />
      {:else if hit.kind === 'movie' && hit.state === 'added'}
        <!-- Asked for but not downloaded (or only a Coming Soon stand-in): nothing to play. -->
        <span class="on-way" role="status"><Icon name="clock" size={14} /> Requested</span>
      {:else if hit.kind === 'series' && href}
        <!-- The same page as the poster: the season list, where each season has its own action. -->
        <a class="btn small seasons" {href} onclick={() => opened(href)}>Seasons</a>
      {:else if hit.state === 'added'}
        <span class="on-way" role="status"><Icon name="clock" size={14} /> Requested</span>
      {:else if hit.kind === 'movie' && hit.state === 'request'}
        <button class="btn small request" onclick={() => requestMovieHit(hit)} disabled={!!blocked} title={blocked || undefined}>
          Request · {formatGB(hit.estimate ?? 0)}
        </button>
      {/if}
    </div>
  </PosterCard>
{/snippet}

<!-- One scrolling row of cards (a wrapping grid from tablet width up). -->
{#snippet row(heading: string, hits: SearchHit[], first = true)}
  <h3 class="recent-heading">{heading}</h3>
  <!-- data-tv-top: TV shows the page from the top while the focused poster fits there, so rows stay put. -->
  <div class="recent-row" data-tv-first={first ? '' : undefined} data-tv-top={tv && first ? '' : undefined}>
    {#each hits as hit (keyOf(hit))}
      <div class="recent-card">{@render card(hit)}</div>
    {/each}
  </div>
{/snippet}

<!-- TV: a row not answered yet, at a row's height. -->
{#snippet rowSlot(heading: string)}
  <h3 class="recent-heading">{heading || ' '}</h3>
  <div class="recent-row" aria-hidden="true">
    {#each [1, 2, 3, 4, 5, 6] as n (n)}
      <div class="recent-card placeholders"><Skeleton poster /><div class="lines"></div></div>
    {/each}
  </div>
{/snippet}

{#if route}
  <TitlePage
    title={page}
    loading={pageLoading}
    error={pageError}
    notFound={pageNotFound}
    {admin}
    {blocked}
    {playTarget}
    onback={back}
    onretry={() => attempt++}
    onchooseplay={(t) => (choosingFor = t)}
    onrequestmovie={requestMovieHit}
    onrequestseason={requestSeasonHit}
    onask={(t, s) => (asking = { hit: t, season: s })}
  />
{:else if personId !== null}
  <section class="person-page">
    <button class="btn back" data-tv-back onclick={back}>
      <span aria-hidden="true">←</span> Back
    </button>
    {#if personError}
      <p class="empty" role="alert">{personError}</p>
      <button class="btn" onclick={() => personAttempt++}>Retry</button>
    {:else if person}
      <header class="person-head">
        <span class="photo big">
          {#if person.person.photo}<img src={person.person.photo} alt="" />{:else}{person.person.name.slice(0, 1)}{/if}
        </span>
        <div>
          <h2>{person.person.name}</h2>
          {#if person.person.known_for}<p class="muted">{person.person.known_for}</p>{/if}
        </div>
      </header>
      {#if person.hits.length}
        {#if personOnServer.length}
          <h3 class="group">On the server</h3>
          <div class="poster-grid">
            {#each personOnServer as hit, index (keyOf(hit))}{@render card(hit, index)}{/each}
          </div>
        {/if}
        {#if others.length}
          {#if personOnServer.length}<h3 class="group">All credits</h3>{/if}
          <div class="poster-grid">
            {#each shownOthers as hit, index (keyOf(hit))}{@render card(hit, index)}{/each}
          </div>
          {#if shownOthers.length < others.length}
            <button class="btn show-more" onclick={() => (personShown += PERSON_STEP)}>Show more</button>
          {/if}
        {/if}
      {:else}
        <p class="empty center">No films or shows to list for them.</p>
      {/if}
    {:else}
      <div class="poster-grid placeholders" aria-busy="true" aria-label="Loading">
        {#each [1, 2, 3, 4, 5, 6] as n (n)}
          <div><Skeleton poster /></div>
        {/each}
      </div>
    {/if}
  </section>
{:else if tvGrid}
<section class="tv-search">
  <h2 class="sr-only">Spyglass</h2>
  <div class="tv-left">
    <!-- Select opens the Fire TV keyboard (tv/tvType.js); the grid below is for quick edits. -->
    <label class="searchbox">
      <Icon name="spyglass" size={22} />
      <input
        type="search"
        inputmode="none"
        data-tv-search
        enterkeyhint="done"
        placeholder="Type or say a title"
        aria-label="Search movies, TV shows and actors"
        autocomplete="off"
        bind:value={query}
        bind:this={searchInput}
      />
    </label>
    <div class="keys" role="group" aria-label="Letters" style:--cols={COLUMNS} bind:this={keysEl}>
      {#each CHARACTERS as ch, i (ch)}
        <button type="button" class="key" data-tv-first={i === 0 ? '' : undefined}
          data-key={ch} onclick={() => ((lastKey = ch), (query = press(query, ch)))}>{ch}</button>
      {/each}
      {#each ACTIONS as action (action)}
        <button type="button" class="key action" data-key={action}
          onclick={() => ((lastKey = action), (query = press(query, action)))}>
          {action === 'space' ? 'Space' : action === 'delete' ? 'Delete' : 'Clear'}
        </button>
      {/each}
    </div>
  </div>
  <div class="tv-right" aria-busy={loading}>
    <FilterSheet bind:filters />
    {#if query.trim().length < 2}
      {#if filtering && browsed && browsed.length > 0}
        {@render row('Matches', browsed, false)}
      {:else if filtering && browsed}
        <p class="empty">Nothing matches those filters. Try loosening one.</p>
      {:else}
        <p class="empty prompt"><span>What are we watching?</span> Pick letters on the left, or say it.</p>
      {/if}
    {:else}
      {#if !error && results && limited}
        <p class="empty" role="status">Some filters are paused for a moment, so these results may include extras.</p>
      {/if}
      {#if !error && results && missing}
        <p class="empty" role="status">
          {missing === 'shows' ? 'Shows' : 'Movies'} can't be searched right now; try again in a few minutes.
        </p>
      {/if}
      <!-- Letter by letter ("abd") the semantic matches are junk: the section waits for a second word. -->
      {#if onServer.length > 0 && query.trim().split(/\s+/).length >= 2}{@render row('On the server', onServer, false)}{/if}
      {#if error}
        <p class="empty" role="alert">{error}</p>
      {:else if results && results.length === 0 && people.length === 0}
        <p class="empty">Nothing on the horizon for “{query.trim()}”. Try another title or check the spelling.</p>
      {:else if !results}
        <div class="poster-grid placeholders" aria-busy="true" aria-label="Searching">
          {#each [1, 2, 3, 4, 5, 6] as n (n)}
            <div><Skeleton poster /><div class="lines"></div></div>
          {/each}
        </div>
      {:else}
        <div class:refining={loading}>
          {#if tvMovies.length > 0}{@render row('Movies', tvMovies, false)}{/if}
          {#if tvShows.length > 0}{@render row('Shows', tvShows, false)}{/if}
          {#if people.length > 0}
            <h3 class="recent-heading">People</h3>
            <div class="recent-row people-row">
              {#each people as p (p.id)}
                {@const href = personPath(p.id) ?? ''}
                <a class="tv-person" {href} onclick={() => opened(href)} data-title-link={href}>
                  <span class="photo big">
                    {#if p.photo}<img src={p.photo} alt="" loading="lazy" />{:else}{p.name.slice(0, 1)}{/if}
                  </span>
                  <strong>{p.name}</strong>
                </a>
              {/each}
            </div>
          {/if}
        </div>
      {/if}
    {/if}
  </div>
</section>
{:else}
<section aria-busy={tv && firstRowPending && query === '' ? 'true' : undefined}>
  <h2 class="sr-only">Spyglass</h2>
  {#if hero && TvHero}<TvHero />{/if}
  {#if !tv}
  <label class="searchbox">
    <Icon name="spyglass" size={22} />
    <input
      type="search"
      placeholder="Search for a movie, show or actor"
      aria-label="Search movies, TV shows and actors"
      autocomplete="off"
      enterkeyhint="search"
      bind:value={query}
      bind:this={searchInput}
    />
  </label>
  {/if}
  <FilterSheet bind:filters />

  {#if !error && results && limited}
    <p class="empty" role="status">Some filters are paused for a moment, so these results may include extras.</p>
  {/if}
  {#if !error && results && missing}
    <p class="empty" role="status">
      {missing === 'shows' ? 'Shows' : 'Movies'} can't be searched right now; try again in a few minutes.
    </p>
  {/if}
  <!-- What the server already has for a description; arrives on its own and never delays the results. -->
  {#if onServer.length > 0 && query.trim().length >= 2}
    <div class="on-server">{@render row('On the server', onServer)}</div>
  {/if}
  {#if error}
    <p class="empty" role="alert">{error}</p>
  {:else if results && results.length === 0 && people.length === 0}
    <p class="empty center">Nothing on the horizon for “{query.trim()}”. Try another title or check the spelling.</p>
  {:else if loading || results}
    {#if results && people.length > 0 && peopleFirst}{@render peopleList(false)}{/if}
    <div class="search-stack">
      {#if !results || (leaving && !prefersReducedMotion.current)}
        <div class="poster-grid placeholders" class:leaving={!!results} aria-busy="true" aria-label="Searching"
          aria-hidden={results ? 'true' : undefined}
          onanimationend={(e) => { if (e.animationName === 'fade-out') leaving = false; }}>
          {#each [1, 2, 3, 4, 5, 6] as n (n)}
            <div>
              <Skeleton poster />
              <div class="lines"></div>
              <div class="actions"></div>
            </div>
          {/each}
        </div>
      {/if}
      {#if results}
        <div class="poster-grid" class:refining={loading} aria-busy={loading}>
          {#each results as hit, index (keyOf(hit))}{@render card(hit, index)}{/each}
        </div>
      {/if}
    </div>
    {#if results && people.length > 0 && !peopleFirst}{@render peopleList(true)}{/if}
  {:else if filtering}
    <!-- Browse with filters: one list of what matches, instead of the rows. -->
    {#if browseError}
      <p class="empty" role="alert">{browseError}</p>
    {:else if browsed && browsed.length === 0}
      <p class="empty center">Nothing matches those filters. Try loosening one.</p>
    {:else if browsed}
      <div class="poster-grid" data-tv-first data-tv-top={tv ? '' : undefined} class:refining={browseLoading} aria-busy={browseLoading}>
        {#each browsed as hit, index (keyOf(hit))}{@render card(hit, index)}{/each}
      </div>
    {:else}
      <div class="poster-grid placeholders" aria-busy="true" aria-label="Loading">
        {#each [1, 2, 3, 4, 5, 6] as n (n)}
          <div><Skeleton poster /></div>
        {/each}
      </div>
    {/if}
  {:else}
    <!-- Under TV's hero the rows start at once; the rail has Search. -->
    {#if !hero}
      <Horizon compact={query.trim() === '' && anyRow} />
      <p class="empty center prompt">
        <span>Search for a movie, show or actor.</span>{#if !anyRow} If it's already aboard, you can play it.{/if}
      </p>
    {/if}

    {#each ROWS as [name, heading] (name)}
      {#if rows[name].length > 0}{@render row(heading, rows[name])}
      {:else if tv && waiting[name]}{@render rowSlot(heading)}{/if}
    {/each}
    {#each serviceRows as service (service.name)}
      {@render row(service.name, service.hits)}
    {/each}
    {#if tv && servicesPending && serviceRows.length === 0}{@render rowSlot('')}{/if}
  {/if}
</section>
{/if}

<style>
  .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  .searchbox {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    margin: 0.25rem 0 1.25rem;
    padding: 0 0.95rem;
    color: #62cfee;
    background: var(--panel);
    border: 1px solid var(--rim-light);
    border-radius: 999px;
    box-shadow: var(--panel-shadow);
  }
  .searchbox:focus-within { border-color: var(--sea-glass); color: var(--sea-glass); box-shadow: 0 0 0 3px #4fd1c51a, 0 6px 26px #0097d21c; }
  .searchbox input[type='search'] { flex: 1; min-width: 0; border: 0; border-radius: 0; background: none; padding: 0.9rem 0; outline: none; box-shadow: none; }
  .searchbox input::placeholder { color: #adc4d7; }
  .center { text-align: center; }
  /* People first: a round photo, the name and a few of their titles; the whole row is one 44 px+ target. */
  .people { list-style: none; margin: 0 0 1.1rem; padding: 0; display: grid; gap: 0.5rem; }
  .person {
    display: flex; align-items: center; gap: 0.85rem; min-height: 64px; padding: 0.4rem 0.8rem 0.4rem 0.45rem;
    color: inherit; text-decoration: none; background: var(--panel); border: 1px solid var(--rim-light);
    border-radius: 999px; box-shadow: var(--panel-shadow);
  }
  .people.compact { margin: 1.1rem 0 0; }
  .people.compact .person { min-height: 48px; }
  .people.compact .photo { width: 40px; height: 40px; }
  .person:hover, .person:focus-visible { border-color: var(--sea-glass); }
  .person .who { display: grid; min-width: 0; }
  .person strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .person small { color: var(--mist); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .photo {
    flex: none; display: grid; place-items: center; width: 52px; height: 52px; overflow: hidden;
    border-radius: 50%; background: var(--shallow); color: var(--foam); font-weight: 800;
  }
  .photo.big { width: 84px; height: 84px; font-size: 1.8rem; }
  .photo img { width: 100%; height: 100%; object-fit: cover; }
  .person-page .back { min-height: 44px; margin-bottom: 0.9rem; }
  .person-head { display: flex; align-items: center; gap: 1rem; margin-bottom: 1.1rem; }
  .person-head h2 { margin: 0; }
  .person-page .group { margin: 1.2rem 0 0.6rem; color: var(--mist); font-size: 1rem; font-weight: 600; }
  .person-page .show-more { min-height: 44px; width: 100%; margin-top: 1rem; }
  .person-head p { margin: 0.2rem 0 0; color: var(--mist); }
  @media (prefers-reduced-motion: no-preference) {
    .person-head { animation: surface var(--state-time) var(--ease); }
  }
  .recent-heading { margin: 1rem 0 0.6rem; font-size: 1rem; }
  /* One scrolling row on phones; it wraps from tablet width up. */
  .recent-row { display: flex; gap: 0.85rem; overflow-x: auto; padding-bottom: 0.5rem; scroll-snap-type: x proximity; }
  /* Fixed width (and min-width 0) so a long title without a poster cannot stretch its tile. */
  .recent-card { flex: 0 0 130px; width: 130px; min-width: 0; max-width: 130px; scroll-snap-align: start; }
  @media (min-width: 600px) {
    .recent-row { flex-wrap: wrap; overflow-x: visible; }
    .recent-card { flex-basis: 140px; width: 140px; max-width: 140px; }
  }
  .prompt { margin-top: 0.75rem; text-wrap: balance; }
  .prompt span { display: block; margin-bottom: 0.4rem; font-size: clamp(1.15rem, 3vw, 1.38rem); font-weight: 800; color: var(--foam); }
  /* Overlap the outgoing placeholders with the cards, not another row below them. */
  .search-stack {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    --title-line: 1.25rem;
    --subtitle-line: 1.1rem;
  }
  .search-stack .poster-grid { grid-area: 1 / 1; align-self: start; }
  /* Refining: the old results quiet down at once, so the screen never looks idle while we ask. */
  .poster-grid.refining { opacity: 0.55; }
  .placeholders { pointer-events: none; }
  /* TV's row placeholders: the caption's two lines, so the real row takes the same height. */
  .recent-card.placeholders { --title-line: 1.36rem; --subtitle-line: 1.36rem; }
  .lines {
    display: grid;
    padding-top: 0.35rem;
    grid-template-rows: var(--title-line) var(--subtitle-line);
    align-items: center;
  }
  /* One moving highlight per card; leave the small bars still. */
  .lines::before, .lines::after, .placeholders .actions::before {
    content: '';
    background: var(--shallow);
    border-radius: 6px;
  }
  .lines::before { width: 82%; height: 0.72rem; }
  .lines::after { width: 56%; height: 0.55rem; }
  .placeholders .actions::before { height: 1.85rem; opacity: 0.65; }
  .on-way {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 0.3rem;
    min-height: 44px;
    border-radius: var(--card-radius);
    color: var(--brass);
    background: transparent;
    border: 1px solid #f2c14e80;
    font-size: 0.76rem;
    font-weight: 700;
    line-height: 1.2;
    text-align: center;
    text-wrap: balance;
  }
  @media (prefers-reduced-motion: no-preference) {
    .searchbox:focus-within :global(svg) { animation: focus-lens var(--entry-time) var(--ease); }
    .placeholders { animation: fade-in var(--state-time) var(--ease); }
    .placeholders.leaving { animation: fade-out var(--state-time) var(--ease-away) forwards; }
    .on-way { animation: surface var(--state-time) var(--ease); }
    .poster-grid { transition: opacity var(--press-time) var(--ease); }
  }
  @keyframes focus-lens { from { transform: rotate(-8deg) scale(0.9); } }
  /* Reserved height so cards with and without a button stay the same height. */
  .actions { display: flex; flex-direction: column; padding-top: 0.35rem; min-height: 44px; }
  .btn.small {
    display: grid;
    place-items: center;
    min-height: 44px;
    box-sizing: border-box;
    text-align: center;
    font-size: 0.78rem;
    padding: 0.32rem 0.4rem;
    border-radius: 8px;
    text-decoration: none;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .request { background: #0b2c43; color: #8ce5ff; border-color: #1c7093; }
  @media (min-width: 600px) {
    .on-way { padding: 0 0.4rem; }
    .btn.small, .on-way { font-size: .85rem; }
  }
  .request:disabled { color: var(--mist); border-color: var(--line); opacity: 0.7; }
</style>
