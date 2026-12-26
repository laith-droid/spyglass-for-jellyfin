export interface Filters {
  type: 'both' | 'movie' | 'tv' | 'person';
  /** A genre key from the server's list (e.g. "scifi"), or "". */
  genre: string;
  yearFrom: string | number | null;
  yearTo: string | number | null;
  /** "" or a number from 1 to 10. */
  minRating: string | number | null;
  runtime: '' | 'short' | 'medium' | 'long';
  /** A language code ("en"), or "". */
  language: string;
  availability: 'all' | 'server' | 'request';
}

export const NO_FILTERS: Readonly<Filters>;
export const RUNTIMES: Record<string, { min: number; max: number }>;
export function filterQuery(f: Filters): string;
export function activeCount(f: Filters): number;
export function personPath(id: number | null | undefined): string | null;
export function parsePersonPath(hash: string | null | undefined): number | null;
