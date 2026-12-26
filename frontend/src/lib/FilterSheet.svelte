<script lang="ts">
  // The search filters: one "Filters" button under the search box (with a count of what is set) that opens
  // a compact panel, closed by default. Changes apply at once; "Clear" turns them all off. Targets are 44 px.
  import { NO_FILTERS, activeCount, type Filters } from './filters.js';
  import { closeSheet, showSheet } from './sheet';
  import { tvMode } from './tvSeam';

  interface Props { filters: Filters }
  let { filters = $bindable() }: Props = $props();

  // TV mode opens the same fields as a sheet: focus stays inside it and Back closes it.
  const tv = tvMode();
  let dialog = $state<HTMLDialogElement | null>(null);
  let open = $state(false);
  $effect(() => {
    if (tv && open && dialog) return showSheet(dialog);
  });
  let count = $derived(activeCount(filters));

  const TYPES = [
    ['both', 'Both'],
    ['movie', 'Movies'],
    ['tv', 'Shows'],
    ['person', 'Actors'],
  ] as const;
  const AVAILABILITY = [
    ['all', 'All'],
    ['server', 'On the server'],
    ['request', 'Can request'],
  ] as const;
  // The server knows these keys (app.discover.GENRES).
  const GENRES: [string, string][] = [
    ['action', 'Action'],
    ['adventure', 'Adventure'],
    ['animation', 'Animation'],
    ['comedy', 'Comedy'],
    ['crime', 'Crime'],
    ['documentary', 'Documentary'],
    ['drama', 'Drama'],
    ['family', 'Family'],
    ['fantasy', 'Fantasy'],
    ['history', 'History'],
    ['horror', 'Horror'],
    ['music', 'Music'],
    ['mystery', 'Mystery'],
    ['romance', 'Romance'],
    ['scifi', 'Sci-fi'],
    ['thriller', 'Thriller'],
    ['war', 'War'],
    ['western', 'Western'],
  ];
  const RATINGS = ['5', '6', '7', '8'];
  const RUNTIMES: [Filters['runtime'], string][] = [
    ['', 'Any length'],
    ['short', 'Under 90 min'],
    ['medium', '90 to 120 min'],
    ['long', 'Over 2 hours'],
  ];
  const LANGUAGES: [string, string][] = [
    ['', 'Any language'],
    ['en', 'English'],
    ['es', 'Spanish'],
    ['fr', 'French'],
    ['de', 'German'],
    ['it', 'Italian'],
    ['ja', 'Japanese'],
    ['ko', 'Korean'],
    ['hi', 'Hindi'],
    ['ar', 'Arabic'],
    ['tr', 'Turkish'],
  ];
</script>

<div class="filters">
  <button
    type="button"
    class="toggle"
    class:on={count > 0}
    aria-expanded={open}
    aria-controls="filter-panel"
    data-tv-back={open ? '' : undefined}
    onclick={() => (open = !open)}
  >
    Filters{#if count > 0}<span class="count" aria-label={`${count} set`}>{count}</span>{/if}
  </button>
  {#if count > 0}
    <button type="button" class="clear" onclick={() => (filters = { ...NO_FILTERS })}>Clear</button>
  {/if}
</div>

{#snippet fields()}
  <div class="panel" id="filter-panel" role="group" aria-label="Search filters">
    <div class="field">
      <span class="label">Show me</span>
      <div class="seg" role="radiogroup" aria-label="Type">
        {#each TYPES as [value, label] (value)}
          <button type="button" role="radio" aria-checked={filters.type === value} class:picked={filters.type === value} onclick={() => (filters.type = value)}>{label}</button>
        {/each}
      </div>
    </div>
    <div class="field">
      <span class="label">Where</span>
      <div class="seg" role="radiogroup" aria-label="On the server or can request">
        {#each AVAILABILITY as [value, label] (value)}
          <button type="button" role="radio" aria-checked={filters.availability === value} class:picked={filters.availability === value} onclick={() => (filters.availability = value)}>{label}</button>
        {/each}
      </div>
    </div>
    <div class="grid">
      <label class="field">
        <span class="label">Genre</span>
        <select bind:value={filters.genre}>
          <option value="">Any genre</option>
          {#each GENRES as [value, label] (value)}<option {value}>{label}</option>{/each}
        </select>
      </label>
      <label class="field">
        <span class="label">Rating</span>
        <select bind:value={filters.minRating}>
          <option value="">Any rating</option>
          {#each RATINGS as r (r)}<option value={r}>{r}+ out of 10</option>{/each}
        </select>
      </label>
      <label class="field">
        <span class="label">Length</span>
        <select bind:value={filters.runtime}>
          {#each RUNTIMES as [value, label] (value)}<option {value}>{label}</option>{/each}
        </select>
      </label>
      <label class="field">
        <span class="label">Language</span>
        <select bind:value={filters.language}>
          {#each LANGUAGES as [value, label] (value)}<option {value}>{label}</option>{/each}
        </select>
      </label>
      <label class="field">
        <span class="label">From year</span>
        <input type="number" inputmode="numeric" min="1900" max="2100" placeholder="1990" bind:value={filters.yearFrom} />
      </label>
      <label class="field">
        <span class="label">To year</span>
        <input type="number" inputmode="numeric" min="1900" max="2100" placeholder="2000" bind:value={filters.yearTo} />
      </label>
    </div>
  </div>
{/snippet}

{#if open && tv}
  <dialog class="sheet motion filter-sheet" bind:this={dialog} onclose={() => (open = false)} aria-labelledby="filter-title">
    <h3 id="filter-title">Filters</h3>
    {@render fields()}
    <div class="buttons">
      <button type="button" class="btn" onclick={() => (filters = { ...NO_FILTERS })} disabled={count === 0}>Clear</button>
      <button type="button" class="btn primary" onclick={() => dialog && closeSheet(dialog)}>Done</button>
    </div>
  </dialog>
{:else if open}
  {@render fields()}
{/if}

<style>
  .filter-sheet .panel { margin: 0 0 1rem; padding: 0; background: none; border: 0; box-shadow: none; }
  .filters { display: flex; align-items: center; gap: 0.6rem; margin: -0.5rem 0 1rem; }
  .toggle, .clear {
    display: inline-flex; align-items: center; gap: 0.45rem; min-height: 44px; padding: 0 1rem;
    border: 1px solid var(--rim-light); border-radius: 999px; background: var(--panel); color: var(--foam);
    font: inherit; font-weight: 700; cursor: pointer;
  }
  .toggle.on { border-color: var(--sea-glass); color: var(--sea-glass); }
  .toggle[aria-expanded='true'] { background: #0b2c43; }
  .clear { background: none; border-color: transparent; color: var(--mist); text-decoration: underline; }
  .count { display: inline-grid; place-items: center; min-width: 1.4rem; height: 1.4rem; border-radius: 999px; background: var(--sea-glass); color: #04202d; font-size: 0.8rem; }
  .panel { display: grid; gap: 0.9rem; margin: 0 0 1.25rem; padding: 1rem; background: var(--panel); border: 1px solid var(--rim-light); border-radius: 16px; box-shadow: var(--panel-shadow); }
  .field { display: grid; gap: 0.3rem; min-width: 0; }
  .label { font-size: 0.78rem; font-weight: 700; color: var(--mist); text-transform: uppercase; letter-spacing: 0.04em; }
  .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.75rem; }
  @media (min-width: 640px) { .grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
  select, input[type='number'] { min-height: 44px; width: 100%; box-sizing: border-box; }
  .seg { display: flex; gap: 0.4rem; flex-wrap: wrap; }
  .seg button {
    flex: 1 1 auto; min-height: 44px; padding: 0 0.9rem; border: 1px solid var(--rim-light); border-radius: 12px;
    background: none; color: var(--foam); font: inherit; cursor: pointer;
  }
  .seg button.picked { background: #0b2c43; border-color: var(--sea-glass); color: var(--sea-glass); font-weight: 700; }
  @media (prefers-reduced-motion: no-preference) {
    .panel { animation: unfurl 0.22s var(--ease, ease-out); transform-origin: top; }
  }
  @keyframes unfurl { from { opacity: 0; transform: translateY(-6px) scaleY(0.96); } }
</style>
