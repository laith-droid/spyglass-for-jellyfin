import type { TitleDetails, TitleKind, Rating, SeasonHit } from './api';

export function titlePath(kind: TitleKind, id: number | null): string | null;
export function parseTitlePath(hash: string | null | undefined): { kind: TitleKind; id: number } | null;
export function entryLink(entry: { link?: string | null }): string | null;
export function runtimeWords(minutes: number | null | undefined): string | null;
export function factsLine(
  t: Pick<TitleDetails, 'kind' | 'year' | 'certification' | 'runtime' | 'genres' | 'studio' | 'running' | 'seasons'>,
): string[];
export function ratingWords(ratings: Rating[] | null | undefined): { name: string; short: string; value: string; label: string }[];
export function episodeWords(season: Pick<SeasonHit, 'episodes' | 'guessed'>): string | null;
