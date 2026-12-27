<script lang="ts">
  // The page for one movie or show, opened from a Spyglass poster (#/spyglass/<movie|series>/<id>).
  // A wide backdrop fading into the page, the poster and title over it, then the facts, the ratings, the
  // state with the main action, the description and, for shows, every season with its own action.
  // Anything the lookup does not know is left out. Spyglass owns the data and the sheets; this only shows.
  // TV mode has its own layout: one screen over the backdrop, a column of buttons on the left (Play first,
  // and the only place a TV gives a gold anchor) and a show's seasons on the right. It fades in
  // (tvEnter.js), and Back is the remote's.
  import { getSimilar, type SearchHit, type SeasonHit, type TitleDetails } from './api';
  import { titlePath } from './titlePage.js';
  import PosterCard from './PosterCard.svelte';
  import { enterPage } from '../tv/tvEnter.js';
  import { tvMode } from './tvSeam';
  import { formatGB } from './storageBar.js';
  import { hitWords } from './states';
  import { episodeWords, factsLine, ratingWords } from './titlePage.js';
  import type { PlayTarget } from './playTarget.js';
  import AnchorButton from './AnchorButton.svelte';
  import PlayButton from './PlayButton.svelte';
  import Icon from './Icon.svelte';
  import Skeleton from './Skeleton.svelte';

  interface Props {
    title: TitleDetails | null;
    loading: boolean;
    error: string;
    notFound: boolean;
    admin: boolean;
    blocked: string;
    playTarget: PlayTarget | null;
    onback: () => void;
    onretry: () => void;
    onchooseplay: (t: TitleDetails) => void;
    onrequestmovie: (t: TitleDetails) => void;
    onrequestseason: (t: TitleDetails, s: SeasonHit) => void;
    onask: (t: TitleDetails, s: SeasonHit) => void;
  }
  let {
    title,
    loading,
    error,
    notFound,
    admin,
    blocked,
    playTarget,
    onback,
    onretry,
    onchooseplay,
    onrequestmovie,
    onrequestseason,
    onask,
  }: Props = $props();

  // Images that fail to load are dropped rather than shown broken.
  let backdropOk = $state(true);
  let posterOk = $state(true);
  let heading = $state<HTMLHeadingElement>();

  // A new title gets its images back and moves focus to its name, so screen readers hear where they are.
  // A fresher answer for the same title (TV shows a saved one first) leaves the remote where it is.
  let focusedFor = '';
  $effect(() => {
    if (!title) {
      focusedFor = '';
      return;
    }
    backdropOk = true;
    posterOk = true;
    const key = `${title.kind}:${title.tmdb_id}:${title.tvdb_id}`;
    if (!heading || key === focusedFor) return;
    focusedFor = key;
    heading.focus({ preventScroll: true });
  });

  const anchorIdOf = (t: TitleDetails) => (t.kind === 'movie' ? t.tmdb_id : t.tvdb_id);

  let facts = $derived(title ? factsLine(title) : []);
  let ratings = $derived(title ? ratingWords(title.ratings) : []);
  let words = $derived(title ? hitWords(title.state) : null);

  const seasonWords: Record<SeasonHit['state'], string> = {
    play: 'On the server',
    added: 'Requested, on its way',
    request: '',
  };
  const size = (s: SeasonHit) => `${s.guessed ? 'about ' : ''}${formatGB(s.estimate ?? 0)}`;

  const tv = tvMode();
  let seasonList = $state<HTMLUListElement>();
  const waiting = (s: SeasonHit) => !!s.main_library && !!s.asked && !admin;
  let requestable = $derived((title?.seasons ?? []).some((s) => s.state === 'request' && !waiting(s)));
  // A season with no button to press is focusable itself, so the remote can walk (and scroll) the whole list.
  const bare = (s: SeasonHit) =>
    s.state !== 'request' || waiting(s) || title?.tvdb_id == null || (!s.main_library && !!blocked);
  // TV: "More like this", titles on the server like this one. Only a title on the server has any; the row
  // stays out of the page until it has something, so nothing jumps and an empty answer shows nothing.
  let similar = $state<SearchHit[]>([]);
  $effect(() => {
    similar = [];
    const id = title && title.state === 'play' ? anchorIdOf(title) : null;
    if (!tv || !title || !id) return;
    const controller = new AbortController();
    getSimilar(title.kind, id, controller.signal)
      .then((hits) => (similar = hits))
      .catch(() => {});
    return () => controller.abort();
  });
  const similarHref = (h: SearchHit) => titlePath(h.kind, h.kind === 'movie' ? h.tmdb_id : h.tvdb_id) ?? '';
  const similarBadge = (h: SearchHit) => {
    const words = h.state === 'added' ? hitWords(h.state) : null;
    return words ? { icon: 'clock' as const, tone: words.tone, label: words.caption } : null;
  };
  const toSeasons = () =>
    (seasonList?.querySelector<HTMLElement>('button:not(:disabled)') ?? seasonList?.querySelector('li'))?.focus();
</script>

{#snippet seasonName(s: SeasonHit)}
  {@const episodes = episodeWords(s)}
  <span class="season-name">
    <strong>Season {s.number}</strong>
    {#if episodes}<span class="episodes">{episodes}</span>{/if}
  </span>
{/snippet}

{#snippet seasonAction(s: SeasonHit)}
  <span class="season-action">
    {#if s.state === 'request' && s.main_library && s.asked && !admin}
      <span class="caption">Asked, waiting for an admin</span>
    {:else if s.state === 'request' && s.main_library}
      <button
        class="btn request"
        onclick={() => onask(title!, s)}
        disabled={title!.tvdb_id == null}
        aria-label={admin ? `Add Season ${s.number} to the main library, ${size(s)}` : `Ask for Season ${s.number}`}
      >
        {admin ? `Add to library · ${size(s)}` : 'Ask for this season'}
      </button>
    {:else if s.state === 'request'}
      <button
        class="btn request"
        onclick={() => onrequestseason(title!, s)}
        disabled={!!blocked || title!.tvdb_id == null}
        title={blocked || undefined}
        aria-label={`Request Season ${s.number}, ${size(s)}`}
      >
        Request · {size(s)}
      </button>
    {:else}
      <span class="tagline {s.state === 'play' ? 'aboard' : 'charted'}">{s.state === 'play' ? 'Aboard' : 'Charted'}</span>
      <span class="caption">{seasonWords[s.state]}</span>
    {/if}
  </span>
{/snippet}

{#snippet missing()}
  {#if notFound}
    <p class="empty" role="alert">This title could not be found. It may have been removed from the movie and show databases.</p>
  {:else if error}
    <p class="empty" role="alert">{error} <button class="btn" onclick={onretry}>Retry</button></p>
  {:else if loading}
    <div class="loading" aria-busy="true" aria-label="Loading the title">
      <Skeleton height="12rem" />
      <Skeleton height="1.4rem" />
      <Skeleton height="4rem" />
    </div>
  {/if}
{/snippet}

{#if tv}
<!-- Only a title on the server can get the similar row, so it takes the side layout from the start and nothing
     moves when the row arrives. -->
<article class="tv-title" class:side={title?.state === 'play'} class:with-similar={similar.length > 0} use:enterPage>
  {#if title}
    {#if title.backdrop && backdropOk}
      <img class="tv-backdrop" src={title.backdrop} alt="" onerror={() => (backdropOk = false)} />
    {/if}
    <div class="tv-main">
      <div class="tv-info">
        <h2 class:long={title.title.length > 24} tabindex="-1" bind:this={heading}>{title.title}</h2>
        {#if facts.length}
          <p class="facts">
            {#each facts as f, i (i)}<span>{f}</span>{/each}
          </p>
        {/if}
        {#if ratings.length}
          <ul class="ratings" aria-label="Ratings">
            {#each ratings as r (r.name)}
              <li aria-label={r.label}><span class="source">{r.short}</span> <strong>{r.value}</strong></li>
            {/each}
          </ul>
        {/if}
        {#if title.added_by}<p class="by">Added by {title.added_by}</p>{/if}
        {#if title.overview}<p class="tv-overview">{title.overview}</p>{/if}
      </div>
      <div class="tv-actions" data-tv-first data-tv-pane="column">
        {#if title.state === 'play' && title.play_url}
          <PlayButton hit={title} target={playTarget} onchoose={() => onchooseplay(title!)} />
        {:else if title.state === 'added'}
          <span class="requested" role="status"><Icon name="clock" size={24} /> Requested</span>
        {/if}
        {#if title.kind === 'movie' && title.state === 'request'}
          <button class="btn request" onclick={() => onrequestmovie(title!)} disabled={!!blocked}>
            Request · {formatGB(title.estimate ?? 0)}
          </button>
        {:else if title.kind === 'series' && requestable}
          <button class="btn request" onclick={toSeasons}>Seasons</button>
        {/if}
        {#if title.anchorable && anchorIdOf(title)}
          {#key `${title.kind}:${anchorIdOf(title)}`}<AnchorButton kind={title.kind} id={anchorIdOf(title)!} text="Gold anchor" />{/key}
        {/if}
        {#if title.trailer_url}
          <a class="btn trailer" href={title.trailer_url} target="_blank" rel="noopener noreferrer">Watch trailer</a>
        {/if}
      </div>
      {#if blocked && (title.kind === 'movie' ? title.state === 'request' : requestable)}<p class="note">{blocked}</p>{/if}
    </div>
    {#if title.kind === 'series' && title.seasons.length}
      <ul class="tv-seasons" aria-label="Seasons" data-tv-pane="list" bind:this={seasonList}>
        {#each title.seasons as s (s.number)}
          <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
          <li tabindex={bare(s) ? 0 : undefined}>
            {@render seasonName(s)}
            {@render seasonAction(s)}
          </li>
        {/each}
      </ul>
    {/if}
    {#if similar.length}
      <section class="tv-similar" aria-label="More like this">
        <h3>More like this</h3>
        <div class="similar-row" data-tv-pane="row">
          {#each similar as hit, index (`${hit.kind}:${hit.tmdb_id}:${hit.tvdb_id}`)}
            {@const href = similarHref(hit)}
            <div class="similar-card">
              <PosterCard
                title={hit.title}
                subtitle={[hit.year || '', hit.kind === 'series' ? 'TV' : 'Movie'].filter(Boolean).join(' · ')}
                image={hit.poster ?? ''}
                badge={similarBadge(hit)}
                {href}
                {index}
              >
                {#snippet corner()}
                  {#if hit.anchorable}
                    <AnchorButton overlay kind={hit.kind} id={(hit.kind === 'movie' ? hit.tmdb_id : hit.tvdb_id)!} />
                  {/if}
                {/snippet}
              </PosterCard>
            </div>
          {/each}
        </div>
      </section>
    {/if}
  {:else}
    <div class="tv-main">{@render missing()}</div>
  {/if}
</article>
{:else}
<article class="title-page">
  <button class="btn back" data-tv-back onclick={onback}>
    <span aria-hidden="true">←</span> Back
  </button>

  {#if title}
    <header class="hero" class:has-backdrop={title.backdrop && backdropOk}>
      {#if title.backdrop && backdropOk}
        <img class="backdrop" src={title.backdrop} alt="" onerror={() => (backdropOk = false)} />
      {/if}
      <div class="hero-row">
        <div class="poster-wrap">
          {#if title.poster && posterOk}
            <img class="poster" src={title.poster} alt="" onerror={() => (posterOk = false)} />
          {:else}
            <!-- No poster (or it failed to load): an empty frame keeps the anchor reachable. -->
            <div class="poster" aria-hidden="true"></div>
          {/if}
          {#if title.anchorable && anchorIdOf(title)}
            <!-- The Deck's gold anchor, for titles on the server, a show with any season there. -->
            <div class="poster-corner">
              {#key `${title.kind}:${anchorIdOf(title)}`}<AnchorButton overlay kind={title.kind} id={anchorIdOf(title)!} />{/key}
            </div>
          {/if}
        </div>
        <div class="heading">
          <h2 tabindex="-1" bind:this={heading}>{title.title}</h2>
          {#if facts.length}
            <p class="facts">
              {#each facts as f, i (i)}<span>{f}</span>{/each}
            </p>
          {/if}
          {#if ratings.length}
            <ul class="ratings" aria-label="Ratings">
              {#each ratings as r (r.name)}
                <li aria-label={r.label}><span class="source">{r.short}</span> <strong>{r.value}</strong></li>
              {/each}
            </ul>
          {/if}
          {#if words}
            <p class="state"><span class="tagline {words.tone}">{words.tagline}</span> · {words.caption}</p>
          {/if}
          <div class="main-action" data-tv-first>
            {#if title.state === 'play' && title.play_url}
              <PlayButton hit={title} target={playTarget} onchoose={() => onchooseplay(title!)} />
            {:else if title.kind === 'movie' && title.state === 'added'}
              <!-- Asked for, not downloaded yet (or only a Coming Soon stand-in): nothing to play. -->
              <span class="requested" role="status"><Icon name="clock" size={16} /> Requested</span>
            {:else if title.kind === 'movie' && title.state === 'request'}
              <button class="btn request" onclick={() => onrequestmovie(title!)} disabled={!!blocked} title={blocked || undefined}>
                Request · {formatGB(title.estimate ?? 0)}
              </button>
            {:else if title.kind === 'series' && title.state === 'request'}
              <span class="pick">Pick a season below.</span>
            {/if}
            {#if title.kind === 'movie' && title.trailer_url}
              <a class="btn trailer" href={title.trailer_url} target="_blank" rel="noopener noreferrer">Watch trailer</a>
            {/if}
          </div>
          {#if blocked && title.kind === 'movie' && title.state === 'request'}<p class="note">{blocked}</p>{/if}
        </div>
      </div>
    </header>

    {#if title.overview}
      <p class="overview">{title.overview}</p>
    {/if}

    {#if title.kind === 'series' && title.seasons.length}
      <h3>Seasons</h3>
      <ul class="seasons" data-tv-first>
        {#each title.seasons as s (s.number)}
          <li>
            {@render seasonName(s)}
            {@render seasonAction(s)}
          </li>
        {/each}
      </ul>
    {/if}
  {:else}
    {@render missing()}
  {/if}
</article>
{/if}

<style>
  .title-page { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
  .back { align-self: flex-start; font-size: 0.85rem; padding: 0.35rem 0.85rem; }
  /* The backdrop runs edge to edge on a phone (cancelling main's side padding) and fades into the page. */
  /* It stays bright and fades into the page at the bottom; the poster overlaps its lower edge so the main
     action sits above the fold. Without a backdrop, a soft gradient from the theme stands in. */
  .hero {
    position: relative;
    margin: 0 -1rem;
    padding: 1rem 1rem 0;
    background: radial-gradient(ellipse at 20% 0%, #27587777, transparent 73%), linear-gradient(180deg, var(--shallow), transparent 11rem);
  }
  .hero.has-backdrop { background: none; padding-top: clamp(5.5rem, 30vw, 12rem); }
  .backdrop {
    position: absolute;
    inset: 0 0 auto 0;
    width: 100%;
    height: clamp(10rem, 52vw, 22rem);
    object-fit: cover;
    -webkit-mask-image: linear-gradient(to bottom, #000 55%, transparent);
    mask-image: linear-gradient(to bottom, #000 55%, transparent);
  }
  /* Only a light scrim, so the picture stays bright. */
  .hero.has-backdrop::before {
    content: '';
    position: absolute;
    inset: 0 0 auto 0;
    height: clamp(10rem, 52vw, 22rem);
    background: linear-gradient(to bottom, transparent 36%, #0a1626d9 70%, transparent);
    z-index: 1;
    pointer-events: none;
  }
  .hero.has-backdrop .hero-row { z-index: 1; }
  .has-backdrop .facts { color: #cadae8; text-shadow: 0 1px 6px #02070d; }
  .has-backdrop .heading { text-shadow: 0 1px 4px #02070d; }
  .has-backdrop .heading :global(.btn) { text-shadow: none;
  }
  .hero-row { position: relative; display: flex; align-items: flex-start; gap: 0.9rem; min-width: 0; }
  .poster-wrap { position: relative; flex: none; width: clamp(6.5rem, 30vw, 10rem); }
  .poster-corner { position: absolute; top: 2px; right: 2px; }
  .poster {
    display: block;
    width: 100%;
    aspect-ratio: 2 / 3;
    object-fit: cover;
    border-radius: var(--card-radius);
    box-shadow: 0 10px 28px #02070dcc, inset 0 0 0 1px var(--line);
    background: var(--deep);
  }
  .heading { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 0.4rem; padding-top: 0.2rem; }
  h2 {
    margin: 0;
    font-size: clamp(1.3rem, 5vw, 2rem);
    line-height: 1.15;
    overflow-wrap: anywhere;
    text-shadow: 0 2px 12px #02070d;
  }
  h2:focus { outline: none; }
  .facts { margin: 0; display: flex; flex-wrap: wrap; gap: 0.15rem 0; color: var(--mist); font-size: 0.85rem; }
  /* The dot trails each item so a wrapped row never starts with one. */
  .facts span:not(:last-child)::after { content: '·'; margin: 0 0.4rem; }
  /* One compact line ("IMDb 8.0 · RT 83% · Metacritic 74"); wraps only on very narrow screens. */
  .ratings { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 0.1rem 0; font-size: 0.82rem; }
  .ratings li:not(:last-child)::after { content: '·'; margin: 0 0.4rem; color: var(--mist); }
  .source { color: #b5cadd; }
  .ratings strong { color: #ffda84; font-variant-numeric: tabular-nums; }
  .ratings { margin-block: .1rem; }
  .heading .main-action { margin-top: .3rem; }
  .heading .request:not(:disabled) { color: #081929; font-weight: 800; background: var(--daybreak); border-color: transparent; box-shadow: 0 3px 18px #00afff30; }
  .state { margin: 0; font-size: 0.85rem; }
  .state .tagline { font-size: 0.7rem; }
  .main-action { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 0.6rem; }
  .main-action :global(.btn) { min-width: 8rem; }
  .pick { color: var(--mist); font-size: 0.85rem; }
  .note { margin: 0; color: var(--mist); font-size: 0.85rem; }
  .request { border-color: var(--jelly-blue); }
  .requested {
    display: inline-flex; align-items: center; justify-content: center; gap: 0.4rem; min-height: 44px; padding: 0 1rem;
    color: var(--brass); background: transparent; border: 1px solid #f2c14e80; border-radius: 10px;
    font-weight: 700; cursor: default;
  }
  .request:disabled { color: var(--mist); border-color: var(--line); opacity: 0.7; }
  .trailer { text-decoration: none; text-align: center; }
  .overview { margin: 0; line-height: 1.55; white-space: pre-line; overflow-wrap: anywhere; max-width: 65ch; }
  h3 { margin: 0.5rem 0 0; font-size: 1.05rem; }
  .seasons { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.5rem; }
  .seasons li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.4rem 0.8rem;
    padding: 0.65rem 0.8rem;
    border: 1px solid var(--line);
    border-radius: var(--card-radius);
    background: var(--panel);
    box-shadow: var(--panel-shadow);
  }
  .season-name { display: flex; flex-direction: column; min-width: 0; }
  .episodes, .caption { color: var(--mist); font-size: 0.85rem; }
  .season-action { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; }
  .season-action .btn { font-size: 0.85rem; padding: 0.35rem 0.8rem; white-space: normal; text-align: center; }
  .loading { display: flex; flex-direction: column; gap: 0.75rem; }
  .empty .btn { margin-left: 0.5rem; padding: 0.2rem 0.7rem; font-size: 0.85rem; }
  @media (min-width: 720px) {
    .hero { margin: 0; padding: 1rem 1.25rem 0; border-radius: var(--sheet-radius); overflow: hidden; }
    .hero.has-backdrop { padding-top: 12rem; }
    .backdrop, .hero.has-backdrop::before { height: 22rem; }
  }
  @media (prefers-reduced-motion: no-preference) {
    .backdrop { animation: fade-in var(--panel-time) var(--ease); }
    .poster { animation: frame-poster var(--panel-time) var(--ease); }
    .heading { animation: status-rise var(--entry-time) var(--ease) var(--stagger) backwards; }
  }
  @keyframes frame-poster {
    from { opacity: .4; transform: translateY(6px) scale(.97); }
  }

  /* TV mode: one screen, under the rail (z-index 3). Nothing here scrolls but the season list. */
  .tv-title {
    position: fixed;
    inset: 0;
    z-index: 1;
    box-sizing: border-box;
    display: flex;
    gap: 3vw;
    /* Never a scroller (`hidden` would still be one): the heading stays where it starts. */
    overflow: clip;
    padding: var(--safe-y) var(--safe-x) var(--safe-y) calc(var(--rail) + 1.4rem);
    background: var(--abyss);
  }
  .tv-backdrop { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
  /* Darkest where the words and the buttons are. */
  .tv-title::after {
    content: '';
    position: absolute;
    inset: 0;
    background: linear-gradient(to right, var(--abyss) 12%, #0a1626cc 55%, #0a162666);
  }
  /* With More like this, the top part leaves room for the row along the bottom. */
  .tv-title.with-similar { padding-bottom: calc(var(--safe-y) + 36vh); }
  .tv-similar {
    position: absolute;
    z-index: 1;
    left: calc(var(--rail) + 1.4rem);
    right: var(--safe-x);
    bottom: var(--safe-y);
    min-width: 0;
  }
  .tv-similar h3 { margin: 0; font-size: 1.3rem; }
  /* Its own scroller; the room around it is for the focused poster's lift and glow. */
  .similar-row {
    display: flex;
    gap: 1.4rem;
    min-width: 0;
    padding: 0.8rem 1rem;
    margin: 0 -1rem;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .similar-card { flex: 0 0 9vw; width: 9vw; min-width: 0; }
  .tv-main { position: relative; z-index: 1; flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 0.5rem; text-shadow: 0 1px 6px #02070d; }
  /* At most two lines, smaller for a long name; the block grows downwards from the top. */
  .tv-main h2 {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    flex: none;
    overflow: hidden;
    font-size: 2.4rem;
    line-height: 1.2;
  }
  .tv-main h2.long { font-size: 1.8rem; }
  .tv-info { display: flex; flex-direction: column; gap: 0.5rem; min-width: 0; }
  .tv-main .facts, .by { color: #cadae8; }
  .by { margin: 0; }
  .tv-overview {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 3;
    overflow: hidden;
    flex: none;
    max-width: 34rem;
    margin: 0;
    line-height: 1.45;
  }
  .tv-actions { display: flex; flex-direction: column; gap: 0.7rem; width: 17rem; margin-top: 1.2rem; text-shadow: none; }
  .tv-actions :global(.btn), .tv-actions :global(.anchor), .tv-actions .requested {
    display: flex;
    align-items: center;
    justify-content: center;
    box-sizing: border-box;
    min-height: 3rem;
    border-radius: 10px;
    font-weight: 800;
    text-decoration: none;
  }
  .tv-actions :global(.anchor:not(.gold)), .tv-actions .trailer { background: #02070dbf; }
  .tv-actions .request:not(:disabled) { color: #081929; background: var(--daybreak); border-color: transparent; }
  /* A title on the server: the buttons stand beside the words, not under them, so all of them stay above
     More like this. */
  .side .tv-main { display: grid; grid-template-columns: minmax(0, 1fr) 14rem; grid-template-rows: auto 1fr; column-gap: 2rem; }
  .side .tv-actions { grid-column: 2; grid-row: 1 / span 2; align-self: start; width: auto; margin-top: 0; }
  .tv-seasons {
    position: relative;
    z-index: 1;
    flex: 0 0 38%;
    display: flex;
    flex-direction: column;
    gap: 0.8rem;
    min-height: 0;
    margin: 0;
    /* Room for the focus ring and glow, which a scroller would cut off. */
    padding: 1rem;
    overflow-y: auto;
    list-style: none;
    scrollbar-width: none;
  }
  .tv-seasons li {
    flex: none;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.4rem 0.8rem;
    min-height: 3rem;
    padding: 0.7rem 1rem;
    border: 1px solid var(--line);
    border-radius: var(--card-radius);
    background: #0a1626e6;
  }
  .tv-seasons .season-action .btn { min-height: 2.6rem; }
  /* What just became Requested says so with a small pop. */
  @media (prefers-reduced-motion: no-preference) {
    .tv-actions .requested, .tv-seasons .tagline.charted { animation: confirm var(--entry-time) var(--ease); }
  }
  @keyframes confirm {
    from { transform: scale(0.85); opacity: 0.4; }
    60% { transform: scale(1.08); opacity: 1; }
  }
</style>
