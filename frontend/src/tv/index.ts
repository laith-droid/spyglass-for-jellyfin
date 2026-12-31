// The TV front end's entry. Loaded with a dynamic import() only when TV mode is on (see lib/tvSeam.ts and
// main.ts), so phones never download or run any of it. Everything here lives in src/tv/.
import './tv.css';

export { startTvNav } from './tvNav';
export * as tvData from './tvData';
export { default as TvClose } from './TvClose.svelte';
export { default as TvHero } from './TvHero.svelte';
export { default as TvNote } from './TvNote.svelte';
export { default as TvRail } from './TvRail.svelte';
export { default as TvWall } from './TvWall.svelte';
