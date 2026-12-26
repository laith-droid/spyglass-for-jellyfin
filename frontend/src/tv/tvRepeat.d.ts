export const REPEAT_GAP: number;
export const SETTLE: number;
export function createRepeat(gap?: number): { press(now: number, repeat?: boolean): boolean };
