// How many of the user's flares are still burning: drives the dot on the Flare tab.
// Re-checked every 5 minutes while the page is visible; the Flare page sets it after loading.
import { writable } from 'svelte/store';
import { getTickets } from './api';
import { pollWhileVisible } from './poller.js';
import { isBurning } from './states';

export const FLARES_INTERVAL_MS = 5 * 60_000;

export const openFlares = writable(0);

export function watchFlares(): () => void {
  return pollWhileVisible(async () => openFlares.set((await getTickets()).filter(isBurning).length), {
    intervalMs: FLARES_INTERVAL_MS,
  });
}
