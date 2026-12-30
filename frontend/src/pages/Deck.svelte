<script lang="ts">
  // The Deck: what has been added to the server and by whom, newest first, with the one reaction (a gold
  // anchor) and a leaderboard of titles ranked by all the anchors they have. Only additions, never
  // what anyone watched. A person can turn their name off in Quarters; then their titles are not shown at all.
  import { getDeck, getLeaderboard, getPicked, type AnchorChange, type DeckCard, type Rank, type SearchHit } from '../lib/api';
  import { track } from '../lib/events';
  import AnchorButton from '../lib/AnchorButton.svelte';
  import { addedLine, anchorWords } from '../lib/deck.js';
  import Icon from '../lib/Icon.svelte';
  import PlayButton from '../lib/PlayButton.svelte';
  import PlaySheet from '../lib/PlaySheet.svelte';
  import PosterCard from '../lib/PosterCard.svelte';
  import { getPlayTarget, isAppleTouch, playLink, setPlayTarget, type PlayTarget } from '../lib/playTarget.js';
  import Skeleton from '../lib/Skeleton.svelte';
  import { titlePath } from '../lib/titlePage.js';
  import { tvMode, tvParts } from '../lib/tvSeam';

  // TV mode has no switches: rows of posters for the picks, the top ten and what is new.
  const tv = tvMode();
  const TvHero = tv ? tvParts().TvHero : null;
  const TOP = 10;

  let view = $state<'feed' | 'board'>('feed');

  let cards = $state<DeckCard[] | null>(null);
  let error = $state('');
  let board = $state<Rank[] | null>(null);
  let boardError = $state('');

  async function loadFeed() {
    error = '';
    try {
      cards = await getDeck();
    } catch (e) {
      error = (e as Error).message;
    }
  }
  loadFeed();
  track('deck_view');

  // Picked for you: recommendations for this user, titles on the server only, at the top of the feed.
  // No history or a failure means the row is simply absent.
  let picked = $state<SearchHit[]>([]);
  // TV starts focus on the first row, so it waits for this one too.
  let pickedPending = $state(true);
  $effect(() => {
    const controller = new AbortController();
    getPicked(controller.signal)
      .then((r) => (picked = r))
      .catch(() => {})
      .finally(() => (pickedPending = false));
    return () => controller.abort();
  });

  // The leaderboard is read when it is opened (TV: once).
  let boardAttempt = $state(0);
  $effect(() => {
    if (view !== 'board' && !tv) return;
    void boardAttempt;
    let live = true;
    // Never show anchors from before a visit to the feed.
    board = null;
    boardError = '';
    known.clear();
    ticks = {};
    getLeaderboard()
      .then((rows) => live && (board = rows))
      .catch((e: Error) => live && (boardError = e.message));
    return () => (live = false);
  });

  // An anchor given or taken back on either view: the feed's card follows, and the board's row takes the
  // title's counts. Rows do not move or vanish under the finger; the order settles on the next visit.
  function anchorSet(kind: string, id: number, state: AnchorChange) {
    const same = (t: { kind: string; id: number }) => t.kind === kind && t.id === id;
    for (const card of cards?.filter(same) ?? []) Object.assign(card, { anchors: state.anchors, anchored: state.anchored });
    for (const row of board?.filter(same) ?? []) {
      known.set(`${row.kind}:${row.id}`, { anchors: state.total, anchored: state.anchored });
      setCount(row, state.total);
      Object.assign(row, { recent: state.recent, anchored: state.anchored });
    }
  }

  // A board row's count follows the press at once: the last number the server gave, plus or minus the one
  // anchor being given or taken back (never a running sum, so quick presses cannot drift). A refusal calls
  // this again with the old state and the number goes back; the answer then sets the real counts.
  const known = new Map<string, { anchors: number; anchored: boolean }>();
  function preview(row: Rank, anchored: boolean) {
    const key = `${row.kind}:${row.id}`;
    let base = known.get(key);
    if (!base) known.set(key, (base = { anchors: row.anchors, anchored: row.anchored }));
    setCount(row, Math.max(0, base.anchors + (anchored === base.anchored ? 0 : anchored ? 1 : -1)));
    row.anchored = anchored;
  }

  // The tick: the row always holds the real number; this only remembers the one that just left and which
  // way it went, for a short roll drawn beside it (hidden from screen readers, none with reduced motion).
  let ticks = $state<Record<string, { was: number; up: boolean; n: number; live: boolean }>>({});
  function setCount(row: Rank, anchors: number) {
    if (anchors === row.anchors) return;
    const key = `${row.kind}:${row.id}`;
    ticks[key] = { was: row.anchors, up: anchors > row.anchors, n: (ticks[key]?.n ?? 0) + 1, live: true };
    row.anchors = anchors;
  }
  function tickDone(key: string, n: number) {
    if (ticks[key]?.n === n) ticks[key].live = false;
  }

  // Same choice as on the search page: only iPhone and iPad pick between Swiftfin, Jellyfin and the website.
  const appleTouch = isAppleTouch();
  let playTarget = $state<PlayTarget | null>(appleTouch ? getPlayTarget() : 'web');
  let choosingFor = $state<Pick<DeckCard, 'play_url' | 'app_url'> | null>(null);

  function chosen(target: PlayTarget | null) {
    const hit = choosingFor;
    choosingFor = null;
    if (!target || !hit) return;
    setPlayTarget(target);
    playTarget = target;
    const link = playLink(hit, target);
    if (!link) return;
    if (link.app) window.location.href = link.href;
    else window.open(link.href, '_blank', 'noopener');
  }

  // Rendered once per load; the clock for "3 h ago" is not live on purpose.
  const now = Date.now();
</script>

{#snippet pickedRow()}
  {#if picked.length > 0}
    <h3 class="picked-heading">Picked for you</h3>
    <div class="picked"><div class="picked-row" data-tv-first>
      {#each picked as hit, index (`${hit.kind}:${hit.tmdb_id}:${hit.tvdb_id}`)}
        {@const href = titlePath(hit.kind, hit.kind === 'movie' ? hit.tmdb_id : hit.tvdb_id) ?? ''}
        <div class="picked-card">
          <PosterCard
            title={hit.title}
            subtitle={[hit.year || '', hit.kind === 'series' ? 'TV' : 'Movie'].filter(Boolean).join(' · ')}
            image={hit.poster ?? ''}
            {href}
            {index}
            hero={{ year: hit.year, overview: hit.overview }}
          >
            {#snippet corner()}
              {#if hit.anchorable}
                <AnchorButton overlay kind={hit.kind} id={(hit.kind === 'movie' ? hit.tmdb_id : hit.tvdb_id)!} />
              {/if}
            {/snippet}
            {#if hit.play_url}
              <div class="play">
                <PlayButton {hit} target={playTarget} onchoose={() => (choosingFor = hit)} small short />
              </div>
            {/if}
          </PosterCard>
        </div>
      {/each}
    </div></div>
  {/if}
{/snippet}

{#snippet feedCard(card: DeckCard, index: number)}
  {@const href = titlePath(card.kind, card.id) ?? ''}
  <PosterCard
    title={card.title}
    subtitle={card.year ? String(card.year) : ''}
    image={card.poster ?? ''}
    {href}
    {index}
    hero={{ year: card.year, by: card.added_by }}
  >
    {#snippet corner()}
      <AnchorButton overlay kind={card.kind} id={card.id} anchors={card.anchors} anchored={card.anchored} onchange={(s) => anchorSet(card.kind, card.id, s)} />
    {/snippet}
    <p class="who">{addedLine(card, now)}</p>
    {#if card.play_url}
      <div class="play">
        <PlayButton hit={card} target={playTarget} onchoose={() => (choosingFor = card)} small short />
      </div>
    {/if}
  </PosterCard>
{/snippet}

<section aria-busy={tv && (pickedPending || (cards === null && !error) || (board === null && !boardError)) ? 'true' : undefined}>
  <h2 class="sr-only">Deck</h2>
  {#if tv}
    {#if TvHero && (cards === null || cards.length > 0 || picked.length > 0 || board?.length)}<TvHero />{/if}
    {@render pickedRow()}

    <h3 class="picked-heading">Top 10</h3>
    {#if boardError}
      <p class="empty" role="alert">{boardError} <button class="btn" onclick={() => boardAttempt++}>Retry</button></p>
    {:else if board === null}
      <div class="picked-row" aria-busy="true" aria-label="Loading the leaderboard">
        {#each [1, 2, 3, 4, 5] as n (n)}<div class="picked-card"><Skeleton poster /></div>{/each}
      </div>
    {:else if board.length === 0}
      <p class="empty">No anchors yet. Open a title and give it a gold anchor.</p>
    {:else}
      <div class="picked"><ol class="picked-row top">
        {#each board.slice(0, TOP) as row, i (`${row.kind}:${row.id}`)}
          <li class="ranked">
            <span class="numeral">{i + 1}</span>
            <div class="picked-card">
              <PosterCard
                title={row.title}
                subtitle={row.year ? String(row.year) : ''}
                image={row.poster ?? ''}
                href={titlePath(row.kind, row.id) ?? ''}
                index={i}
                hero={{ year: row.year, by: row.added_by }}
              >
                {#snippet corner()}
                  <span class="marks">
                    <AnchorButton overlay kind={row.kind} id={row.id} anchors={row.anchors} anchored={row.anchored} />
                    {#if row.recent > 0}<span class="recent on-cover">+{row.recent} this week</span>{/if}
                  </span>
                {/snippet}
              </PosterCard>
            </div>
          </li>
        {/each}
      </ol></div>
    {/if}

    <h3 class="picked-heading">New on the server</h3>
    {#if error}
      <p class="empty" role="alert">{error} <button class="btn" onclick={loadFeed}>Retry</button></p>
    {:else if cards === null}
      <div class="picked-row" aria-busy="true" aria-label="Loading the Deck">
        {#each [1, 2, 3, 4, 5] as n (n)}<div class="picked-card"><Skeleton poster /></div>{/each}
      </div>
    {:else if cards.length === 0}
      <p class="empty">Nothing new on the Deck yet. New titles show up here when they are ready to watch.</p>
    {:else}
      <div class="picked"><div class="picked-row">
        {#each cards as card, index (`${card.kind}:${card.id}`)}
          <div class="picked-card">{@render feedCard(card, index)}</div>
        {/each}
      </div></div>
    {/if}
  {:else}
  <div class="switch" role="group" aria-label="Deck view">
    <button class:on={view === 'feed'} aria-pressed={view === 'feed'} onclick={() => (view = 'feed')}>Feed</button>
    <button class:on={view === 'board'} aria-pressed={view === 'board'} onclick={() => (view = 'board')}>Leaderboard</button>
  </div>

  {#if view === 'feed'}
    {@render pickedRow()}
    {#if error}
      <p class="empty" role="alert">{error} <button class="btn" onclick={loadFeed}>Retry</button></p>
    {:else if cards === null}
      <div class="poster-grid" aria-busy="true" aria-label="Loading the Deck">
        {#each [1, 2, 3, 4] as n (n)}<Skeleton poster />{/each}
      </div>
    {:else if cards.length === 0}
      <p class="empty">Nothing new on the Deck yet. New titles show up here when they are ready to watch.</p>
    {:else}
      <div class="poster-grid">
        {#each cards as card, index (`${card.kind}:${card.id}`)}
          {@render feedCard(card, index)}
        {/each}
      </div>
    {/if}
  {:else}
    <h3 class="picked-heading">All-time top</h3>
    {#if boardError}
      <p class="empty" role="alert">{boardError}</p>
    {:else if board === null}
      <div aria-busy="true" aria-label="Loading the leaderboard">
        {#each [1, 2, 3] as n (n)}<Skeleton height="4.5rem" />{/each}
      </div>
    {:else if board.length === 0}
      <p class="empty">No anchors yet. Open a title and give it a gold anchor.</p>
    {:else}
      <ol class="board">
        {#each board as row, i (`${row.kind}:${row.id}`)}
          {@const key = `${row.kind}:${row.id}`}
          {@const tick = ticks[key]}
          <li>
            <span class="rank">{i + 1}</span>
            <span class="thumb">
              {#if row.poster}
                <img src={row.poster} alt="" loading="lazy" onerror={(e) => (e.currentTarget as HTMLImageElement).remove()} />
              {/if}
            </span>
            <span class="about">
              <!-- The link covers the whole row; the two buttons sit above it. -->
              <a class="row-link" href={titlePath(row.kind, row.id)}>
                {row.title} {#if row.year}<span class="year">({row.year})</span>{/if}
              </a>
              <span class="by">{row.added_by ? `Added by ${row.added_by}` : 'New on the server'}</span>
              <span class="score">
                <!-- The number is the data, always. The old one beside it is only drawn while it rolls away. -->
                <Icon name="anchor" size={14} /><span class="count" class:up={tick?.up === true} class:down={tick?.up === false}>
                  {#key tick?.n}
                    <span class="now">{row.anchors}</span>{#if tick?.live}<span class="was" aria-hidden="true" onanimationend={() => tickDone(key, tick.n)}>{tick.was}</span>{/if}
                  {/key}
                </span><span class="sr-only"> {anchorWords(row.anchors)}</span>
                {#if row.recent > 0}<span class="recent">+{row.recent} this week</span>{/if}
              </span>
            </span>
            <span class="act">
              <AnchorButton hideCount kind={row.kind} id={row.id} anchors={row.anchors} anchored={row.anchored} onpreview={(on) => preview(row, on)} onchange={(s) => anchorSet(row.kind, row.id, s)} />
            </span>
            {#if row.play_url}
              <span class="act play">
                <PlayButton hit={row} target={playTarget} onchoose={() => (choosingFor = row)} small short />
              </span>
            {/if}
          </li>
        {/each}
      </ol>
    {/if}
  {/if}
  {/if}
</section>

{#if choosingFor}
  <PlaySheet onclose={chosen} />
{/if}

<style>
  .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  .switch {
    display: flex;
    gap: 0.25rem;
    padding: 0.25rem;
    margin-bottom: 1rem;
    border-radius: 999px;
    background: var(--deep);
    box-shadow: inset 0 0 0 1px var(--line);
  }
  .switch button {
    flex: 1;
    border: 0;
    border-radius: 999px;
    background: transparent;
    color: var(--mist);
    font: inherit;
    font-weight: 700;
    cursor: pointer;
    white-space: nowrap;
  }
  .switch button.on { background: var(--shallow); color: var(--foam); }
  section { min-width: 0; }
  /* The anchor sits on the poster; who added it and Play get the card's full width. */
  .who { min-width: 0; margin: 0.2rem 0 0; color: var(--mist); font-size: 0.78rem; overflow-wrap: anywhere; }
  .play { margin-top: 0.3rem; }
  .play :global(.btn.small) { width: 100%; min-height: 44px; }
  .picked-heading { margin: 0 0 0.6rem; font-size: 1rem; }
  /* The row scrolls on its own; `contain: inline-size` keeps its many cards from widening the page. */
  .picked { min-width: 0; max-width: 100%; contain: inline-size; }
  .picked-row { display: flex; gap: 0.85rem; overflow-x: auto; overscroll-behavior-x: contain; padding-bottom: 0.5rem; margin-bottom: 1rem; scroll-snap-type: x proximity; }
  .picked-card { flex: 0 0 130px; width: 130px; min-width: 0; max-width: 130px; scroll-snap-align: start; }
  @media (min-width: 600px) {
    .picked-row { flex-wrap: wrap; overflow-x: visible; }
    .picked-card { flex-basis: 140px; width: 140px; max-width: 140px; }
  }
  /* TV's Top 10: a big rank numeral beside each poster. */
  .top { list-style: none; }
  /* Room for the focused poster's growth and ring, and the number stays above its glow. */
  .ranked { flex: none; display: flex; align-items: center; gap: 1.2rem; }
  .numeral { position: relative; z-index: 1; text-shadow: 0 1px 6px #02070d;min-width: 1.3em; text-align: right; font-size: 4.5rem; font-weight: 900; line-height: 1; color: var(--brass); }
  .ranked :global(.open) { scroll-margin-left: 7rem; }
  .board { list-style: none; margin: 0; padding: 0; }
  .board li {
    position: relative;
    display: flex;
    align-items: center;
    gap: 0.55rem;
    padding: 0.5rem 0;
    border-bottom: 1px solid var(--line);
  }
  .rank { flex: 0 0 1.5rem; text-align: center; color: var(--mist); font-weight: 800; }
  /* The size is reserved, so rows do not jump when a poster loads or fails. */
  .thumb { flex: 0 0 40px; height: 60px; border-radius: 6px; overflow: hidden; background: var(--shallow); }
  .thumb img { display: block; width: 100%; height: 100%; object-fit: cover; }
  .about { flex: 1; min-width: 0; display: flex; flex-direction: column; overflow-wrap: anywhere; }
  .row-link { color: var(--foam); font-weight: 700; font-size: 0.92rem; text-decoration: none; }
  .row-link::after { content: ''; position: absolute; inset: 0; }
  .row-link:focus-visible { outline: none; }
  .row-link:focus-visible::after { outline: 2px solid var(--sea-glass); outline-offset: -2px; }
  .year { color: var(--mist); font-weight: 500; }
  .by { color: var(--mist); font-size: 0.78rem; }
  .score { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem; color: var(--brass); font-size: 0.85rem; font-weight: 800; }
  .recent { margin-left: 0.25rem; padding: 0 0.4rem; border-radius: 999px; box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--sea-glass) 55%, transparent); color: var(--sea-glass); font-size: 0.72rem; font-weight: 700; white-space: nowrap; }
  /* TV: under the cover's anchor mark. */
  .marks { display: flex; flex-direction: column; align-items: flex-end; gap: 0.3rem; }
  .recent.on-cover { margin: 0; background: #02070de6; font-size: 1rem; line-height: 1.4; }
  /* The top three carry more weight, and first place the most: a larger brass numeral and a larger poster
     with a brass rim (the porthole's). From fourth place down nothing changes. Second and third keep the
     width of first place's poster, so the three titles start on one line. */
  .board li:nth-child(-n + 3) .rank { color: color-mix(in srgb, var(--brass) 72%, var(--mist)); font-size: 1.3rem; line-height: 1; }
  .board li:nth-child(-n + 3) .thumb {
    flex-basis: 44px;
    height: 66px;
    margin-inline: 2px;
    box-shadow: 0 0 0 1px color-mix(in srgb, var(--brass) 38%, transparent);
  }
  .board li:first-child { padding-block: 0.7rem; }
  .board li:first-child .rank { color: var(--brass); font-size: 1.8rem; font-weight: 900; }
  .board li:first-child .thumb {
    flex-basis: 48px;
    height: 72px;
    margin-inline: 0;
    box-shadow: 0 0 0 1.5px color-mix(in srgb, var(--brass) 62%, transparent), 0 0 20px color-mix(in srgb, var(--brass) 24%, transparent);
  }
  .board li:first-child .row-link { font-size: 1rem; }
  /* The count's tick. The window clips the roll top and bottom only, so a wider old number is not cut. */
  .count { position: relative; display: inline-block; overflow-x: visible; overflow-y: clip; font-variant-numeric: tabular-nums; }
  .was { position: absolute; top: 0; left: 0; opacity: 0; pointer-events: none; }
  @media (prefers-reduced-motion: no-preference) {
    /* Up: waits 140 ms for the anchor to touch down in its button (AnchorButton's drop), then rolls.
       Down (taken back, or refused): at once and shorter. */
    .count.up { --roll: 100%; --tick: var(--entry-time); --wait: 140ms; }
    .count.down { --roll: -100%; --tick: var(--state-time); --wait: 0ms; }
    .count:is(.up, .down) .now { animation: count-in var(--tick) var(--ease) var(--wait) backwards; }
    .count:is(.up, .down) .was { animation: count-out var(--tick) var(--ease) var(--wait) backwards; }
  }
  @keyframes count-in {
    from { opacity: 0; transform: translateY(var(--roll)); }
  }
  @keyframes count-out {
    from { opacity: 1; transform: none; }
    to { opacity: 0; transform: translateY(calc(var(--roll) * -1)); }
  }
  .act { position: relative; z-index: 1; flex: none; }
  .act.play { margin-top: 0; }
  .act.play :global(.btn.small) { width: auto; min-width: 3.6rem; }
  @media (min-width: 600px) {
    .board li { gap: 0.9rem; }
  }
</style>
