import type { LockerItem, RequestStatus } from './api';

export interface QuartersRow {
  key: string;
  movie: boolean;
  title: string;
  season_number: number | null;
  tmdb_id: number | null;
  tvdb_id: number | null;
  state: RequestStatus['state'];
  progress: number | null;
  /** What Remove takes; null when there is nothing to remove. */
  owned_id: number | null;
  /** Bytes on disk, 0 before any file has landed. */
  size: number;
  estimate: number;
  play_url: string | null;
  app_url: string | null;
  /** Small poster for a list row. */
  thumb: string | null;
  /** Full-size poster for the TV wall. */
  poster: string | null;
}
export function quarterRows(requests: RequestStatus[] | null, items: LockerItem[] | null): QuartersRow[];
export function sizeWords(row: Pick<QuartersRow, 'size' | 'state' | 'estimate'>): string;
export function sizeNow(getLocker: () => Promise<LockerItem[]>, id: number): Promise<number | null>;
export function removeWords(size: number | null | undefined): string;
export function tileWords(row: Pick<QuartersRow, 'state' | 'progress'>): string;
