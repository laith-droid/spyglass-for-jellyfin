import { test } from 'node:test';
import assert from 'node:assert/strict';
import { choiceProblem, separateFolders, suggestChoice, tidyCode, tidyUrl } from '../src/lib/setup.js';

test('addresses are completed, and nonsense is refused', () => {
  assert.equal(tidyUrl(' server:7878/ '), 'http://server:7878');
  assert.equal(tidyUrl('192.0.2.4:8096'), 'http://192.0.2.4:8096');
  assert.equal(tidyUrl('https://tv.example.com/jellyfin/'), 'https://tv.example.com/jellyfin');
  for (const bad of ['', '   ', 'ftp://server', 'http://', 'not an address']) assert.equal(tidyUrl(bad), '', bad);
});

test('the setup code is grouped as the log prints it', () => {
  assert.equal(tidyCode('ab12cd34ef56ab78'), 'AB12-CD34-EF56-AB78');
  assert.equal(tidyCode('ab12-cd'), 'AB12-CD');
  assert.equal(tidyCode('ab12'), 'AB12');
});

test('folders inside each other are not separate', () => {
  assert.ok(separateFolders('/media/movies', '/media/guest'));
  assert.ok(separateFolders('/media/movies', '/media/movies-guest'));
  assert.ok(!separateFolders('/media', '/media/guest'));
  assert.ok(!separateFolders('/media/', '/media'));
  assert.ok(!separateFolders('D:\\tv', 'D:\\tv\\guest'));
});

const profiles = [{ id: 4, name: 'HD' }];

test('only clear guesses are filled in', () => {
  assert.deepEqual(suggestChoice({ root_folders: ['/m/movies', '/m/guest'], profiles }), {
    guest_root: '/m/guest', main_root: '/m/movies', guest_profile: 4, main_profile: 4,
  });
  const unsure = suggestChoice({ root_folders: ['/a', '/b'], profiles: [...profiles, { id: 5, name: 'UHD' }] });
  assert.deepEqual(unsure, { guest_root: '', main_root: '', guest_profile: 0, main_profile: 0 });
  assert.equal(suggestChoice({ root_folders: ['/m', '/m/guest'], profiles }).main_root, '');
});

test('the wizard says what is still missing', () => {
  const good = { guest_root: '/g', main_root: '/m', guest_profile: 1, main_profile: 1 };
  assert.equal(choiceProblem(good), '');
  assert.match(choiceProblem({ ...good, main_root: '' }), /both folders/);
  assert.match(choiceProblem({ ...good, main_root: '/g/x' }), /separate/);
  assert.match(choiceProblem({ ...good, main_profile: 0 }), /quality/);
});
