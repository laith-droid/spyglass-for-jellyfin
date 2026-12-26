// Full-screen guides (welcome guide, install screen): while one is open, everything else on the page is
// `inert`, so Tab and Shift+Tab stay inside it and nothing hidden behind it can be pressed. Closing it gives
// focus back to whatever had it before (the Quarters link that opened it). Plain JS so `node --test` can check it.

/**
 * Make every element outside `dialog` inert, walking up to <body> and marking the siblings at each level.
 * Returns a function that undoes exactly that and returns focus to the element that had it on opening.
 */
export function holdFocus(dialog, doc = globalThis.document) {
  const opener = doc?.activeElement ?? null;
  const marked = [];
  let node = dialog;
  while (node?.parentElement) {
    const parent = node.parentElement;
    for (const sibling of parent.children) {
      // Leave alone what is already inert: someone else owns it and will undo it.
      if (sibling !== node && !sibling.inert) {
        sibling.inert = true;
        marked.push(sibling);
      }
    }
    if (parent === doc?.body) break;
    node = parent;
  }
  return function release() {
    for (const el of marked) el.inert = false;
    if (opener && opener !== doc?.body && opener.isConnected && typeof opener.focus === 'function') {
      opener.focus();
    }
  };
}

/** Svelte action: `<div use:fullScreen>`. */
export function fullScreen(node) {
  const release = holdFocus(node);
  return { destroy: release };
}
