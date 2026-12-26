// Spatial navigation for a remote's D-pad: which element is next in the pressed direction. Works on plain
// rectangles so `node --test` can check it. A rectangle may carry `rail` (TV mode's left menu) and
// `current` (the open page there), or `pane` (a title page's button column and season list; `current` is then
// the control the remote last crossed over from).

const KEYS = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' };
const CODES = { 37: 'left', 38: 'up', 39: 'right', 40: 'down' };

/** The direction a keydown asks for, or null. */
export function direction(event) {
  return KEYS[event.key] ?? CODES[event.keyCode] ?? null;
}

/** Back on a remote or keyboard. Fire TV sends key code 4. */
export function isBackKey(event) {
  return event.key === 'Escape' || event.key === 'GoBack' || event.key === 'BrowserBack' || event.keyCode === 4;
}

// Each direction seen as "forward = bigger": near/far edges along it, c1/c2 across it.
const VIEWS = {
  right: (r) => ({ near: r.left, far: r.right, c1: r.top, c2: r.bottom }),
  left: (r) => ({ near: -r.right, far: -r.left, c1: r.top, c2: r.bottom }),
  down: (r) => ({ near: r.top, far: r.bottom, c1: r.left, c2: r.right }),
  up: (r) => ({ near: -r.bottom, far: -r.top, c1: r.left, c2: r.right }),
};

const mid = (r) => ({ x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2 });
const inside = (p, r) => p.x > r.left && p.x < r.right && p.y > r.top && p.y < r.bottom;

/** Centre to centre, for finding what is closest to where focus was. */
export function distance(a, b) {
  const p = mid(a);
  const q = mid(b);
  return Math.hypot(p.x - q.x, p.y - q.y);
}

const area = (r) => (r.right - r.left) * (r.bottom - r.top);
/** A control laid over a bigger one (the anchor on a poster). */
const hosted = (rect, rects) => rects.some((r) => r !== rect && area(r) > area(rect) && inside(mid(rect), r));

function search(from, rects, dir, use) {
  const view = VIEWS[dir];
  const f = view(from);
  const vertical = dir === 'up' || dir === 'down';
  const found = [];
  rects.forEach((rect, index) => {
    if (!use(rect)) return;
    const c = view(rect);
    const ahead = (c.near + c.far) / 2 - (f.near + f.far) / 2;
    // A control laid over this one (or the one this is laid over) is joined to it by up and down only.
    if (inside(mid(rect), from) || inside(mid(from), rect)) {
      if (vertical && ahead > 1) found.push({ index, c, gap: 0 });
      return;
    }
    // Someone else's overlay is reached through the control under it.
    // The open rail lies over the page, so only a control of the same kind can host one.
    if (hosted(rect, rects.filter((r) => !!r.rail === !!rect.rail)) || ahead <= 1) return;
    if (vertical) {
      // Up and down mean past this control's edge (give or take the focus lift), not beside it.
      if (c.near < f.far - Math.min(f.far - f.near, c.far - c.near) / 4) return;
    } else if (c.near < (f.near + f.far) / 2 || !(c.c1 < f.c2 - 1 && c.c2 > f.c1 + 1)) {
      // Left and right stay in the row: nothing above or below is "beside".
      return;
    }
    found.push({ index, c, gap: Math.max(0, c.near - f.far) });
  });
  if (!found.length) return -1;
  const across = (c) => Math.abs((c.c1 + c.c2) / 2 - (f.c1 + f.c2) / 2);
  const closest = found.reduce((a, b) => (b.gap < a.gap ? b : a));
  if (!vertical) return closest.index;
  // Up and down: the nearest row first, then the one most in line.
  const band = closest.gap + (closest.c.far - closest.c.near) / 2;
  return found.filter((x) => x.gap <= band).reduce((a, b) => (across(b.c) < across(a.c) ? b : a)).index;
}

/**
 * The index of the remembered control among its copies on a rebuilt page: the same row first (a title can be
 * in two rows, and a row comes back scrolled to its start), then the closest. -1 for none.
 */
export function sameAgain(rects, was) {
  const off = (r) => Math.round(Math.abs(r.top - was.top) / 40);
  let best = -1;
  rects.forEach((r, i) => {
    const b = rects[best];
    if (!b || off(r) < off(b) || (off(r) === off(b) && distance(r, was) < distance(b, was))) best = i;
  });
  return best;
}

/**
 * The index in `rects` to move to from `from`, or -1 when nothing lies that way. The rail is only entered
 * going left when nothing else is there, and then on the open page's item; up and down never lead into it
 * or out of it. Right from the rail is the page side's: it goes back to where focus was.
 */
export function nextFocus(from, rects, dir) {
  if (from.rail) {
    return dir === 'up' || dir === 'down' ? search(from, rects, dir, (r) => !!r.rail) : -1;
  }
  if (from.pane) {
    // Up and down stay inside the column or the list; left and right cross between them. The "row" pane
    // (More like this) lies under both: Down leaves the column or list into it, Up returns to where focus
    // came from (else the column's last control).
    if (dir === 'up' || dir === 'down') {
      const inPane = search(from, rects, dir, (r) => r.pane === from.pane);
      if (inPane >= 0) return inPane;
      if (from.pane !== 'row') return dir === 'down' ? search(from, rects, dir, (r) => r.pane === 'row') : -1;
      if (dir === 'down') return -1;
      const back = rects.findIndex((r) => !!r.pane && r.pane !== 'row' && r.current);
      if (back >= 0) return back;
      return rects.reduce((last, r, i) => (r.pane === 'column' ? i : last), -1);
    }
    if (from.pane !== 'row' && dir === (from.pane === 'column' ? 'right' : 'left')) {
      const other = (r) => !!r.pane && r.pane !== from.pane && r.pane !== 'row';
      const last = rects.findIndex((r) => other(r) && r.current);
      const index = last >= 0 ? last : rects.findIndex(other);
      if (index >= 0) return index;
    }
  }
  const found = search(from, rects, dir, (r) => !r.rail);
  if (found >= 0 || dir !== 'left') return found;
  const current = rects.findIndex((r) => r.rail && r.current);
  return current >= 0 ? current : rects.findIndex((r) => r.rail);
}
