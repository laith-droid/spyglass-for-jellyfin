export type Direction = 'up' | 'down' | 'left' | 'right';
export interface NavRect {
  left: number;
  top: number;
  right: number;
  bottom: number;
  rail?: boolean;
  current?: boolean;
  pane?: string;
}
export function sameAgain(rects: NavRect[], was: NavRect): number;
export function direction(event: { key: string; keyCode: number }): Direction | null;
export function isBackKey(event: { key: string; keyCode: number }): boolean;
export function distance(a: NavRect, b: NavRect): number;
export function nextFocus(from: NavRect, rects: NavRect[], dir: Direction): number;
