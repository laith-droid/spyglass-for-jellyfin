import type { Writable } from 'svelte/store';
import type { PollOptions, pollWhileVisible } from './poller.js';

export const HEALTH_INTERVAL_MS: number;
export const OFFLINE_REASON: string;
export const driveOnline: Writable<boolean | null>;
export function requestBlockedReason(online: boolean | null): string;
export function watchDrive(opts?: {
  getHealth?: () => Promise<{ guest_drive_online?: boolean }>;
  store?: Writable<boolean | null>;
  poll?: typeof pollWhileVisible;
  pollOpts?: PollOptions;
}): () => void;
