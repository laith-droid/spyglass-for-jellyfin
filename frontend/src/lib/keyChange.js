// Tells an effect whether the thing it shows is a different one from last time. The Bridge uses
// it so that only opening another account resets the budget draft, the notes and the flares;
// saving a budget changes the account object but not its id. Plain JS so `node --test` can check it.

/**
 * Returns `changed(key)`: true the first time and whenever `key` differs from the key it was last
 * called with, false otherwise. Call it on every run, also with `null` (nothing open), so that
 * closing and reopening the same account counts as a change.
 * @template K
 * @returns {(key: K) => boolean}
 */
export function keyChange() {
  let first = true;
  /** @type {K | undefined} */
  let last;
  return (key) => {
    const changed = first || !Object.is(key, last);
    first = false;
    last = key;
    return changed;
  };
}
