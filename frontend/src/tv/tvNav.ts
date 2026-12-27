// TV mode's remote control: arrows move focus to the nearest control that way, Select activates, Back goes
// up one level, and focus is never left on nothing. The geometry is in spatial.js and the Back order in
// tvBack.js; this is the page side. Only started in TV mode, so the phone and desktop page are untouched.
import { closesByButton, firstControl } from '../lib/dialogFocus.js';
import { closeSheet } from '../lib/sheet';
import { direction, distance, isBackKey, nextFocus, sameAgain, type Direction, type NavRect } from './spatial.js';
import { handleBack } from './tvBack.js';
import { createRepeat, SETTLE } from './tvRepeat.js';
import { ROW_SELECTOR, trackOffset } from './rowScroll.js';
import { enter, isSearchBox, rest } from './tvType.js';
import { closeAsked, railAsk } from './tvState';

declare global {
  interface Window {
    /** The TV shell calls this on Back: true when Spyglass handled it, false when the app may close. */
    spyglassBack?: () => boolean;
  }
}

const FOCUSABLE =
  'a[href], button:not(:disabled), input:not(:disabled):not([type="hidden"]), select:not(:disabled), ' +
  'textarea:not(:disabled), [tabindex]:not([tabindex="-1"])';

// What was last picked on each address, so coming back (or a reload of the list) returns to it.
// `left` is how far its poster row was scrolled.
const memory = new Map<string, { key: string; rect: NavRect; left: number }>();
// Just came back to an address: the row scrolls to where it was.
let returning = false;
// The control focus crossed from, between a title page's button column and season list.
let crossedFrom: HTMLElement | null = null;
let trail: string[] = [];
// The control focus left to go into the rail; Right goes back to it.
let leftFrom: HTMLElement | null = null;
// Close was chosen: the next Back is the shell's.
let exiting = false;

export const armExit = (on: boolean) => {
  exiting = on;
};

const parentOf = (hash: string) => /^(#\/?[^/]+)\/.+/.exec(hash)?.[1] ?? null;

/** Opened straight on a sub-page: put its tab behind it in history, so Back does not leave the app. */
function seedHistory() {
  const here = location.hash;
  const parent = parentOf(here);
  trail = [here];
  if (!parent) return;
  history.replaceState(history.state, '', parent);
  history.pushState(null, '', here);
  trail = [parent, here];
}

// A native <dialog>, or a full-screen guide marked data-tv-dialog (the welcome guide).
const openDialog = (): HTMLElement | null => {
  const open = document.querySelectorAll<HTMLElement>('dialog[open], [data-tv-dialog]');
  return open[open.length - 1] ?? null;
};

function usable(el: HTMLElement) {
  return !el.closest('[inert]') && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
}

/** Everything the remote can reach now: the open sheet's controls, or the page's and the rail's. */
function targets(): HTMLElement[] {
  return [...(openDialog() ?? document.body).querySelectorAll<HTMLElement>(FOCUSABLE)].filter(usable);
}

const inRail = (el: Element) => !!el.closest('[data-tv-rail]');
/** The page area itself holds focus when a page has nothing to select. */
const isPage = (el: Element | null): boolean => el?.tagName === 'MAIN' && el.hasAttribute('tabindex');

const paneOf = (el: Element) => el.closest<HTMLElement>('[data-tv-pane]')?.dataset.tvPane;

/** The sideways row a poster sits in. It slides on a transform track (`--tv-x`); it does not scroll. */
const rowOf = (el: HTMLElement): HTMLElement | null => el.closest<HTMLElement>(ROW_SELECTOR);

const trackOf = (row: HTMLElement) => Number(row.dataset.tvX) || 0;
/** The row's full width of posters, from its last item (scrollWidth can change with the transform). */
function contentWidthOf(row: HTMLElement): number {
  const last = row.lastElementChild as HTMLElement | null;
  const pad = parseFloat(getComputedStyle(row).paddingRight) || 0;
  return last ? last.offsetLeft + last.offsetWidth + pad : 0;
}
function setTrack(row: HTMLElement, x: number, instant = false) {
  if (instant) {
    row.classList.add('tv-instant');
    requestAnimationFrame(() => requestAnimationFrame(() => row.classList.remove('tv-instant')));
  }
  row.dataset.tvX = String(x);
  row.style.setProperty('--tv-x', `${x}px`);
}

/** Slides the row the least that shows `el` whole. Read from layout offsets, so a slide still under way is no matter. */
function reveal(el: HTMLElement, row: HTMLElement) {
  let item: HTMLElement = el;
  while (item.parentElement && item.parentElement !== row) item = item.parentElement;
  if (item.parentElement !== row) return;
  setTrack(
    row,
    trackOffset({
      x: trackOf(row),
      itemLeft: item.offsetLeft,
      itemWidth: item.offsetWidth,
      viewWidth: row.clientWidth,
      contentWidth: contentWidthOf(row),
      pad: parseFloat(getComputedStyle(row).paddingLeft) || 0,
      first: item === row.firstElementChild,
    }),
  );
}

function rectOf(el: HTMLElement): NavRect {
  const r = el.getBoundingClientRect();
  return {
    left: r.left,
    top: r.top,
    right: r.right,
    bottom: r.bottom,
    rail: inRail(el),
    current: el === crossedFrom || el.getAttribute('aria-current') === 'page',
    pane: paneOf(el),
  };
}

// Document coordinates, which outlive scrolling.
function pageRect(el: HTMLElement): NavRect {
  const r = rectOf(el);
  return { left: r.left, right: r.right, top: r.top + scrollY, bottom: r.bottom + scrollY };
}

const keyOf = (el: HTMLElement) =>
  el.dataset.titleLink ?? `${el.tagName} ${el.getAttribute('aria-label') || el.textContent?.trim() || ''}`;

function remember(el: HTMLElement) {
  if (inRail(el) || isPage(el) || el.closest('dialog')) return;
  memory.set(location.hash, { key: keyOf(el), rect: pageRect(el), left: trackOf(rowOf(el) ?? el) });
}

const focus = (el: HTMLElement | null | undefined) => el?.focus({ preventScroll: true });
const blur = () => (document.activeElement as HTMLElement | null)?.blur();

const nearest = (list: HTMLElement[], rect: NavRect) =>
  list.reduce<HTMLElement | undefined>(
    (best, el) => (!best || distance(pageRect(el), rect) < distance(pageRect(best), rect) ? el : best),
    undefined,
  );

/** Focus is on nothing the remote can use (the page changed, a list reloaded): put it somewhere sensible. */
function settle(wait = true) {
  if (openDialog()?.inert) return; // closing; the next change is the close itself
  const active = document.activeElement as HTMLElement | null;
  // The usual case (the page changed around a focused control) is answered without scanning the page.
  const dialog = openDialog();
  if (active?.matches(FOCUSABLE) && (dialog?.contains(active) ?? true) && usable(active)) return;
  const list = targets();
  if (active && list.includes(active)) return;
  if (openDialog()) return focus(firstControl(list));
  const main = list.filter((el) => el.closest('main'));
  const busy = !!document.querySelector('main [aria-busy="true"]');
  const want = memory.get(location.hash);
  if (want) {
    const same = main.filter((el) => keyOf(el) === want.key);
    if (same.length) return focus(same[sameAgain(same.map(pageRect), want.rect)]);
    // Still loading: it may come back. An arrow press does not wait.
    if (wait && busy) return;
    if (main.length) return focus(nearest(main, want.rect));
  }
  // A page with a rail starts on its first item, so it waits for the list to arrive.
  if (wait && busy && list.some(inRail)) return;
  const first = main.find((el) => el.closest('[data-tv-first]')) ?? main[0];
  focus(first ?? document.querySelector<HTMLElement>('main[tabindex]') ?? list[0]);
}

/** Into the rail, on the open page's item. False where there is no rail to reach. */
function openRail(): boolean {
  const items = targets().filter(inRail);
  const item = items.find((el) => el.getAttribute('aria-current') === 'page') ?? items[0];
  if (!item) return false;
  const active = document.activeElement as HTMLElement | null;
  if (active && !inRail(active)) {
    leftFrom = active;
    if (targets().includes(active)) remember(active);
  }
  focus(item);
  return true;
}

/** Out of the rail, back to exactly where focus was. */
export function returnFromRail() {
  const back = leftFrom;
  blur();
  if (back && targets().includes(back)) focus(back);
  else settle(false);
}

/** A rail item for another page: open it, starting on its first control. */
export function pickFromRail(hash: string, ask: 'search' | 'home' | null = null) {
  memory.delete(hash);
  leftFrom = null;
  blur();
  railAsk.set(ask);
  if (location.hash !== hash) location.hash = hash;
  else schedule();
}

const scrollStep = (dir: Direction) => scrollBy({ top: (dir === 'down' ? 0.5 : -0.5) * innerHeight });

/**
 * Left or Right along a poster row needs no geometry: it is the card beside this one. Null when there is
 * none (the row's end) or a card holds more than one control; the general search then decides.
 */
function besideInRow(el: HTMLElement | null, dir: Direction): HTMLElement | null {
  if (!el || (dir !== 'left' && dir !== 'right') || openDialog()) return null;
  const row = rowOf(el);
  let item: HTMLElement | null = el;
  while (item && item.parentElement !== row) item = item.parentElement;
  if (!row || !item) return null;
  const beside = (dir === 'left' ? item.previousElementSibling : item.nextElementSibling) as HTMLElement | null;
  if (!beside) return null;
  const controls = (node: HTMLElement) =>
    node.matches(FOCUSABLE) ? [node] : [...node.querySelectorAll<HTMLElement>(FOCUSABLE)];
  const next = controls(beside);
  return controls(item).length === 1 && next.length === 1 ? next[0] : null;
}

function move(dir: Direction) {
  const beside = besideInRow(document.activeElement as HTMLElement | null, dir);
  if (beside) {
    remember(beside);
    focus(beside);
    return;
  }
  const list = targets();
  const active = document.activeElement as HTMLElement | null;
  if (isPage(active) && !openDialog()) {
    if (dir === 'left') openRail();
    else if (dir === 'up' || dir === 'down') scrollStep(dir);
    else settle(false);
    return;
  }
  if (!active || !list.includes(active)) return settle(false);
  if (inRail(active) && dir === 'right') return returnFromRail();
  const next = list[nextFocus(rectOf(active), list.map(rectOf), dir)];
  if (next) {
    if (inRail(next) && !inRail(active)) {
      openRail();
    } else {
      remember(next);
      focus(next);
    }
  } else if ((dir === 'up' || dir === 'down') && !openDialog() && !inRail(active)) {
    // Text past the last control (a long Log) is still readable.
    scrollStep(dir);
  }
}

/** True when the arrow still has somewhere to go inside a text field. */
function movesCaret(el: Element | null, dir: Direction) {
  // A search box is edited on the keyboard, which has its own arrows; here they always move on.
  if (isSearchBox(el)) return false;
  const text =
    el instanceof HTMLTextAreaElement || (el instanceof HTMLInputElement && /^(text|search|password|email|url)$/.test(el.type));
  if (!text || (el instanceof HTMLInputElement && (dir === 'up' || dir === 'down'))) return false;
  const { selectionStart, selectionEnd, value } = el as HTMLInputElement | HTMLTextAreaElement;
  return dir === 'left' || dir === 'up' ? (selectionStart ?? 0) > 0 : (selectionEnd ?? value.length) < value.length;
}

/** One level up (order in tvBack.js). False only once Close was chosen. */
function goBack(): boolean {
  return handleBack({
    leaving: () => exiting,
    closeDialog: () => {
      const dialog = openDialog();
      if (!dialog) return false;
      if (closesByButton(dialog)) dialog.querySelector<HTMLElement>('[data-tv-back]')?.click();
      else closeSheet(dialog as HTMLDialogElement);
      return true;
    },
    inRail: () => !!document.activeElement && inRail(document.activeElement),
    historyBack: () => {
      if (!parentOf(location.hash) || trail.length < 2) return false;
      history.back();
      return true;
    },
    pressBack: () => {
      // An on-screen Back, Cancel, Skip or open panel.
      const close = [...document.querySelectorAll<HTMLElement>('[data-tv-back]')].find(usable);
      const parent = parentOf(location.hash);
      if (close) close.click();
      else if (parent) location.hash = parent;
      return !!(close || parent);
    },
    openRail,
    askClose: () => closeAsked.set(true),
  });
}

// A held arrow: focus moves instantly, the hero waits (it listens for `tv-settled`), until the key is released.
const repeat = createRepeat();
let settleTimer = 0;
const isFast = () => document.documentElement.classList.contains('tv-fast');

function held(event: KeyboardEvent) {
  if (repeat.press(event.timeStamp, event.repeat)) document.documentElement.classList.add('tv-fast');
  clearTimeout(settleTimer);
  settleTimer = window.setTimeout(() => {
    if (!isFast()) return;
    document.documentElement.classList.remove('tv-fast');
    window.dispatchEvent(new Event('tv-settled'));
  }, SETTLE);
}

function onKey(event: KeyboardEvent) {
  if (isBackKey(event)) {
    if (goBack()) {
      event.preventDefault();
      event.stopPropagation();
    }
    return;
  }
  const active = document.activeElement;
  const dir = direction(event);
  if (dir) {
    if (movesCaret(active, dir)) return;
    event.preventDefault();
    held(event);
    move(dir);
  } else if (event.key === 'Enter') {
    if (active instanceof HTMLElement) remember(active);
    // Links and buttons answer Select by themselves; these do not.
    if (active instanceof HTMLInputElement && isSearchBox(active)) {
      event.preventDefault();
      if (!event.repeat) enter(active, event.code);
    } else if (active instanceof HTMLInputElement && (active.type === 'checkbox' || active.type === 'radio')) {
      event.preventDefault();
      active.click();
    } else if (active instanceof HTMLSelectElement) {
      event.preventDefault();
      try {
        active.showPicker();
      } catch {
        // An older WebView: Select steps through the choices.
        active.selectedIndex = (active.selectedIndex + 1) % active.options.length;
        active.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }
  }
}

function onFocus(event: FocusEvent) {
  const el = event.target as HTMLElement;
  // However focus crossed (an arrow, or the Seasons button), going back returns there.
  const from = event.relatedTarget as HTMLElement | null;
  if (from && paneOf(from) && paneOf(el) && paneOf(from) !== paneOf(el)) crossedFrom = from;
  // A page heading takes focus for screen readers; the remote moves on to its first action.
  if (el.getAttribute('tabindex') === '-1') return schedule();
  // The rail is fixed: the page stays where it is.
  if (inRail(el)) return;
  const want = memory.get(location.hash);
  if (returning && want?.key === keyOf(el)) {
    returning = false;
    const back = rowOf(el);
    if (back) {
      // Clamp in case the row's width changed since; no slide on return.
      const max = Math.max(0, contentWidthOf(back) - back.clientWidth);
      setTrack(back, Math.min(max, Math.max(0, want.left)), true);
    }
  }
  const behavior = isFast() || matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
  // A poster row slides to show the poster (the first sits whole inside the row's padding). The page then
  // scrolls to the row itself: it never scrolls sideways, and a clipped row has nothing to scroll.
  const row = rowOf(el);
  if (row) reveal(el, row);
  // A page's header block: show it from the very top, as long as the control is on that first screen.
  if (el.closest('[data-tv-top]') && pageRect(el).bottom <= innerHeight) scrollTo({ top: 0, behavior });
  else (row ?? el).scrollIntoView({ block: 'center', inline: 'nearest', behavior });
}

let pending = 0;
function schedule() {
  if (pending) return;
  pending = requestAnimationFrame(() => {
    pending = 0;
    settle(); // wrapped: requestAnimationFrame passes a time
  });
}

function onHash() {
  const here = location.hash;
  returning = trail[trail.length - 2] === here;
  if (returning) trail.pop();
  else {
    trail.push(here);
    memory.delete(here); // a fresh visit starts at the top
  }
  schedule();
}

export function startTvNav() {
  document.documentElement.classList.add('tv');
  seedHistory();
  window.spyglassBack = goBack;
  addEventListener('keydown', onKey, true);
  addEventListener('focusin', onFocus);
  addEventListener('focusout', (e) => {
    if (isSearchBox(e.target as Element)) rest(e.target as HTMLInputElement);
  });
  addEventListener('hashchange', onHash);
  new MutationObserver(schedule).observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['disabled', 'inert', 'open', 'hidden', 'aria-busy'],
  });
}
