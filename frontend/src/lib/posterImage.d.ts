export type PosterState = 'loading' | 'loaded' | 'broken';
export const SHOW_ANYWAY_MS: number;
export interface PosterParams {
  src: string;
  set: (state: PosterState) => void;
}
export function posterImage(
  img: HTMLImageElement,
  params: PosterParams,
  timers?: { setTimeout: typeof setTimeout; clearTimeout: typeof clearTimeout },
): { update(next: PosterParams): void; destroy(): void };
