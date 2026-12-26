import type { Rating } from '../lib/api';

export const STILL_ANCHOR: string;
export interface Hero {
  kind: 'movie' | 'series';
  id: number;
  title: string;
  year: number;
  by: string | null;
  overview: string;
}
export function heroData(
  href: string,
  title: string,
  extra?: { year?: number; by?: string | null; overview?: string },
): string | undefined;
export function parseHero(text: string | null | undefined): Hero | null;
export function heroRating(ratings: Rating[] | null | undefined): string | null;
export function createHeroCache<T>(max?: number): { get(key: string): T | undefined; set(key: string, value: T): void };
export const HERO_ROWS: string;
export function rowIndexOf(rows: ArrayLike<{ contains(el: unknown): boolean }>, el: unknown): number;
export function heroSlim(rowIndex: number): boolean;
