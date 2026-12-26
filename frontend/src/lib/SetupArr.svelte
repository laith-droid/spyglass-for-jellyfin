<script lang="ts">
  // One step of the setup wizard: connect Radarr or Sonarr, then pick its folders and quality profiles.
  import { connectArr, type ArrChoice, type ArrFound } from './api';
  import { choiceProblem, suggestChoice, tidyUrl } from './setup.js';

  interface Props {
    kind: 'radarr' | 'sonarr';
    code: string;
    form: { url: string; key: string; found: ArrFound | null; choice: ArrChoice };
    onnext: () => void;
    onback: () => void;
  }
  let { kind, code, form = $bindable(), onnext, onback }: Props = $props();

  const name = $derived(kind === 'radarr' ? 'Radarr' : 'Sonarr');
  const things = $derived(kind === 'radarr' ? 'movies' : 'shows');
  let busy = $state(false);
  let error = $state('');
  let problem = $derived(form.found ? choiceProblem(form.choice) : '');
  // A closed select cuts off a long name on a phone, so the chosen one is written out under it.
  const longName = (id: number) => {
    const chosen = form.found?.profiles.find((p) => p.id === id)?.name ?? '';
    return chosen.length > 24 ? chosen : '';
  };

  async function connect(event?: SubmitEvent) {
    event?.preventDefault();
    if (busy) return;
    const url = tidyUrl(form.url);
    if (!url) {
      error = 'That address does not look right. Example: http://media-server:7878';
      return;
    }
    form.url = url;
    busy = true;
    error = '';
    try {
      const found = await connectArr(code, kind, url, form.key.trim());
      // Checking again (a folder was just added) keeps what is already chosen and still offered.
      const guess = suggestChoice(found);
      const folder = (now: string, or: string) => (found.root_folders.includes(now) ? now : or);
      const profile = (now: number, or: number) => (found.profiles.some((p) => p.id === now) ? now : or);
      form.choice = {
        guest_root: folder(form.choice.guest_root, guess.guest_root),
        main_root: folder(form.choice.main_root, guess.main_root),
        guest_profile: profile(form.choice.guest_profile, guess.guest_profile),
        main_profile: profile(form.choice.main_profile, guess.main_profile),
      };
      form.found = found;
    } catch (e) {
      form.found = null;
      error = e instanceof Error ? e.message : `Could not connect to ${name}.`;
    } finally {
      busy = false;
    }
  }
</script>

<form onsubmit={connect}>
  <label>{name} address
    <input bind:value={form.url} oninput={() => (form.found = null)} inputmode="url" autocapitalize="none" spellcheck="false" placeholder="http://media-server:{kind === 'radarr' ? 7878 : 8989}" required />
  </label>
  <label>API key
    <input type="password" bind:value={form.key} oninput={() => (form.found = null)} autocomplete="off" required />
    <small>In {name}: Settings, General, Security.</small>
  </label>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if !form.found}
    <div class="nav">
      <button class="btn" type="button" onclick={onback}>Back</button>
      <button class="btn primary" type="submit" disabled={busy || !form.url.trim() || !form.key.trim()}>{busy ? 'Connecting…' : 'Connect'}</button>
    </div>
  {/if}
</form>

{#if form.found}
  <p class="ok" role="status">Connected to {name} {form.found.version}</p>
  <form onsubmit={(e) => { e.preventDefault(); if (!problem) onnext(); }}>
    <label>Folder for guest {things}
      <select bind:value={form.choice.guest_root}>
        <option value="" disabled>Choose a folder</option>
        {#each form.found.root_folders as path (path)}<option value={path}>{path}</option>{/each}
      </select>
      <small>What guests request goes here, and only here can they remove things.</small>
    </label>
    <label>Folder for your main library
      <select bind:value={form.choice.main_root}>
        <option value="" disabled>Choose a folder</option>
        {#each form.found.root_folders as path (path)}<option value={path}>{path}</option>{/each}
      </select>
    </label>
    {#if form.found.root_folders.length < 2}
      <p class="note">Spyglass needs two root folders. Add a guest one in {name} (Settings, Media Management), then check again.</p>
      <button class="btn" type="button" onclick={() => connect()} disabled={busy}>{busy ? 'Checking…' : 'Check again'}</button>
    {/if}
    <div class="pair">
      <label>Guest quality
        <select bind:value={form.choice.guest_profile}>
          <option value={0} disabled>Choose</option>
          {#each form.found.profiles as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
        </select>
        {#if longName(form.choice.guest_profile)}<small class="full-name" aria-hidden="true">{longName(form.choice.guest_profile)}</small>{/if}
      </label>
      <label>Main quality
        <select bind:value={form.choice.main_profile}>
          <option value={0} disabled>Choose</option>
          {#each form.found.profiles as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
        </select>
        {#if longName(form.choice.main_profile)}<small class="full-name" aria-hidden="true">{longName(form.choice.main_profile)}</small>{/if}
      </label>
    </div>
    {#if problem}<p class="note" role="status">{problem}</p>{/if}
    <div class="nav">
      <button class="btn" type="button" onclick={onback}>Back</button>
      <button class="btn primary" type="submit" disabled={!!problem}>Next</button>
    </div>
  </form>
{/if}
