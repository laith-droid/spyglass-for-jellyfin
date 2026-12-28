// Is the guest drive online? One small store, re-checked every minute while the page is visible,
// so the offline banner and the disabled request buttons follow /api/health without a reload.
// Plain JS so `node --test` can check it.
import { writable } from 'svelte/store';
import { pollWhileVisible } from './poller.js';

export const HEALTH_INTERVAL_MS = 60_000;
export const OFFLINE_REASON = 'The harbour is fogged in: guest storage is offline, so new requests are paused. Everything already aboard still plays.';

/** true / false once /api/health has answered; null until then (no banner, nothing disabled). */
export const driveOnline = writable(/** @type {boolean | null} */ (null));

/** Why requesting is not possible right now, or '' when it is. */
export function requestBlockedReason(/** @type {boolean | null} */ online) {
  return online === false ? OFFLINE_REASON : '';
}

async function fetchHealth() {
  const res = await fetch('/api/health?live=true', { credentials: 'same-origin' });
  if (!res.ok) throw new Error(`health ${res.status}`);
  return res.json();
}

/**
 * Start checking health every minute; returns a function that stops it. If a check fails
 * (server unreachable) the last known state stays: that is a connection problem, not the drive.
 * @param {{ getHealth?: () => Promise<{ guest_drive_online?: boolean }>, store?: import('svelte/store').Writable<boolean | null>,
 *   poll?: typeof pollWhileVisible, pollOpts?: import('./poller.js').PollOptions }} [opts]
 */
export function watchDrive(opts = {}) {
  const getHealth = opts.getHealth ?? fetchHealth;
  const store = opts.store ?? driveOnline;
  const poll = opts.poll ?? pollWhileVisible;
  return poll(async () => {
    const health = await getHealth();
    if (typeof health?.guest_drive_online === 'boolean') store.set(health.guest_drive_online);
  }, { ...opts.pollOpts, intervalMs: HEALTH_INTERVAL_MS });
}
