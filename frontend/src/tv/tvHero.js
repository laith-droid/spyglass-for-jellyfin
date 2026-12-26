// TV mode's hero: what a focused poster or row tells it. Plain JS so `node --test` can check it.
import { parseTitlePath, ratingWords } from '../lib/titlePage.js';

/** Context key: anchors below it are a still mark (count only), never a control. */
export const STILL_ANCHOR = 'tv-still-anchor';

/**
 * The `data-hero` value for something that stands for a title: `href` is its title page address, `extra`
 * what the list already knows (year, by, overview). Undefined (no attribute) without a title page.
 */
export function heroData(href, title, extra = {}) {
  const at = parseTitlePath(href);
  if (!at) return undefined;
  const { year = 0, by = null, overview = '' } = extra;
  return JSON.stringify({ kind: at.kind, id: at.id, title, year, by, overview });
}

/** Back from `data-hero`; null for anything unusable. */
export function parseHero(text) {
  try {
    const hero = JSON.parse(text ?? '');
    return hero?.kind && hero?.id ? hero : null;
  } catch {
    return null;
  }
}

/** The one rating the hero shows, the first known one ("IMDb 8.0"); null when there is none. */
export function heroRating(ratings) {
  const [first] = ratingWords(ratings);
  return first ? `${first.short} ${first.value}` : null;
}

/** A few title lookups, so moving back and forth does not ask again. The oldest goes first. */
export function createHeroCache(max = 30) {
  const map = new Map();
  return {
    get: (key) => map.get(key),
    set(key, value) {
      map.delete(key);
      map.set(key, value);
      if (map.size > max) map.delete(map.keys().next().value);
    },
  };
}

/** What counts as a "row" for the hero: a poster row, or one entry of Quarters' lists. */
export const HERO_ROWS = '.recent-row, .picked-row, .requests > li, .items > li';

/** Which of `rows` (in page order) holds `el`; -1 when none does (the porthole, a heading). */
export function rowIndexOf(rows, el) {
  return Array.from(rows).findIndex((row) => row.contains(el));
}

/** The hero is a slim band once focus is past the first row, so two or three rows fit under it. */
export function heroSlim(rowIndex) {
  return rowIndex >= 1;
}
