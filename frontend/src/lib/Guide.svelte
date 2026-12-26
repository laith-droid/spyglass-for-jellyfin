<script lang="ts">
  // Guest guide (#/guide, admins): the server makes the pages and the PDF (backend: app/guide.py); this shows
  // the preview and hands the file over. A file on purpose: on a private network a guest can't open Spyglass
  // until the guide has already helped them connect.
  import { getGuide, getGuidePdf, getServer, type GuidePage } from './api';
  import { addressProblem, connectionOf, handOver, pieces, type Connection } from './guide.js';

  const found = connectionOf(location.hostname);
  const touch = matchMedia('(pointer: coarse)').matches;
  let connection = $state<Connection>(found.kind);
  let device = $state(found.device);
  let spyglass = $state(location.origin);
  let jellyfin = $state('');
  let pages = $state<GuidePage[]>([]);
  // Made ahead of the tap: iPhones only open the share sheet straight from one.
  let file = $state<File | null>(null);
  let error = $state('');
  let done = $state('');
  let loaded = $state(false);
  getServer()
    .then((s) => (jellyfin = s.url))
    .catch(() => (error = "Couldn't load the Jellyfin address. Type it below."))
    .finally(() => (loaded = true));

  let details = $derived({
    connection,
    device: connection === 'tailscale' ? device.trim() : '',
    spyglass: spyglass.trim(),
    jellyfin: jellyfin.trim(),
  });
  let complete = $derived(!!details.spyglass && !!details.jellyfin && (connection === 'web' || !!details.device));
  let problems = $derived(
    [['Spyglass', details.spyglass], ['Jellyfin', details.jellyfin]]
      .map(([name, url]) => [name, url ? addressProblem(url) : ''])
      .filter(([, text]) => text),
  );

  $effect(() => {
    const wanted = details;
    file = null;
    done = '';
    if (!loaded || !complete) return;
    const stop = new AbortController();
    const wait = setTimeout(async () => {
      try {
        const [shown, made] = await Promise.all([getGuide(wanted, stop.signal), getGuidePdf(wanted, stop.signal)]);
        if (stop.signal.aborted) return;
        pages = shown;
        file = made;
        error = '';
      } catch {
        if (!stop.signal.aborted) error = "Couldn't make the guide. Check the addresses and the server's name.";
      }
    }, 300);
    return () => {
      clearTimeout(wait);
      stop.abort();
    };
  });

  async function send(event: SubmitEvent) {
    event.preventDefault();
    if (!file) return;
    if (handOver(navigator, touch, file) === 'share') {
      try {
        await navigator.share({ files: [file] });
      } catch (e) {
        // Closing the share sheet is not a problem.
        if (!(e instanceof DOMException && e.name === 'AbortError')) error = "Your phone couldn't share the file. Try again.";
      }
      return;
    }
    const url = URL.createObjectURL(file);
    const link = document.createElement('a');
    link.href = url;
    link.download = file.name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
    done = 'Saved to your downloads.';
  }
</script>

{#snippet rich(text: string)}{#each pieces(text) as p, i (i)}{#if p.bold}<b>{p.text}</b>{:else}{p.text}{/if}{/each}{/snippet}

<main class="guide">
  <form class="tools" onsubmit={send}>
    <a class="btn" href="#/bridge">Back to the Bridge</a>
    <h1>Guest guide</h1>
    <p>A PDF that helps your guests get set up. Check the details, then send it to them.</p>
    <label>Guests connect with
      <select bind:value={connection}>
        <option value="tailscale">Tailscale</option>
        <option value="web">A web address</option>
      </select>
    </label>
    {#if connection === 'tailscale'}
      <label>Server's name in Tailscale <input bind:value={device} autocapitalize="none" spellcheck="false" required /></label>
    {/if}
    <label>Spyglass address <input bind:value={spyglass} inputmode="url" autocapitalize="none" spellcheck="false" required /></label>
    <label>Jellyfin address <input bind:value={jellyfin} inputmode="url" autocapitalize="none" spellcheck="false" required /></label>
    {#each problems as [name, text] (name)}<p class="warn" role="status">{name}: {text}</p>{/each}
    {#if error}<p class="warn" role="alert">{error}</p>{/if}
    <button class="btn primary" type="submit" disabled={!file}>{file || error || !complete ? (touch ? 'Share PDF' : 'Download PDF') : 'Making the PDF…'}</button>
    <p class="hint" role="status">{done}</p>
  </form>

  <article class="pages" aria-label="Preview">
    {#each pages as page, i (i)}
      <section class:cover={page.cover}>
        {#if page.cover}
          <svg class="sea" viewBox="0 0 400 80" preserveAspectRatio="none" aria-hidden="true"><path fill="#0b2a40" d="M-100 30Q-50 42 0 30T100 30T200 30T300 30T400 30T500 30V80H-100Z"/><path fill="#0d4257" d="M-100 48Q-50 58 0 48T100 48T200 48T300 48T400 48T500 48V80H-100Z"/></svg>
          <img src="/icons/icon.svg" width="104" height="104" alt="" />
          <p class="mark">Spyglass</p>
        {:else}
          <p class="n" class:quiet={!page.label.startsWith('Step')}>{page.label}</p>
        {/if}
        <h2>{page.title}</h2>
        {#each page.blocks as b, j (j)}
          {#if b.kind === 'steps'}
            <ol>{#each b.items as item, k (k)}<li>{@render rich(item)}</li>{/each}</ol>
          {:else if b.kind === 'button' || b.kind === 'outline'}
            <a class="b" class:o={b.kind === 'outline'} href={b.url} target="_blank" rel="noopener noreferrer">{b.text}</a>
          {:else if b.kind === 'card' || b.kind === 'warning'}
            <div class="c" class:w={b.kind === 'warning'}>{#if b.title}<h3>{b.title}</h3>{/if}{@render rich(b.text)}</div>
          {:else if b.kind === 'bubble'}
            <div class="c bubble">{b.text}</div>
          {:else if b.kind === 'address'}
            <p class="code">{b.text}</p>
          {:else if b.kind === 'heading'}
            <h2 class="second">{b.text}</h2>
          {:else}
            <p class:m={b.kind === 'muted'}>{#if b.url}<a href={b.url} target="_blank" rel="noopener noreferrer">{b.text}</a>{:else}{@render rich(b.text)}{/if}</p>
          {/if}
        {/each}
      </section>
    {/each}
  </article>
</main>

<style>
  .guide { display: grid; gap: 2rem; justify-content: center; padding: 1.25rem 1rem 3rem; }
  .tools { display: flex; flex-direction: column; gap: 0.9rem; width: min(100%, 24rem); justify-self: center; }
  .tools h1 { margin: 0.4rem 0 0; font-size: 1.6rem; }
  .tools p { margin: 0; line-height: 1.45; }
  .tools label { display: flex; flex-direction: column; gap: 0.4rem; font-weight: 700; font-size: 0.9rem; }
  .tools a { align-self: flex-start; text-decoration: none; }
  .hint { color: var(--mist); font-size: 0.88rem; }
  .warn { padding: 0.6rem 0.8rem; border-radius: 10px; background: #2a2413; color: #f8e6b8; }
  .pages { display: grid; gap: 1rem; justify-content: center; }
  /* One phone screen per page, like the PDF (backend: app/guide.py). */
  section { box-sizing: border-box; position: relative; overflow: hidden; width: 390px; max-width: calc(100vw - 2rem); min-height: 700px;
    padding: 34px 26px 26px; border-radius: 22px; background: #07111c; border: 1px solid var(--line); color: #e6f0f6; font-weight: 500; font-size: 18px; line-height: 1.42; }
  section h2 { font-size: 29px; line-height: 1.15; margin: 0 0 10px; }
  section h2.second { font-size: 23px; margin-top: 14px; }
  section h3 { font-size: 18px; margin: 0 0 4px; }
  section p { margin: 0 0 14px; }
  section h3 { white-space: pre-line; }
  .c, section p { white-space: pre-line; }
  .n { margin: 0 0 6px; font-weight: 800; font-size: 14px; color: #4fd1c5; }
  .quiet, .m { color: #a3b8c8; }
  .m { font-size: 16px; }
  ol { list-style: none; margin: 14px 0 16px; padding: 0; counter-reset: i; }
  li { counter-increment: i; position: relative; min-height: 30px; margin-bottom: 14px; padding-left: 44px; }
  li::before { content: counter(i); position: absolute; left: 0; top: -1px; width: 30px; height: 30px; border-radius: 50%; background: #17304a; font-weight: 800; font-size: 16px; line-height: 30px; text-align: center; }
  .b { display: block; margin: 0 0 10px; padding: 13px 10px; border-radius: 999px; background: #00a4dc; color: #03121d; font-weight: 800; text-align: center; text-decoration: none; }
  .b.o { padding: 11.5px 10px; background: none; border: 1.5px solid #2c5273; color: #e6f0f6; }
  .c { margin: 0 0 14px; padding: 15px 17px; border-radius: 14px; background: #0f1f2e; }
  .c.w { background: #2a2413; }
  .c.w h3 { color: #f2c14e; }
  .bubble { margin-left: 44px; border-bottom-right-radius: 4px; background: #00a4dc; color: #03121d; font-weight: 700; }
  .code { padding: 12px; border: 1px solid #1f3a55; border-radius: 10px; background: #0f1f2e; color: #4fd1c5; font-weight: 800; font-size: 16px; text-align: center; overflow-wrap: anywhere; }
  .cover { display: flex; flex-direction: column; align-items: center; padding-top: 62px; text-align: center; }
  .cover img { border-radius: 24px; margin-bottom: 16px; }
  .cover ol { align-self: stretch; text-align: left; margin: 18px 0 90px; }
  .mark { margin: 0 0 26px; font: 700 34px var(--font-wordmark); letter-spacing: 0.06em; text-transform: uppercase; }
  .sea { position: absolute; left: 0; right: 0; bottom: 0; width: 100%; height: 90px; }
  @media (min-width: 1000px) {
    .guide { grid-template-columns: 22rem auto; gap: 3rem; }
    .tools { position: sticky; top: 1.25rem; align-self: start; }
    .pages { grid-template-columns: repeat(auto-fit, 390px); width: min(796px, calc(100vw - 30rem)); }
  }
</style>
