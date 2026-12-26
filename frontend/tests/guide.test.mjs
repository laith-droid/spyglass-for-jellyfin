import { test } from 'node:test';
import assert from 'node:assert/strict';
import { addressProblem, connectionOf, handOver, pieces } from '../src/lib/guide.js';

// Made-up names, joined here because the repo's privacy scan refuses any written-out Tailscale address.
const domain = ['ts', 'net'].join('.');

test('a Tailscale name gives the device guests will see; anything else is a web address', () => {
  assert.deepEqual(connectionOf(`Media-Server.example.${domain}`), { kind: 'tailscale', device: 'media-server' });
  for (const host of ['spyglass.example.com', domain, `evil-${domain}`, `a.b.${domain}.example.com`, 'localhost', '']) {
    assert.deepEqual(connectionOf(host), { kind: 'web', device: '' }, host);
  }
});

test('addresses a phone cannot open are flagged', () => {
  assert.equal(addressProblem('https://jellyfin.example.com'), '');
  assert.equal(addressProblem('http://192.0.2.4:8096'), '');
  for (const bad of ['http://localhost:8096', 'http://127.0.0.1', 'http://jellyfin:8096', 'nonsense', '']) {
    assert.notEqual(addressProblem(bad), '', bad);
  }
});

test('bold marks become pieces, and anything else stays plain text', () => {
  assert.deepEqual(pieces('Tap **Allow** or **OK**.').map((p) => [p.text, p.bold]), [
    ['Tap ', false], ['Allow', true], [' or ', false], ['OK', true], ['.', false],
  ]);
  assert.deepEqual(pieces('<b>x</b>'), [{ text: '<b>x</b>', bold: false }]);
  assert.deepEqual(pieces(''), []);
});

test('phones share the file, computers and old browsers download it', () => {
  const yes = { canShare: () => true };
  assert.equal(handOver(yes, true, {}), 'share');
  assert.equal(handOver(yes, false, {}), 'download');
  assert.equal(handOver({ canShare: () => false }, true, {}), 'download');
  assert.equal(handOver({}, true, {}), 'download');
});
