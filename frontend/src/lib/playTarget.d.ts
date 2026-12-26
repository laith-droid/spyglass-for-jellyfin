/** 'app' is Swiftfin (the name kept so saved picks survive); 'jellyfin' is the Jellyfin app. */
export type PlayTarget = 'app' | 'jellyfin' | 'web';
export const JELLYFIN_APP_LINK: string;
type Store = Pick<Storage, 'getItem' | 'setItem'> | null;
export function isAppleTouch(ua?: string, touchPoints?: number): boolean;
export function getPlayTarget(store?: Store): PlayTarget | null;
export function setPlayTarget(target: PlayTarget, store?: Store): void;
export function playLink(
  hit: { play_url: string | null; app_url: string | null },
  target: PlayTarget | null,
): { href: string; app: boolean } | null;
export function tvPlayLink(hit: { play_url: string | null }): { href: string; app: true } | null;
