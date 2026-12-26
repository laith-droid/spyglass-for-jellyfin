// Checks the source manifest in public/. tests/dist.test.mjs checks the built copy after `npm run build`.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const pub = new URL('../public/', import.meta.url);
const manifest = JSON.parse(readFileSync(new URL('manifest.webmanifest', pub), 'utf8'));

test('manifest lists 192, 512 and maskable icons that exist', () => {
  const icons = manifest.icons;
  assert.ok(icons.some((i) => i.sizes === '192x192' && i.purpose === 'any'));
  assert.ok(icons.some((i) => i.sizes === '512x512' && i.purpose === 'any'));
  assert.ok(icons.some((i) => i.purpose === 'maskable'));
  for (const icon of icons) {
    assert.ok(existsSync(new URL(icon.src.replace(/^\//, ''), pub)), `${icon.src} is missing`);
  }
});

test('manifest makes the app installable', () => {
  assert.equal(manifest.display, 'standalone');
  assert.equal(manifest.start_url, '/');
  assert.ok(manifest.name && manifest.short_name);
});
