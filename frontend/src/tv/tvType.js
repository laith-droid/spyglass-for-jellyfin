// The TV search boxes (input[data-tv-search]) and the Fire TV keyboard. A box rests with inputmode="none", so
// moving onto it with the D-pad opens nothing; Select lifts that and focuses it again, which opens the keyboard.
// The keyboard takes the remote's keys while it is up, Back included, so the page does not hear of it closing.

export const isSearchBox = (el) => !!el?.hasAttribute?.('data-tv-search');

// Android only reconsiders the keyboard when focus arrives, so focus leaves and comes back.
function refocus(box, mode) {
  box.blur();
  box.setAttribute('inputmode', mode);
  box.focus({ preventScroll: true });
}

/** Focus left the box: the next visit starts with no keyboard. */
export const rest = (box) => box.setAttribute('inputmode', 'none');

/**
 * Enter on a box: the remote's Select, or the keyboard's Done. A key the keyboard sends has no `code`; the
 * remote's has one. A Select with no `code` on an open box closes it, and the next one opens it.
 */
export function enter(box, code) {
  if (box.getAttribute('inputmode') !== 'none' && !code) return refocus(box, 'none');
  refocus(box, 'search');
  box.setSelectionRange(box.value.length, box.value.length);
}
