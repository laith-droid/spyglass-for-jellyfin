// The demo's library: every title, person and picture here is made up.

const GB = 1e9;

/** A flat, paper-cut poster drawn from a palette and one motif. */
function art(title, [sky, glow, far, near, ink], motif, w = 400, h = 600) {
  const scenes = {
    moon: `<circle cx="285" cy="165" r="62" fill="${glow}"/><circle cx="262" cy="150" r="56" fill="${sky}"/>`,
    sun: `<circle cx="200" cy="255" r="98" fill="${glow}"/><g stroke="${sky}" stroke-width="7"><path d="M90 270h220M90 296h220M90 322h220"/></g>`,
    lighthouse: `<path d="M206 170L-40 60V250Z" fill="${glow}" opacity=".28"/><path d="M188 200h44l16 230h-76z" fill="${ink}"/><path d="M183 262h55l5 52h-64z" fill="${glow}"/><path d="M184 160h52v40h-52z" fill="${glow}"/><path d="M176 160l34-30 34 30z" fill="${ink}"/>`,
    city: `<circle cx="120" cy="170" r="46" fill="${glow}"/><g fill="${ink}" opacity=".55"><path d="M30 260h60v220H30zM150 210h70v270h-70zM270 240h50v240h-50z"/></g><g fill="${ink}"><path d="M85 310h70v170H85zM215 290h60v190h-60zM320 300h60v180h-60z"/></g><g fill="${glow}"><path d="M100 330h10v14h-10zM125 330h10v14h-10zM100 360h10v14h-10zM230 312h10v14h-10zM252 340h10v14h-10zM335 322h10v14h-10zM356 350h10v14h-10z"/></g>`,
    trees: `<circle cx="200" cy="190" r="72" fill="${glow}"/><g fill="${ink}"><path d="M70 480l58-250 58 250zM205 480l66-300 66 300zM310 480l45-190 45 190z"/></g>`,
    rocket: `<circle cx="92" cy="130" r="38" fill="${glow}" opacity=".8"/><path d="M200 130c42 46 50 120 38 200h-76c-12-80-4-154 38-200z" fill="${ink}"/><circle cx="200" cy="225" r="20" fill="${glow}"/><path d="M164 292l-38 62 42-18zM236 292l38 62-42-18z" fill="${near}"/><path d="M178 334h44l-22 78z" fill="${glow}"/>`,
    door: `<path d="M120 440V250a80 80 0 01160 0v190z" fill="${ink}"/><path d="M150 440V256a50 50 0 01100 0v184z" fill="${glow}"/><path d="M150 440l-70 110h240l-70-110z" fill="${glow}" opacity=".3"/>`,
    boat: `<circle cx="290" cy="150" r="44" fill="${glow}"/><path d="M196 200v170h-96zM210 230v140h78z" fill="${ink}"/><path d="M84 384h230l-38 48H122z" fill="${ink}"/>`,
  };
  const lines = title.split('|');
  const text = lines
    .map((line, i) => `<text x="200" y="${548 - (lines.length - 1 - i) * 40}" font-size="${line.length > 12 ? 31 : 37}">${line}</text>`)
    .join('');
  const hills = `<path d="M0 420Q90 350 190 410T400 380V600H0z" fill="${far}"/>`;
  const front = `<path d="M0 480Q120 430 230 474T400 455V600H0z" fill="${near}"/>`;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${w > h ? '0 90 400 225' : '0 0 400 600'}" width="${w}" height="${h}"><defs><linearGradient id="s" x2="0" y2="1"><stop stop-color="${sky}"/><stop offset="1" stop-color="${far}"/></linearGradient><linearGradient id="f" x2="0" y2="1"><stop stop-opacity="0"/><stop offset="1" stop-opacity=".62"/></linearGradient></defs><path fill="url(#s)" d="M0 0h400v600H0z"/>${hills}${scenes[motif]}${front}<path fill="url(#f)" d="M0 400h400v200H0z"/>${w > h ? '' : `<g fill="#fff" text-anchor="middle" font-family="Nunito,system-ui,sans-serif" font-weight="800" letter-spacing="1.5">${text}</g>`}</svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

const P = {
  night: ['#122447', '#f6d58a', '#1f4a73', '#0d2c4a', '#07162a'],
  dusk: ['#5b2a5e', '#ffb36b', '#a3476a', '#5a2450', '#2b1032'],
  ember: ['#7a2318', '#ffd07a', '#c4532d', '#6b1f1a', '#2d0c0f'],
  moss: ['#1d4a44', '#e9e3a5', '#2f7a5f', '#17433c', '#0a2523'],
  ice: ['#7fb6d3', '#ffffff', '#4d89ad', '#25587b', '#12334d'],
  plum: ['#2c1c4f', '#e58bd0', '#573a8c', '#2a1a52', '#130b2a'],
  sand: ['#e0a458', '#fff1c9', '#c47a3c', '#87482a', '#3f1f17'],
  sea: ['#0d5c75', '#ffe39b', '#1590a1', '#0a4a63', '#052a3c'],
};

const row = (kind, id, title, year, palette, motif, state, genres, overview, extra = {}) => ({
  kind, id, title: title.replaceAll('|', ' '), year, state, genres, overview, sizeGB: 12,
  poster: art(title, P[palette], motif), backdrop: art(title, P[palette], motif, 1280, 720), ...extra,
});

export const TITLES = [
  row('movie', 101, 'The Last|Lamplighter', 2024, 'night', 'lighthouse', 'play', ['Drama', 'Mystery'], 'On the night the harbour goes electric, the man who lights its lamps finds one that will not go out.', { by: 'Marlow' }),
  row('series', 201, 'Harbour|Nine', 2022, 'sea', 'boat', 'play', ['Crime', 'Drama'], 'Nine berths, one missing ferry, and a harbourmaster who remembers every boat but that one.', { by: 'Ines', seasons: [['play', 8], ['play', 8], ['request', 10]] }),
  row('movie', 102, 'Paper|Satellites', 2025, 'plum', 'rocket', 'request', ['Science Fiction', 'Family'], 'Two sisters fold a satellite out of old maps. It works, and something answers.', { sizeGB: 14 }),
  row('movie', 103, 'Low Tide|at Midnight', 2023, 'dusk', 'sun', 'play', ['Thriller'], 'Once a year the sea pulls back far enough to walk to the island. This year someone walks the other way.', { by: 'Theo' }),
  row('series', 202, 'The Quiet|Orchard', 2024, 'moss', 'trees', 'added', ['Drama'], 'Three generations, one orchard, and a harvest nobody agrees on.', { seasons: [['added', 6], ['request', 6]] }),
  row('movie', 104, 'Copper|Canyon', 2021, 'sand', 'sun', 'request', ['Western', 'Adventure'], 'A surveyor is paid to draw a road through a canyon that keeps moving.', { sizeGB: 9 }),
  row('movie', 105, 'Neon|Monsoon', 2025, 'plum', 'city', 'play', ['Action', 'Science Fiction'], 'The rain has not stopped for a hundred days, and the courier with the off switch is late.', { by: 'Marlow' }),
  row('series', 203, 'Northbound', 2023, 'ice', 'moon', 'play', ['Adventure', 'Drama'], 'A train, a frozen line, and forty strangers who each packed for a different journey.', { by: 'Suki', seasons: [['play', 10], ['request', 10]] }),
  row('movie', 106, 'The Clockmaker’s|Door', 2022, 'ember', 'door', 'play', ['Fantasy', 'Mystery'], 'Every clock in the shop is wrong by the same eleven minutes, and so is the door behind them.', { by: 'Ines' }),
  row('movie', 107, 'Salt &amp;|Starlight', 2024, 'sea', 'moon', 'request', ['Romance'], 'A lighthouse cook and a radio astronomer share one very small island.', { sizeGB: 11 }),
  row('series', 204, 'Signal|House', 2025, 'dusk', 'lighthouse', 'request', ['Mystery', 'Science Fiction'], 'Every radio on the coast picks up tomorrow’s weather. Then it picks up tomorrow’s news.', { seasons: [['request', 8]] }),
  row('movie', 108, 'A Fox in|December', 2023, 'ice', 'trees', 'play', ['Animation', 'Family'], 'A fox who has never seen snow agrees to guard it until spring.', { by: 'Suki' }),
].map((t) => ({ ...t, title: t.title.replace('&amp;', '&') }));

export const CREW = [
  { id: 1, name: 'Robin', role: 'admin', budget: 500 * GB, movies: 96 * GB, tv: 61 * GB },
  { id: 2, name: 'Marlow', role: 'guest', budget: 100 * GB, movies: 38 * GB, tv: 21 * GB },
  { id: 3, name: 'Ines', role: 'guest', budget: 100 * GB, movies: 17 * GB, tv: 44 * GB, ask: 50 * GB },
  { id: 4, name: 'Theo', role: 'guest', budget: 50 * GB, movies: 12 * GB, tv: 0 },
  { id: 5, name: 'Suki', role: 'guest', budget: 100 * GB, movies: 9 * GB, tv: 52 * GB },
];
