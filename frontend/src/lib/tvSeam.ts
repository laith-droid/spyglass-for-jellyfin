// The one place the shared screens learn about TV mode: `tvMode()` says whether it is on, and `tvParts()`
// hands over the TV front end (src/tv/), which main.ts fetches with a dynamic import() before the first
// render, in TV mode only. On a phone nothing here ever downloads the TV code.

type TvEntry = typeof import('../tv/index');

let entry: TvEntry | null = null;

export const tvMode = () => document.documentElement.classList.contains('tv');

/** Fetch the TV front end. Called once by main.ts, before mounting, when TV mode is on. */
export async function loadTv(): Promise<TvEntry> {
  entry = await import('../tv/index');
  return entry;
}

/** The loaded TV front end, for shared screens to render its components. Only call it when `tvMode()` is true. */
export function tvParts(): TvEntry {
  if (!entry) throw new Error('TV front end not loaded');
  return entry;
}
