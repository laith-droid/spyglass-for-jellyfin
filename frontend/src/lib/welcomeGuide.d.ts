type Store = Pick<Storage, 'getItem' | 'setItem'> | null;
export interface WatchApp {
  kind: 'swiftfin' | 'jellyfin-android' | 'web';
  name: string;
  /** Store name for the link text, or null for the website. */
  where: string | null;
  href: string | null;
  /** iPhone/iPad: finishing the guide makes Play open Swiftfin. */
  apple: boolean;
  /** iPhone/iPad: the other app that works there (the Jellyfin app), or null. */
  also: { name: string; href: string } | null;
}
export const SWIFTFIN_URL: string;
export const JELLYFIN_IOS_URL: string;
export const JELLYFIN_ANDROID_URL: string;
export const TV_NOTE: string;
export function watchApp(ua?: string, touchPoints?: number, serverUrl?: string): WatchApp;
export function connectLine(app: Pick<WatchApp, 'kind' | 'name'>): string;
export function spaceLine(budget: number): string;
export function welcomeSeen(store?: Store): boolean;
export function markWelcomeSeen(store?: Store): void;
