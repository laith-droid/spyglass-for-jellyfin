<script lang="ts">
  import { login, type Me } from './api';
  import Wordmark from './Wordmark.svelte';
  import Nightfall from './Nightfall.svelte';
  import Icon from './Icon.svelte';
  import { tvMode } from './tvSeam';

  // onback: TV mode reaches this form from "Add account".
  interface Props { onSignedIn: (me: Me) => void; onback?: () => void }
  let { onSignedIn, onback }: Props = $props();

  let username = $state('');
  let password = $state('');
  let busy = $state(false);
  let error = $state('');

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    if (busy) return;
    busy = true;
    error = '';
    try {
      onSignedIn(await login(username.trim(), password, tvMode()));
    } catch (e) {
      error = e instanceof Error ? e.message : 'Sign-in failed.';
      password = '';
    } finally {
      busy = false;
    }
  }
</script>

<main class="login">
  <Nightfall />
  <div class="panel">
    <Wordmark size="large" />
    <p class="welcome">Welcome aboard</p>
    <p class="hint">Sign in with your Jellyfin username and password.</p>

    <form onsubmit={submit}>
      <label>
        Username
        <span><Icon name="user" size={20} /></span>
        <input bind:value={username} autocomplete="username" autocapitalize="none" spellcheck="false" required />
      </label>
      <label>
        Password
        <span><Icon name="lock" size={20} /></span>
        <input type="password" bind:value={password} autocomplete="current-password" />
      </label>
      {#if error}
        <p class="error" role="alert">{error}</p>
      {/if}
      <button class="btn primary" type="submit" disabled={busy || !username.trim()}>{busy ? 'Signing in…' : 'Sign in'}</button>
      {#if onback}
        <button class="btn" type="button" onclick={onback} data-tv-back>Back</button>
      {/if}
    </form>
  </div>
</main>

<style>
  .login {
    position: relative;
    isolation: isolate;
    min-height: 100dvh;
    box-sizing: border-box;
    padding: max(2rem, env(safe-area-inset-top)) 1.5rem max(10rem, 18svh);
    display: grid;
    place-items: center;
    text-align: center;
  }
  .panel { width: min(100%, 21rem); }
  .welcome { margin: 1.1rem 0 0.25rem; font-size: 1.35rem; font-weight: 800; }
  .hint { color: #acc5d9; margin: 0 0 1.45rem; text-wrap: balance; line-height: 1.45; }
  form { display: flex; flex-direction: column; gap: 1rem; text-align: left; }
  label { position: relative; display: flex; flex-direction: column; gap: 0.4rem; font-size: 0.9rem; color: #cedfed; font-weight: 700; }
  label span { position: absolute; left: 0.9rem; bottom: 15px; display: flex; color: var(--mist); pointer-events: none; }
  label:focus-within span { color: var(--sea-glass); }
  .login input { padding-left: 2.8rem; height: 50px; background: #102539; box-shadow: var(--panel-shadow); }
  .error { margin: 0; padding: 0.6rem 0.8rem; border-radius: 10px; background: var(--coral-deep); color: #ffd9d4; }
  .btn.primary { margin-top: .3rem; padding: 0.8rem; font-size: 1rem; }
  @media (min-width: 760px) {
    .login { padding-bottom: max(5rem, 13svh); }
    .panel { background: linear-gradient(163deg, #18334cdb, #091929f7 65%); border: 1px solid #34516c; border-radius: 28px; padding: 2rem 2.5rem 2.3rem; box-shadow: 0 20px 60px #0004, inset 0 1px #ffffff0c; }
  }
  @keyframes settle { from { opacity: 0.38; } }
  @media (prefers-reduced-motion: no-preference) {
    .welcome, .hint { animation: status-rise var(--scene-duration) var(--ease) calc(2 * var(--stagger)) backwards; }
    form { animation: settle var(--scene-duration) var(--ease) calc(3 * var(--stagger)) backwards; }
    form:focus-within { opacity: 1 !important; }
  }
</style>
