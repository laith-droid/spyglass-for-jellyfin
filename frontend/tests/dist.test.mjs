// Checks the built output in dist/ (runs after `vite build` as part of `npm run build`).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { parse } from 'svelte/compiler';

const dist = new URL('../dist/', import.meta.url);

test('shipped CSS opts into motion and animates only transform and opacity', () => {
  const assets = new URL('assets/', dist);
  let motions = 0;
  function check(nodes, enabled = false, keyframes = false) {
    for (const node of nodes) {
      if (node.block) {
        const allowed = node.name === 'media' && /prefers-reduced-motion:\s*no-preference/.test(node.prelude);
        check(node.block.children, enabled || allowed, keyframes || node.name === 'keyframes');
      } else if (node.type === 'Declaration') {
        const { property, value } = node;
        if (keyframes) assert.match(property, /^(transform|opacity)$/);
        if (property !== 'animation' && property !== 'transition') continue;
        motions++;
        assert.ok(enabled, `Missing motion preference guard: ${property}: ${value}`);
        assert.match(value, /var\(--/, `Expected shared motion tokens: ${value}`);
        if (property === 'transition') {
          for (const part of value.split(',')) assert.match(part.trim(), /^(transform|opacity)\b/);
        }
      }
    }
  }
  for (const file of readdirSync(assets).filter((name) => name.endsWith('.css'))) {
    const source = readFileSync(new URL(file, assets), 'utf8');
    const { css } = parse(`<style>${source}</style>`, { modern: true });
    check(css.children);
  }
  assert.ok(motions > 0, 'No motion declarations found in the build');
});

test('dist/manifest.webmanifest lists the three icons and they are in dist/', () => {
  const manifest = JSON.parse(readFileSync(new URL('manifest.webmanifest', dist), 'utf8'));
  const srcs = manifest.icons.map((i) => i.src);
  for (const src of ['/icons/icon-192.png', '/icons/icon-512.png', '/icons/icon-maskable-512.png']) {
    assert.ok(srcs.includes(src), `${src} is not in the manifest`);
    assert.ok(existsSync(new URL(src.slice(1), dist)), `${src} is missing from dist/`);
  }
});

test('dist/ has the service worker and index.html links the manifest', () => {
  assert.ok(existsSync(new URL('sw.js', dist)), 'dist/sw.js is missing');
  const html = readFileSync(new URL('index.html', dist), 'utf8');
  assert.match(html, /<link[^>]*rel="manifest"[^>]*href="\/manifest\.webmanifest"/);
});

test('the phone entry chunk has no TV front end; it is a separate lazy chunk', () => {
  const html = readFileSync(new URL('index.html', dist), 'utf8');
  const entry = /<script[^>]*src="\/(assets\/[^"]+\.js)"/.exec(html)?.[1];
  assert.ok(entry, 'index.html has no entry script');
  const main = readFileSync(new URL(entry, dist), 'utf8');
  // Markers of src/tv/: the remote's Back hook (tvNav.ts) and the rail (TvRail.svelte).
  const markers = ['spyglassBack', 'data-tv-rail'];
  for (const marker of markers) assert.ok(!main.includes(marker), `entry chunk contains TV code: ${marker}`);
  const assets = new URL('assets/', dist);
  const tvChunks = readdirSync(assets)
    .filter((name) => name.endsWith('.js'))
    .map((name) => readFileSync(new URL(name, assets), 'utf8'))
    .filter((code) => markers.every((marker) => code.includes(marker)));
  assert.equal(tvChunks.length, 1, 'expected exactly one lazy chunk with the TV front end');
});
