// Which control a dialog should focus when it opens in TV mode: never nothing. Plain JS so `node --test`
// can check it. Works on anything with `.classList.contains` and `.hasAttribute`.

/**
 * The first sensible control among `controls` (in page order): one marked `data-tv-focus`, else the primary
 * button, else the first. Disabled controls never count. Undefined for an empty list.
 */
export function firstControl(controls) {
  const live = controls.filter((el) => !el.disabled);
  return (
    live.find((el) => el.hasAttribute?.('data-tv-focus')) ??
    live.find((el) => el.classList?.contains('primary')) ??
    live[0]
  );
}

/**
 * Whether Back on an open dialog `el` should press its own close control (a `div` dialog such as the
 * welcome guide has no native close) instead of closing it as a native <dialog>.
 */
export function closesByButton(el) {
  return !!el && el.tagName !== 'DIALOG';
}
