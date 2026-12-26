<script lang="ts">
  // Guest guide (#/guide, admins): phone-sized pages with this server's own addresses, saved as a PDF by the
  // browser's print dialog. A file on purpose: on a private network a guest can't open Spyglass until the
  // guide has already helped them connect.
  import { getServer } from './api';
  import { addressProblem, connectionOf, guideSteps, type Connection } from './guide.js';
  import { JELLYFIN_ANDROID_URL, JELLYFIN_IOS_URL, SWIFTFIN_URL } from './welcomeGuide.js';

  const found = connectionOf(location.hostname);
  let kind = $state<Connection>(found.kind);
  let device = $state(found.device);
  let spyglass = $state(location.origin);
  let jellyfin = $state('');
  let error = $state('');
  getServer()
    .then((s) => (jellyfin = s.url))
    .catch(() => (error = "Couldn't load the Jellyfin address. Type it below."));

  let steps = $derived(guideSteps(kind));
  let vpn = $derived(kind === 'tailscale');
  let problems = $derived([
    ['Spyglass', addressProblem(spyglass)],
    ['Jellyfin', jellyfin ? addressProblem(jellyfin) : ''],
  ].filter(([, text]) => text));
  const nth = (title: string) => steps.indexOf(title) + 1;
  const href = (url: string) => (/^https?:\/\//i.test(url) ? url : undefined);
</script>

{#snippet head(title: string)}
  <p class="n">Step {nth(title)} of {steps.length}</p>
  <h2>{title}</h2>
{/snippet}

<main class="guide">
  <form class="tools" onsubmit={(e) => { e.preventDefault(); window.print(); }}>
    <a class="btn" href="#/bridge">Back to the Bridge</a>
    <h1>Guest guide</h1>
    <p>Check the details, then save the pages as a PDF and send it to your guests.</p>
    <label>Guests connect with
      <select bind:value={kind}>
        <option value="tailscale">Tailscale</option>
        <option value="web">A web address</option>
      </select>
    </label>
    {#if vpn}
      <label>Server's name in Tailscale <input bind:value={device} autocapitalize="none" spellcheck="false" required /></label>
    {/if}
    <label>Spyglass address <input bind:value={spyglass} inputmode="url" autocapitalize="none" spellcheck="false" required /></label>
    <label>Jellyfin address <input bind:value={jellyfin} inputmode="url" autocapitalize="none" spellcheck="false" required /></label>
    {#if error}<p class="warn" role="alert">{error}</p>{/if}
    {#each problems as [name, text] (name)}<p class="warn" role="status">{name}: {text}</p>{/each}
    <button class="btn primary" type="submit">Save as PDF</button>
    <p class="hint">In the print window, choose "Save as PDF" and turn on background graphics.</p>
  </form>

  <article class="pages" aria-label="Preview">
    <section class="cover">
      <svg class="sea" viewBox="0 0 400 80" preserveAspectRatio="none" aria-hidden="true"><path fill="#0b2a40" d="M-100 30Q-50 42 0 30T100 30T200 30T300 30T400 30T500 30V80H-100Z"/><path fill="#0d4257" d="M-100 48Q-50 58 0 48T100 48T200 48T300 48T400 48T500 48V80H-100Z"/></svg>
      <img src="/icons/icon.svg" width="104" height="104" alt="" />
      <p class="mark">Spyglass</p>
      <h2>Welcome aboard</h2>
      <p>Watch movies and shows from the server's library, and ask for anything that's missing.</p>
      <ol>{#each steps as title (title)}<li>{title}</li>{/each}</ol>
    </section>

    {#if vpn}
      <section>
        {@render head('Get Tailscale')}
        <p>This free app is your private connection to the server.</p>
        <a class="b" href="https://apps.apple.com/app/tailscale/id1470499037">Get it for iPhone or iPad</a>
        <a class="b o" href="https://play.google.com/store/apps/details?id=com.tailscale.ipn">Get it for Android</a>
        <ol>
          <li>Open Tailscale and sign up with Google, Apple or Microsoft.</li>
          <li>When your phone asks to add a VPN, tap <b>Allow</b> or <b>OK</b>.</li>
          <li>You can skip anything about adding more devices.</li>
        </ol>
        <div class="c w"><b>Signing up with Apple?</b> Choose <b>Share My Email</b>, not Hide My Email, or the invite won't match.</div>
      </section>
      <section>
        {@render head('Send your email to your Jellyfin Admin')}
        <p>Use the email you just signed up to Tailscale with.</p>
        <div class="c bubble">My Tailscale email is yourname@example.com</div>
        <p class="m">Not sure which one? Open Tailscale and tap your picture or initial at the top.</p>
        <div class="c"><h3>Then stop here</h3>Your Jellyfin Admin will send you:<br>• an invite, by email<br>• a username and password</div>
        <p class="m">Once you have both, go on to step 3.</p>
      </section>
      <section>
        {@render head('Accept the invite')}
        <ol>
          <li>On your phone, open the email from Tailscale. Check your spam folder if it isn't there.</li>
          <li>Tap the link in it, and sign in the <b>same way you signed up</b>.</li>
          <li>Accept the invite.</li>
          <li>Open the Tailscale app and make sure the switch at the top is <b>on</b>.</li>
        </ol>
        <div class="c"><b>It worked if</b> you see a device called <b>{device}</b> in Tailscale. That's the server.</div>
        <div class="c w"><b>Leave Tailscale on</b> whenever you want to watch. Nothing loads without it.</div>
      </section>
    {/if}

    <section>
      {@render head('Add Spyglass to your phone')}
      <p>{vpn ? 'With Tailscale on, tap this button.' : 'Tap this button.'} On iPhone, open it in <b>Safari</b>.</p>
      <a class="b" href={href(spyglass)}>Open Spyglass</a>
      <p class="code">{spyglass}</p>
      <ol>
        <li>Follow the steps on screen to add Spyglass to your home screen.</li>
        <li>Open Spyglass from its new icon.</li>
        <li>Sign in with the username and password from your Jellyfin Admin.</li>
      </ol>
      {#if vpn}<p class="m">If it won't load, check that Tailscale is on.</p>{/if}
    </section>

    <section>
      {@render head('Get the app to watch on')}
      <a class="b" href={SWIFTFIN_URL}>iPhone or iPad: get Swiftfin</a>
      <a class="b o" href={JELLYFIN_ANDROID_URL}>Android: get Jellyfin</a>
      <p>When the app asks for a server, enter:</p>
      <p class="code">{jellyfin}</p>
      <p>Sign in with the <b>same username and password</b> as Spyglass.</p>
      <p class="m">On iPhone, <a href={JELLYFIN_IOS_URL}>the Jellyfin app</a> works too.</p>
      <div class="c"><h3>You're all set</h3>Search in Spyglass. If the server has it, press <b>Play in Jellyfin</b>. If not, request it.</div>
    </section>

    <section>
      <p class="n quiet">Good to know</p>
      <h2>Your storage space</h2>
      <p>You get your own space on the server for things you request. Anything already in the library is free to watch and doesn't use it.</p>
      <p>Open <b>Quarters</b> in Spyglass to see how much you've used. Done with something? Tap <b>Remove</b> there to get the space back.</p>
      <div class="c"><h3>Need more space?</h3>In Quarters, tap <b>Ask for more space</b>. The answer will show up in your <b>Log</b>.</div>
      <div class="c w"><h3>Your requests aren't private</h3>Other people on the server can find and watch them, and some apps show them on the home screen.</div>
    </section>

    <section>
      <p class="n quiet">Extras</p>
      <h2>Watch on your TV</h2>
      <p>On the TV, install:</p>
      <div class="c"><b>Apple TV:</b> {vpn ? 'Tailscale and ' : ''}Swiftfin<br><b>Fire TV or Android TV:</b> {vpn ? 'Tailscale and ' : ''}Jellyfin</div>
      <p>{vpn ? 'Sign in to Tailscale with the same account, then connect' : 'Connect'} the {vpn ? 'other ' : ''}app just like in step {steps.length}.</p>
      <h2 class="second">If something's not working</h2>
      <div class="c small">
        {#if vpn}
          <p><b>Nothing loads:</b> open Tailscale and turn it on. If it has signed you out, sign back in.</p>
          <p><b>Still nothing:</b> make sure you see <b>{device}</b> in Tailscale. If not, redo step 3.</p>
        {/if}
        <p><b>A movie or show has a problem:</b> tap <b>Flare</b> in Spyglass.</p>
        <p><b>Anything else:</b> contact your Jellyfin Admin.</p>
      </div>
    </section>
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
  /* One phone screen per page. The same pixels on screen and in the PDF. */
  section { box-sizing: border-box; position: relative; overflow: hidden; width: 390px; max-width: calc(100vw - 2rem); min-height: 700px;
    padding: 34px 26px 26px; border-radius: 22px; background: #07111c; border: 1px solid var(--line); color: #e6f0f6; font-weight: 500; font-size: 18px; line-height: 1.42; }
  section h2 { font-size: 29px; line-height: 1.15; margin: 0 0 10px; }
  section h2.second { font-size: 23px; margin-top: 14px; }
  section h3 { font-size: 18px; margin: 0 0 4px; }
  section p { margin: 0 0 14px; }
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
  .c.w b:first-child, .c.w h3 { color: #f2c14e; }
  .c p:last-child { margin: 0; }
  .small { font-size: 16px; }
  .bubble { margin-left: 44px; border-bottom-right-radius: 4px; background: #00a4dc; color: #03121d; font-weight: 700; }
  .code { padding: 12px; border: 1px solid #1f3a55; border-radius: 10px; background: #0f1f2e; color: #4fd1c5; font: 700 15px ui-monospace, monospace; font-variant-ligatures: none; text-align: center; overflow-wrap: anywhere; min-height: 1.4em; }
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
  @page { size: 390px 700px; margin: 0; }
  @media print {
    :global(html), :global(body) { background: #07111c; }
    .tools { display: none; }
    .guide, .pages { display: block; padding: 0; width: auto; }
    section { width: 390px; max-width: none; height: 700px; border: 0; border-radius: 0; break-after: page; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    section:last-child { break-after: auto; }
  }
</style>
