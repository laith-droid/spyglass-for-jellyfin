import type { SearchHit, SeasonHit } from './api';
export function titleCopies(
  hits: SearchHit[],
  title: Pick<SearchHit, 'kind' | 'tmdb_id' | 'tvdb_id'>,
  season: number | null,
): { items: (SearchHit | SeasonHit)[]; shows: SearchHit[] };
