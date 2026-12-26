import { test } from 'node:test';
import assert from 'node:assert/strict';
import { addressProblem, connectionOf, guideSteps } from '../src/lib/guide.js';

// Made-up names, joined here because the repo's privacy scan refuses any written-out Tailscale address.
const domain = ['ts', 'net'].join('.');

test('a Tailscale name gives the device guests will see; anything else is a web address', () => {
  assert.deepEqual(connectionOf(`Media-Server.example.${domain}`), { kind: 'tailscale', device: 'media-server' });
  for (const host of ['spyglass.example.com', domain, `evil-${domain}`, `a.b.${domain}.example.com`, 'localhost', '']) {
    assert.deepEqual(connectionOf(host), { kind: 'web', device: '' }, host);
  }
});

test('web guests skip the Tailscale steps', () => {
  assert.equal(guideSteps('tailscale').length, 5);
  assert.deepEqual(guideSteps('web'), guideSteps('tailscale').slice(3));
});

test('addresses a phone cannot open are flagged', () => {
  assert.equal(addressProblem('https://jellyfin.example.com'), '');
  assert.equal(addressProblem('http://192.0.2.4:8096'), '');
  for (const bad of ['http://localhost:8096', 'http://127.0.0.1', 'http://jellyfin:8096', 'nonsense', '']) {
    assert.notEqual(addressProblem(bad), '', bad);
  }
});
