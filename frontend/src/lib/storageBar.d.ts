export interface BarSegments {
  movies: number;
  tv: number;
  reserved: number;
  pending: number;
  over: boolean;
  wouldExceed: boolean;
  overBy: number;
}

export function barSegments(
  movies: number,
  tv: number,
  pending: number,
  budget: number,
  reserved?: number,
): BarSegments;
export function formatGB(bytes: number): string;
