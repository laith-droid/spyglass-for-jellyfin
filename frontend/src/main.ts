import { mount } from 'svelte';
import App from './App.svelte';
import '@fontsource-variable/nunito';
// Wordmark face (SIL OFL 1.1): only the latin 700 weight, used for "Spyglass" alone.
import '@fontsource/fredoka/latin-700.css';
import './app.css';
import { listenForInstallPrompt } from './lib/installPrompt';
import { detectTv } from './lib/tv.js';
import { loadTv } from './lib/tvSeam';

// Before mounting, so the first render already knows. Reading localStorage itself can throw.
let storage: Storage | null = null;
try {
  storage = localStorage;
} catch {
  /* not remembered */
}
const tvOn = detectTv({ ua: navigator.userAgent, search: location.search, storage });

// Before mounting: Android's install prompt can arrive before the install screen is on screen.
listenForInstallPrompt();

// TV mode fetches the TV front end first, so the first render already has it; phones never do.
if (tvOn) {
  try {
    (await loadTv()).startTvNav();
    sessionStorage.removeItem('spyglass.reloaded');
  } catch (e) {
    // A cached shell from before a release can name a TV file that is gone: load once more (sw.js).
    if (!sessionStorage.getItem('spyglass.reloaded')) {
      sessionStorage.setItem('spyglass.reloaded', '1');
      location.reload();
    }
    throw e;
  }
}

export default mount(App, { target: document.getElementById('app')! });

// The service worker caches the app shell so the PWA installs and opens offline (never /api/*).
// Only in production builds: in `npm run dev` it would serve stale modules.
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}
