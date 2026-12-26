export const MIN_INTERVAL_MS: number;

export interface PollOptions {
  intervalMs?: number;
  doc?: Pick<Document, 'visibilityState' | 'addEventListener' | 'removeEventListener'>;
  setTimer?: (cb: () => void, ms: number) => unknown;
  clearTimer?: (id: any) => void;
  now?: () => number;
}

export function pollWhileVisible(fn: () => Promise<unknown> | unknown, opts?: PollOptions): () => void;
