// A pretend backend for `npm run demo`: answers the same /api calls as the real one, from memory.
// Nothing is saved: restarting the demo starts over. No media server is needed or contacted.
import { CREW, TITLES } from './data.js';
import guide from './guide.json' with { type: 'json' };

const GB = 1e9;
const ago = (hours) => new Date(Date.now() - hours * 3600e3).toISOString();
const ok = (body) => ({ status: 200, body });
const no = (status, detail) => ({ status, body: { detail } });
const done = { status: 204, body: null };

export function createDemo() {
  let me = CREW[1];
  let signedIn = true;
  const titles = structuredClone(TITLES);
  const anchors = new Map(titles.filter((t) => t.state === 'play').map((t, i) => [`${t.kind}:${t.id}`, { anchors: 9 - i, anchored: i === 1 }]));
  const locker = [
    { id: 1, of: 101, kind: 'movie', season: null, size: 21 * GB },
    { id: 2, of: 105, kind: 'movie', season: null, size: 17 * GB },
    { id: 3, of: 201, kind: 'season', season: 2, size: 21 * GB },
  ];
  const requests = [{ id: 12, of: 202, media_type: 'season', season: 1, state: 'downloading', progress: 64, at: ago(2) }];
  const log = [
    { id: 3, title: 'Rescued: Harbour Nine', body: 'The missing subtitles are in place. Enjoy!', personal: true, kind: 'rescued', link: null, read: false, created_at: ago(3) },
    { id: 2, title: 'Northbound, season 1 is ready', body: 'Your request is aboard. Play it in Jellyfin.', personal: true, kind: '', link: '#/spyglass/series/203', read: false, created_at: ago(20) },
    { id: 1, title: 'Short maintenance on Sunday', body: 'The server restarts at 09:00 and is back within ten minutes.', personal: false, kind: '', link: null, read: true, created_at: ago(70) },
  ];
  const tickets = [
    { id: 4, media_type: 'movie', jellyfin_item_id: 'demo-103', title: 'Low Tide at Midnight', issue: 'missing_subtitles', issues: ['missing_subtitles', 'wont_play'], note: 'No English subtitles in the second half.', status: 'working', created_at: ago(5), updated_at: ago(1) },
  ];
  let spaceAsk = null;
  let showName = true;
  let next = 100;

  const find = (kind, id) => titles.find((t) => t.kind === kind && t.id === Number(id));
  const byId = (id) => titles.find((t) => t.id === id);
  const ids = (t) => ({ tmdb_id: t.kind === 'movie' ? t.id : t.id + 5000, tvdb_id: t.kind === 'series' ? t.id : null });
  const recent = (n) => Math.floor(n / 2); // the share of a title's anchors from the last 7 days
  const play = (t) => (t.state === 'play' ? 'https://example.com/#demo' : null);
  const hit = (t) => ({
    kind: t.kind, title: t.title, year: t.year, overview: t.overview, poster: t.poster, ...ids(t), state: t.state,
    play_url: play(t), app_url: null, estimate: t.kind === 'movie' && t.state === 'request' ? t.sizeGB * GB : null,
    anchorable: t.state === 'play',
    seasons: (t.seasons ?? []).map(([state, episodes], i) => ({
      number: i + 1, episodes, state, estimate: state === 'request' ? episodes * 2.1 * GB : null,
      guessed: false, main_library: false, asked: false,
    })),
  });
  const results = (list) => ok({ hits: list.map(hit), people: [], missing: null, people_first: false, limited: false });
  const sum = (kind) => locker.filter((l) => l.kind === kind).reduce((n, l) => n + l.size, 0);
  const reserved = () => requests.reduce((n, r) => n + (r.reserve ?? 12.6 * GB), 0);
  const free = () => me.budget - sum('movie') - sum('season') - reserved();
  const card = (t) => ({
    kind: t.kind, id: t.id, title: t.title, year: t.year, poster: t.poster, added_by: t.by ?? null, own: t.by === me.name,
    ...(anchors.get(`${t.kind}:${t.id}`) ?? { anchors: 0, anchored: false }), play_url: play(t), app_url: null,
  });

  function request(t, media_type, season, size) {
    if (size > free()) return no(409, `Not enough room in your quarters. This needs ${Math.round(size / GB)} GB and you have ${Math.max(0, Math.round(free() / GB))} GB free.`);
    requests.unshift({ id: ++next, of: t.id, media_type, season, state: 'queued', progress: null, at: ago(0), reserve: size });
    if (season) t.seasons[season - 1][0] = 'added';
    else t.state = 'added';
    return ok({ id: next, state: 'added', title: t.title, estimate: size });
  }

  const userRow = (u) => ({
    id: u.id, name: u.name, role: u.role, budget: u.budget, movies: u.movies, tv: u.tv, reserved: 0,
    open_flares: u.id === 2 ? 1 : 0, last_request_at: ago(u.id * 9), not_in_jellyfin: 0,
    space_request: u.ask ? { id: 1, bytes: u.ask, note: 'Harbour Nine has a lot of seasons.', status: 'waiting', created_at: ago(6) } : null,
  });

  const routes = [
    ['GET /setup', () => ok({ needed: false })],
    ['GET /health', () => ok({ ok: true, app: 'Spyglass demo', guest_drive_online: true })],
    ['GET /me', () => (signedIn ? ok({ name: me.name, role: me.role, jellyfin_id: `demo-${me.id}` }) : no(401, 'Not signed in'))],
    // Any password works. "robin" is the admin; everyone else is a guest.
    ['POST /login', (_p, _q, b) => {
      me = CREW.find((u) => u.name.toLowerCase() === String(b.username).toLowerCase()) ?? CREW[1];
      signedIn = true;
      return ok({ name: me.name, role: me.role, jellyfin_id: `demo-${me.id}` });
    }],
    ['POST /logout', () => ((signedIn = false), done)],
    ['GET /me/server', () => ok({ url: 'https://jellyfin.example.com' })],
    ['GET /me/usage', () => ok({ movies: sum('movie'), tv: sum('season'), reserved: reserved(), budget: me.budget })],
    ['GET /me/space-request', () => ok(spaceAsk)],
    ['POST /me/space-request', (_p, _q, b) => ok((spaceAsk = { id: 1, bytes: b.gb ? b.gb * GB : null, note: b.note ?? '', status: 'waiting', created_at: ago(0) }))],
    ['GET /me/deck', () => ok({ show_name: showName })],
    ['PUT /me/deck', (_p, _q, b) => ok({ show_name: (showName = !!b.show_name) })],
    ['POST /me/events', () => done],
    ['GET /search/server', () => ok([])],
    ['GET /search', (_p, q) => {
      const term = (q.get('q') ?? '').toLowerCase();
      return results(titles.filter((t) => `${t.title} ${t.genres.join(' ')}`.toLowerCase().includes(term)));
    }],
    ['GET /discover', (_p, q) => {
      const shown = q.get('row');
      if (shown === 'movies') return results(titles.filter((t) => t.kind === 'movie').reverse());
      if (shown === 'shows') return results(titles.filter((t) => t.kind === 'series'));
      return results(titles);
    }],
    ['GET /discover/services', () => {
      const newest = [...titles].sort((a, b) => b.year - a.year);
      return ok([['Harbour+', 0], ['Tidewater', 1]].map(([name, n]) => ({ name, hits: newest.filter((_, i) => i % 2 === n).map(hit) })));
    }],
    ['GET /recent', () => ok(titles.filter((t) => t.state === 'play').map(hit))],
    ['GET /picked', () => ok(titles.filter((t) => t.state === 'play').reverse().slice(0, 6).map(hit))],
    ['GET /similar/:kind/:id', () => ok(titles.filter((t) => t.state === 'play').slice(0, 6).map(hit))],
    ['GET /title/:kind/:id', ([kind, id]) => {
      const t = find(kind, id);
      if (!t) return no(404, 'Unknown title');
      return ok({
        ...hit(t), backdrop: t.backdrop, certification: 'PG-13', runtime: t.kind === 'movie' ? 96 + (t.id % 30) : null,
        genres: t.genres, studio: 'Made-up Pictures', running: t.kind === 'series' ? true : null,
        ratings: [{ source: 'imdb', value: 7 + (t.id % 9) / 10 }, { source: 'rottenTomatoes', value: 80 + (t.id % 17) }],
        trailer_url: null, added_by: t.by ?? null,
      });
    }],
    ['GET /estimate', (_p, q) => ok({ bytes: q.get('tmdb') ? (find('movie', q.get('tmdb'))?.sizeGB ?? 12) * GB : 17 * GB })],
    ['POST /requests/movie', (_p, _q, b) => {
      const t = find('movie', b.tmdb_id);
      return t ? request(t, 'movie', null, t.sizeGB * GB) : no(404, 'Unknown title');
    }],
    ['POST /requests/season', (_p, _q, b) => {
      const t = find('series', b.tvdb_id);
      return t?.seasons[b.season_number - 1] ? request(t, 'season', b.season_number, t.seasons[b.season_number - 1][1] * 2.1 * GB) : no(404, 'Unknown title');
    }],
    ['GET /requests', () => ok(requests.map((r) => {
      const t = byId(r.of);
      return { id: r.id, media_type: r.media_type, title: t.title, ...ids(t), season_number: r.season, state: r.state, progress: r.progress, created_at: r.at, estimate: r.reserve ?? 12.6 * GB, play_url: null, app_url: null, poster_url: t.poster };
    }))],
    // Requests are owned too, with nothing on disk yet.
    ['GET /locker', () => ok([...locker, ...requests.map((r) => ({ id: r.id, of: r.of, kind: r.media_type, season: r.season, size: 0 }))].map((l) => {
      const t = byId(l.of);
      return { id: l.id, kind: l.kind, title: t.title, season_number: l.season, size: l.size, play_url: l.size ? play(t) : null, app_url: null, poster_url: t.poster, poster: t.poster, ...ids(t) };
    }))],
    ['DELETE /locker/:id', ([id]) => {
      const i = locker.findIndex((l) => l.id === Number(id));
      const r = requests.findIndex((x) => x.id === Number(id));
      if (r >= 0) return requests.splice(r, 1), ok({ freed: 0 });
      return i < 0 ? no(404, 'Not in your quarters') : ok({ freed: locker.splice(i, 1)[0].size });
    }],
    ['GET /recommendations', () => ok([])],
    ['GET /announcements/unread', () => ok({ unread: log.filter((n) => !n.read).length })],
    ['POST /announcements/read', () => (log.forEach((n) => (n.read = true)), ok({ unread: 0 }))],
    ['POST /announcements/:id/dismiss', ([id]) => (log.splice(log.findIndex((n) => n.id === Number(id)), 1), done)],
    ['GET /announcements', () => ok(log)],
    ['POST /announcements', (_p, _q, b) => (log.unshift({ id: ++next, title: b.title, body: b.body, personal: false, kind: '', link: null, read: false, created_at: ago(0) }), ok({ id: next }))],
    ['GET /tickets/titles', (_p, q) => ok(titles.filter((t) => t.state === 'play' && t.title.toLowerCase().includes((q.get('q') ?? '').toLowerCase())).map((t) => ({ id: `demo-${t.id}`, kind: t.kind, title: t.title, year: t.year })))],
    ['GET /tickets/episodes', () => ok([1, 2, 3].map((n) => ({ id: `demo-e${n}`, season: n < 3 ? 1 : 2, season_id: n < 3 ? 'demo-s1' : 'demo-s2', episode: n, title: `Chapter ${n}` })))],
    ['POST /tickets/:id/dismiss', ([id]) => (tickets.splice(tickets.findIndex((t) => t.id === Number(id)), 1), done)],
    ['GET /tickets', () => ok(tickets)],
    ['POST /tickets', (_p, _q, b) => {
      const item = String(b.item_id);
      const t = byId(Number(item.replace('demo-', '')));
      const kind = t ? t.kind : item.startsWith('demo-s') ? 'season' : 'episode';
      const title = t ? t.title + (kind === 'series' ? ' · All episodes' : '') : `Northbound · ${kind === 'season' ? 'Season' : 'Episode'} ${item.at(-1)}`;
      const issues = b.issues ?? [b.issue];
      tickets.unshift({ id: ++next, media_type: kind, jellyfin_item_id: 'demo', title, issue: issues[0], issues, note: b.note ?? '', status: 'open', created_at: ago(0), updated_at: ago(0) });
      return ok(tickets[0]);
    }],
    ['GET /deck/leaderboard', () => ok(titles.filter((t) => t.state === 'play').map((t) => ({ ...card(t), recent: recent(card(t).anchors) })).sort((a, b) => b.anchors - a.anchors))],
    ['GET /deck/anchors', (_p, q) => ok(Object.fromEntries((q.get('ids') ?? '').split(',').filter((k) => anchors.has(k)).map((k) => [k, { ...anchors.get(k), own: false }])))],
    ['PUT /deck/anchor/:kind/:id', ([kind, id]) => anchor(kind, id, true)],
    ['DELETE /deck/anchor/:kind/:id', ([kind, id]) => anchor(kind, id, false)],
    ['GET /deck', () => ok(titles.filter((t) => t.state === 'play').map((t, i) => ({ ...card(t), added_at: ago(5 + i * 19) })))],
    ['GET /push/key', () => ok({ enabled: false, public_key: '' })],
    ['GET /device/accounts', () => ok(CREW.map((u) => ({ user_id: u.id, name: u.name, image_url: '' })))],
    ['POST /device/switch', (_p, _q, b) => {
      me = CREW.find((u) => u.id === b.user_id) ?? me;
      signedIn = true;
      return ok({ name: me.name, role: me.role, jellyfin_id: `demo-${me.id}` });
    }],
    ['GET /admin/users/:id/tickets', ([id]) => ok(Number(id) === 2 ? tickets : [])],
    ['GET /admin/users', () => ok(CREW.map(userRow))],
    ['PUT /admin/users/:id/budget', ([id], _q, b) => {
      const u = CREW.find((c) => c.id === Number(id));
      u.budget = b.budget;
      delete u.ask;
      return ok({ guest_libraries: true, warning: '' });
    }],
    ['GET /admin/guide', () => ok(guide)],
    ['GET /admin/guide.pdf', () => no(501, 'The demo makes no PDF: that is the backend\'s job.')],
    ['GET /admin/jellyfin-users', () => ok([{ jellyfin_id: 'demo-9', name: 'Juno' }])],
    ['GET /admin/recommendations', () => ok([{ id: 1, media_type: 'movie', title: 'Copper Canyon', note: 'Everyone should see this one.', tmdb_id: 104, tvdb_id: null, state: 'pending', created_at: ago(8), decided_at: null, user_name: 'Theo' }])],
    ['GET /admin/season-asks', () => ok([])],
    ['GET /admin/guest-titles', () => ok([{ media_type: 'movie', tmdb_id: 101, tvdb_id: null, title: 'The Last Lamplighter', owners: ['Marlow'], seasons: [] }])],
    ['GET /admin/estimates', () => ok({ error: 0.11, n: 42, tuned_at: ago(9) })],
  ].map(([key, answer]) => {
    const [method, path] = key.split(' ');
    return { method, answer, match: new RegExp(`^${path.replace(/:\w+/g, '([^/]+)')}$`) };
  });

  function anchor(kind, id, on) {
    const key = `${kind}:${id}`;
    const now = anchors.get(key) ?? { anchors: 0, anchored: false };
    if (now.anchored !== on) anchors.set(key, { anchors: now.anchors + (on ? 1 : -1), anchored: on });
    const after = anchors.get(key) ?? now;
    return ok({ ...after, own: false, total: after.anchors, recent: recent(after.anchors) });
  }

  /** One API call: `path` is what follows /api, query string included. */
  return function handle(method, path, body = {}) {
    const url = new URL(path, 'http://demo');
    for (const route of routes) {
      const found = route.method === method && route.match.exec(url.pathname);
      if (found) return route.answer(found.slice(1), url.searchParams, body);
    }
    return no(501, 'The demo does not do this one.');
  };
}
