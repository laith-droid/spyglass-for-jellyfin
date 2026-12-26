export function agoWords(iso: string, now?: number): string;
export function addedLine(card: { added_by: string | null; added_at: string }, now?: number): string;
export function anchorWords(count: number): string;
export function anchorFailed(on: boolean, reason: string): string;
export function anchorTarget(
  onServer: boolean,
  isMovie: boolean,
  tmdbId: number | null,
  tvdbId: number | null,
): { kind: 'movie' | 'series'; id: number } | null;
