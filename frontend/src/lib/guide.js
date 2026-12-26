// The guest guide's facts, in plain JS so `node --test` can check them.

/** How guests reach this server, read from its own address: a Tailscale name, or a normal web address. */
export function connectionOf(host = '') {
  const name = host.toLowerCase().replace(/\.$/, '');
  // Tailscale names are device, network, then its own domain; guests see the device part in the app.
  const tailscale = /^([a-z0-9-]+)\.[a-z0-9-]+\.ts\.net$/.exec(name);
  return tailscale ? { kind: 'tailscale', device: tailscale[1] } : { kind: 'web', device: '' };
}

/** Step titles in order; the cover lists them and each page takes its number from here. */
export function guideSteps(kind) {
  const last = ['Add Spyglass to your phone', 'Get the app to watch on'];
  if (kind !== 'tailscale') return last;
  return ['Get Tailscale', 'Send your email to your Jellyfin Admin', 'Accept the invite', ...last];
}

/** Why an address can't go in a guest's guide, or "". Such an address works only on the server itself. */
export function addressProblem(url = '') {
  let host = '';
  try {
    host = new URL(url).hostname;
  } catch {
    return 'That address does not look right.';
  }
  if (/^(localhost|127\.|\[::1\])/.test(host)) return 'That address only works on the server itself.';
  if (!host.includes('.') && !host.startsWith('[')) return 'Short names like this often fail on phones. Use the full address.';
  return '';
}
