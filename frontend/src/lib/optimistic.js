// Optimistic request: the card flips to "added" (Charted / Looking for a copy) the moment the guest
// presses Request, and goes back to what it was if the server refuses. Plain JS so `node --test` can check it.

export const FAILED_REQUEST = 'The request did not go through. Nothing was added.';

/**
 * `targets` are the objects whose `state` should show as added (the card's item and its mirror in the
 * kept results). Sets them now, awaits `send`, and restores each one's previous state on failure.
 * Rethrows with a clear message so the sheet can show it.
 */
export async function requestOptimistically(targets, send) {
  const before = targets.map((t) => t.state);
  for (const t of targets) t.state = 'added';
  try {
    return await send();
  } catch (e) {
    targets.forEach((t, i) => (t.state = before[i]));
    throw e instanceof Error && e.message ? e : new Error(FAILED_REQUEST);
  }
}
