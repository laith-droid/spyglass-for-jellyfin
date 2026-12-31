export const TV_KEY: string;
export function isFireTv(ua: string | null | undefined): boolean;
export function detectTv(env: {
  ua: string | null | undefined;
  search: string | null | undefined;
  storage: Pick<Storage, 'getItem' | 'setItem'> | null | undefined;
}): boolean;
export function tvOnly(tv: boolean): '' | undefined;
export function entryTabindex(tv: boolean, link: string | null | undefined): 0 | undefined;
