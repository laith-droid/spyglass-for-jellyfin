// The unread-news count behind the badge on the News tab. Re-checked every 5 minutes while the
// page is visible; the News page sets it directly after marking what it showed as read.
import { writable } from 'svelte/store';
import { getUnread } from './api';
import { pollWhileVisible } from './poller.js';

export const UNREAD_INTERVAL_MS = 5 * 60_000;

export const unread = writable(0);

/** Start polling the count; returns a function that stops it. */
export function watchUnread(): () => void {
  return pollWhileVisible(async () => unread.set((await getUnread()).unread), {
    intervalMs: UNREAD_INTERVAL_MS,
  });
}
