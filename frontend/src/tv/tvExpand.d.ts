export interface Box {
  top: number;
  right: number;
  bottom: number;
  left: number;
}
export function insetOf(rect: Box, width: number, height: number): string;
export function growTo(rect: Box, width: number, height: number): string;
export function watchPosters(): void;
export function expandFromPoster(node: HTMLElement): void;
