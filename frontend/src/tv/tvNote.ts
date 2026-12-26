// TV mode's note after Play: the Jellyfin TV app may open on its home screen, so say what to look for.
// TvNote.svelte (in the shell) shows it.
import { writable } from 'svelte/store';

// `n` changes on every press, so pressing Play again shows the note again.
export const tvNote = writable<{ text: string; n: number } | null>(null);

const SHOW_MS = 8000;
let timer: ReturnType<typeof setTimeout> | undefined;
let n = 0;

export function noteOpening(title: string) {
  clearTimeout(timer);
  tvNote.set({ text: `Opening Jellyfin. Look for ${title}.`, n: ++n });
  timer = setTimeout(() => tvNote.set(null), SHOW_MS);
}
