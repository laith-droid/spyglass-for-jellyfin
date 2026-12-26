// The setup wizard's decisions, in plain JS so `node --test` can check them.

/** What someone typed as an address, made whole: "server:7878/" → "http://server:7878". "" when unusable. */
export function tidyUrl(typed = '') {
  const text = typed.trim();
  if (!text) return '';
  const full = /^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `http://${text}`;
  try {
    const url = new URL(full);
    return /^https?:$/.test(url.protocol) && url.hostname ? full.replace(/\/+$/, '') : '';
  } catch {
    return '';
  }
}

/** Setup code as the log prints it: groups of four, upper case. */
export function tidyCode(typed = '') {
  const plain = typed.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 16);
  return plain.replace(/(.{4})(?=.)/g, '$1-');
}

const parts = (path) => path.replace(/\\/g, '/').split('/').filter(Boolean);

/** True when neither folder is, or sits inside, the other. The server checks the same rule. */
export function separateFolders(a, b) {
  const [x, y] = [parts(a), parts(b)];
  const shared = Math.min(x.length, y.length);
  return x.slice(0, shared).join('/') !== y.slice(0, shared).join('/');
}

/**
 * First guess for one server's four choices. A folder with "guest" in its name is the guest one; with no
 * clear guess the choice stays empty, since a wrong folder is worse than an extra tap.
 */
export function suggestChoice(found) {
  const folders = found.root_folders;
  const guest = folders.find((f) => /guest/i.test(f)) ?? '';
  const rest = folders.filter((f) => f !== guest && (!guest || separateFolders(f, guest)));
  const main = guest && rest.length === 1 ? rest[0] : '';
  const profile = found.profiles.length === 1 ? found.profiles[0].id : 0;
  return { guest_root: guest, main_root: main, guest_profile: profile, main_profile: profile };
}

/** Why these choices can't be used yet, or "" when they can. */
export function choiceProblem(choice) {
  if (!choice.guest_root || !choice.main_root) return 'Choose both folders.';
  if (!separateFolders(choice.guest_root, choice.main_root)) {
    return 'The guest folder and the main folder must be separate, not one inside the other.';
  }
  if (!choice.guest_profile || !choice.main_profile) return 'Choose both quality profiles.';
  return '';
}
