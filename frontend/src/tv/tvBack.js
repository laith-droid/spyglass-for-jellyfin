// What Back does in TV mode, one level at a time. Plain JS so `node --test` can check the order and the
// contract the TV shell relies on: false means "the app may close", which only happens after Close.

/**
 * `ui` is the page side (tvNav.ts). Each step answers true when it had something to do.
 * Order: open sheet or dialog, title or person page, page content, the rail, then "Close Spyglass?".
 */
export function handleBack(ui) {
  if (ui.leaving()) return false;
  if (ui.closeDialog()) return true;
  // The rail is the outermost level, whatever page lies under it.
  if (!ui.inRail() && (ui.historyBack() || ui.pressBack() || ui.openRail())) return true;
  // Also the screens with no rail ("Who's watching?").
  ui.askClose();
  return true;
}
