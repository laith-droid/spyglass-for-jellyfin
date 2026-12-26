export const DEBOUNCE_MS: number;
export function createSearchScheduler<T>(opts: {
  search: (term: string, signal: AbortSignal) => Promise<T>;
  onResult: (r: T) => void;
  onError: (e: Error) => void;
  onSettled: () => void;
  delay?: number;
  timers?: { setTimeout: (f: () => void, ms: number) => unknown; clearTimeout: (t: unknown) => void };
}): (term: string) => () => void;
