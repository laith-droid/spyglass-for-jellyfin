import type { SearchHit, ServiceRow } from '../lib/api';

export interface SavedHome {
  rows: Record<'trending' | 'movies' | 'shows', SearchHit[]>;
  serviceRows: ServiceRow[];
  /** The first title's backdrop, so it can be fetched while the picker is up. */
  backdrop?: string | null;
}
type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem' | 'key' | 'length'> | null;

export function loadHome(storage: Store, account: string): SavedHome | null;
export function saveHome(storage: Store, account: string, home: SavedHome): void;
export function lastAccount(storage: Store): string | null;
export function rememberAccount(storage: Store, account: string): void;
export function forgetHomes(storage: Store): void;
export function createTitleCache<T>(
  fetcher: (key: string) => Promise<T>,
  options?: { max?: number; freshMs?: number; now?: () => number },
): {
  peek(key: string): T | undefined;
  load(key: string): Promise<T>;
  clear(): void;
  clearAfter<R>(change: Promise<R>): Promise<R>;
};
