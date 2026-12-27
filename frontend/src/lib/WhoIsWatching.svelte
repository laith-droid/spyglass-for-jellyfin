<script lang="ts">
  // TV mode's way in: the accounts saved on this TV, Manage (remove one), and Add account, which shows a
  // Jellyfin Quick Connect code (or the password form). Only shown in TV mode, so sizes are for a TV.
  import {
    ApiError,
    getDeviceAccounts,
    pollQuickConnect,
    removeDeviceAccount,
    startQuickConnect,
    switchAccount,
    type DeviceAccount,
    type Me,
  } from './api';
  import Login from './Login.svelte';
  import Nightfall from './Nightfall.svelte';
  import Skeleton from './Skeleton.svelte';
  import Wordmark from './Wordmark.svelte';
  import { tvParts } from './tvSeam';

  // onPicked: a saved account was opened. onSignedIn: an account was added (a fresh sign-in).
  interface Props { onPicked: (me: Me) => void; onSignedIn: (me: Me) => void }
  let { onPicked, onSignedIn }: Props = $props();

  const POLL_MS = 2000;

  type Mode = 'pick' | 'manage' | 'add' | 'password';
  let mode = $state<Mode>('pick');
  let accounts = $state<DeviceAccount[] | null>(null);
  let loadError = $state('');
  let error = $state('');
  let status = $state('');
  let busy = $state<number | null>(null);
  // In Manage, the account whose Remove waits for a second press.
  let armed = $state<number | null>(null);
  let noPicture = $state<Record<number, boolean>>({});

  const message = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong.');

  async function load() {
    loadError = '';
    try {
      accounts = await getDeviceAccounts();
    } catch (e) {
      loadError = message(e);
    }
  }
  load();
  // The last account's Home starts loading while the choice is being made.
  const { tvData } = tvParts();
  tvData.preload();

  async function pick(a: DeviceAccount) {
    if (busy !== null) return;
    busy = a.user_id;
    error = '';
    try {
      onPicked(await switchAccount(a.user_id));
    } catch (e) {
      error = message(e);
      await load(); // one that can no longer sign in is gone now
      busy = null;
    }
  }

  async function remove(a: DeviceAccount) {
    if (busy !== null) return;
    error = '';
    status = '';
    if (armed !== a.user_id) {
      armed = a.user_id;
      return;
    }
    busy = a.user_id;
    try {
      await removeDeviceAccount(a.user_id);
      tvData.forget();
      status = `Removed ${a.name} from this TV.`;
      await load();
      if (!accounts?.length) mode = 'pick';
    } catch (e) {
      error = `Could not remove ${a.name}. ${message(e)}`;
    } finally {
      busy = null;
      armed = null;
    }
  }

  // Quick Connect. `run` changes whenever a code is abandoned, so late answers are ignored.
  let code = $state('');
  let codeError = $state('');
  let note = $state('');
  let run = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function stopCode() {
    run += 1;
    clearTimeout(timer);
  }

  async function newCode() {
    stopCode();
    const mine = run;
    code = codeError = note = '';
    try {
      const started = await startQuickConnect();
      if (mine !== run) return;
      code = started.code;
      wait(mine, started.pending);
    } catch (e) {
      if (mine === run) codeError = message(e);
    }
  }

  function wait(mine: number, pending: string) {
    timer = setTimeout(() => poll(mine, pending), POLL_MS);
  }

  async function poll(mine: number, pending: string) {
    // Nothing is asked while the page is hidden.
    if (document.visibilityState !== 'visible') return wait(mine, pending);
    try {
      const answer = await pollQuickConnect(pending);
      if (mine !== run) return;
      if (answer.me) return onSignedIn(answer.me);
      note = '';
      wait(mine, pending);
    } catch (e) {
      if (mine !== run) return;
      // A hiccup: the same code still works, so keep asking.
      if (e instanceof ApiError && (e.status === 0 || e.status === 502)) {
        note = e.message;
        wait(mine, pending);
      } else {
        code = '';
        codeError = message(e);
      }
    }
  }

  $effect(() => stopCode);

  // "New code" only appears with an error, and is the expected next press: put the remote on it.
  const focusOnMount = (node: HTMLElement) => node.focus();

  function open(next: Mode) {
    stopCode();
    mode = next;
    error = status = '';
    armed = null;
    if (next === 'add') newCode();
  }
</script>

{#if mode === 'password'}
  <Login {onSignedIn} onback={() => open('add')} />
{:else}
  <main class="watching">
    <Nightfall />
    <Wordmark size="large" />

    {#if mode === 'add'}
      <section class="step">
        <h1>Add account</h1>
        <p class="lead">On your phone, open Jellyfin → Settings → Quick Connect and enter this code.</p>
        {#if codeError}
          <p class="error" role="alert">{codeError}</p>
        {:else if code}
          <p class="code" aria-label={`Code ${code.split('').join(' ')}`}>{code}</p>
          <p class="hint" role="status">{note || 'Waiting for your phone…'}</p>
        {:else}
          <div class="code-loading" aria-busy="true" aria-label="Getting a code">
            <Skeleton height="6rem" />
          </div>
        {/if}
        <div class="actions">
          {#if codeError}
            <button class="btn primary" onclick={newCode} use:focusOnMount data-tv-first>New code</button>
          {/if}
          <button class="btn" onclick={() => open('password')}>Sign in with password</button>
          <button class="btn" onclick={() => open('pick')} data-tv-back>Back</button>
        </div>
      </section>
    {:else}
      <h1>{mode === 'manage' ? 'Manage accounts' : "Who's watching?"}</h1>
      {#if loadError}
        <p class="error" role="alert">{loadError}</p>
        <div class="actions"><button class="btn primary" onclick={load} data-tv-first>Retry</button></div>
      {:else if !accounts}
        <div class="tiles" aria-busy="true" aria-label="Loading">
          {#each [1, 2] as n (n)}
            <div class="tile"><Skeleton height="9rem" /></div>
          {/each}
        </div>
      {:else}
        <ul class="tiles">
          {#each accounts as a (a.user_id)}
            <li>
              <button
                class="tile"
                class:chosen={busy === a.user_id}
                class:armed={armed === a.user_id}
                onclick={() => (mode === 'manage' ? remove(a) : pick(a))}
              >
                <span class="face" aria-hidden="true">
                  <!-- The initial only for an account without a picture, so it never flashes before one. -->
                  {#if noPicture[a.user_id]}
                    {a.name.slice(0, 1).toUpperCase()}
                  {:else}
                    <img src={a.image_url} alt="" onerror={() => (noPicture[a.user_id] = true)} />
                  {/if}
                </span>
                <span class="person-name">{a.name}</span>
                {#if mode === 'manage'}
                  <span class="action">{armed === a.user_id ? 'Press again to remove' : 'Remove'}</span>
                {:else if busy === a.user_id}
                  <span class="action">Opening…</span>
                {/if}
              </button>
            </li>
          {/each}
          {#if mode === 'pick'}
            <li>
              <button class="tile" onclick={() => open('add')}>
                <span class="face plus" aria-hidden="true">+</span>
                <span class="person-name">Add account</span>
              </button>
            </li>
          {/if}
        </ul>
      {/if}
      {#if error}<p class="error" role="alert">{error}</p>{/if}
      {#if status}<p class="hint" role="status">{status}</p>{/if}
      {#if mode === 'manage'}
        <div class="actions"><button class="btn" onclick={() => open('pick')} data-tv-back>Done</button></div>
      {:else if accounts?.length}
        <div class="actions"><button class="btn" onclick={() => open('manage')}>Manage</button></div>
      {/if}
    {/if}
  </main>
{/if}

<style>
  .watching {
    position: relative;
    isolation: isolate;
    min-height: 100dvh;
    box-sizing: border-box;
    padding: 5vh 5vw;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 1.2rem;
    text-align: center;
  }
  h1 { margin: 0; font-size: 2rem; }
  .step { display: flex; flex-direction: column; align-items: center; gap: 1.2rem; }
  .lead { margin: 0; max-width: 30rem; font-size: 1.2rem; line-height: 1.45; text-wrap: balance; }
  .hint { margin: 0; color: var(--mist); }
  .code { margin: 0; font-size: 5rem; line-height: 1.2; font-weight: 800; letter-spacing: 0.25em; padding-left: 0.25em; font-variant-numeric: tabular-nums; }
  .code-loading { width: 20rem; }
  .error { margin: 0; padding: 0.6rem 1rem; border-radius: 10px; background: var(--coral-deep); color: #ffd9d4; }
  .actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 1rem; }
  .tiles { display: flex; flex-wrap: wrap; justify-content: center; gap: 2rem; margin: 0; padding: 0; list-style: none; }
  .tile {
    width: 11rem;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.6rem;
    padding: 0.8rem;
    font: inherit;
    color: var(--foam);
    background: none;
    border: 0;
    border-radius: 1.2rem;
    cursor: pointer;
  }
  .face {
    position: relative;
    width: 8rem;
    height: 8rem;
    display: grid;
    place-items: center;
    overflow: hidden;
    border-radius: 50%;
    background: var(--shallow);
    font-size: 3.2rem;
    font-weight: 800;
  }
  .face img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
  .plus { border: 2px dashed var(--rim-light); background: none; }
  .person-name { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 700; }
  .action { font-size: 1rem; color: var(--mist); }
  .armed .action { color: var(--coral); font-weight: 800; }
  .chosen .face { box-shadow: 0 0 0 4px var(--kelp); }
  @media (prefers-reduced-motion: no-preference) {
    .chosen .face { animation: chosen var(--entry-time) var(--ease); }
    .tiles, .step { animation: status-rise var(--entry-time) var(--ease) backwards; }
  }
  @keyframes chosen { 45% { transform: scale(1.08); } }
</style>
