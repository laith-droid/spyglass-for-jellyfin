// What TV mode's rail, pages and Back handling tell each other.
import { writable } from 'svelte/store';

/** Search and Home are one page: the rail asks it for the box, or for browsing. */
export const railAsk = writable<'search' | 'home' | null>(null);
/** Spyglass is in use as a search (the box has focus or text), so the rail marks Search, not Home. */
export const tvSearching = writable(false);
/** "Close Spyglass?" is open. */
export const closeAsked = writable(false);
