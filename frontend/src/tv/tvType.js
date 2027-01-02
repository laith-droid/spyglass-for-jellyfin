// The boxes typed in with the TV's keyboard ([data-tv-type]: both searches and Flare's note). Fire TV's web view
// keeps Select on a text field for itself: the page never hears it, and the keyboard opens by what the focused
// field is at that moment. So a box says inputmode="none" only while focus arrives (moving onto it opens nothing)
// and drops it right after. The keyboard takes the remote's keys while it is up; on closing it sends an Enter
// with no `code`.

/** How long after focus arrives (ms) the box is ready for Select. */
export const READY = 120;

export const isTypeBox = (el) => !!el?.hasAttribute?.('data-tv-type');

/** Focus left the box: arriving again opens no keyboard. */
export const rest = (box) => box.setAttribute('inputmode', 'none');

/** Focus arrived: once it has settled, Select may open the keyboard. */
export function wake(box, isFocused = () => document.activeElement === box) {
  setTimeout(() => {
    if (isFocused()) box.removeAttribute('inputmode');
  }, READY);
}

/**
 * Enter reached the page. With a `code` it is Select on a web view that passes it on, and focus arriving
 * again opens the keyboard. Without one it is the keyboard's own: close it, and stay on the box.
 */
export function enter(box, code) {
  box.blur(); // focusout rests the box
  if (code) box.removeAttribute('inputmode');
  box.focus({ preventScroll: true });
  if (code) box.setSelectionRange(box.value.length, box.value.length);
}
