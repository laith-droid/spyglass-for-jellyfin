# Spyglass: theme and design guide

Spyglass is the app friends use to look at what's out there and bring it home. Jellyfin is the jellyfish and
Seerr is the seer. Spyglass sits between them: a seer's tool, used at sea.

## 1. Principles

1. **Nautical in the names, the pictures and the small moments. Plain words for actions and errors.** A friend
   should never have to decode a pun to do something. A button says "Request season 2", not "Hoist the sails".
   **Understandable first, nautical undertones.** The plain caption is the main text; the sea word is a small
   tagline above it ("SAILING" over "Downloading · 40%").
2. **Calm water, not pirates.** No rope fonts, skulls, parrots, treasure maps or "arr" jokes. The tone is a
   quiet harbour at night: deep blue, soft light, slow movement.
3. **It belongs to the Jellyfin family.** Dark background, the Jellyfin blue, poster-shaped cards. Opening
   Spyglass after Jellyfin should feel like walking to the next room, not into a different building.
4. **Your water, your quarters.** Each friend's budget is their own space, and the storage level is always one
   glance away.

## 2. Words

### Navigation (bottom bar)

| Tab | Plain meaning | Icon |
|---|---|---|
| **Spyglass** | Search for anything | spyglass |
| **Deck** | What was added to the server and by whom; gold anchors and a leaderboard | deck planks |
| **Quarters** | My requests and storage (was "My Locker") | porthole |
| **Flare** | Help desk: report missing subtitles, ask for a dub | flare / signal light |
| **Log** | News and announcements (was "News") | open logbook |
| **Bridge** | Admin only (budgets, recommendations, season asks) | ship's wheel |

**Header:** the wordmark only, kept short; it respects the top safe area in the installed app. The friend's name
and **Sign out** are an "Account" line at the bottom of Quarters ("Signed in as <name>" + Sign out), for admins too.

**Bar:** icons 26 px, tap targets at least 44 px, labels stay. The active tab is a filled pill behind the icon
(`--accent` at about 26% opacity, 0.2 s fade, none with `prefers-reduced-motion`) with the icon and label in
`--foam`; inactive tabs stay `--mist`. The bar respects the bottom safe area and the page leaves room under it.

### Request states

Each state has a **tagline** (small badge, the sea word) and a **caption** (the main text, plain
words). The caption is what friends read first: larger, `--foam`, normal weight. The tagline sits above it in
small caps in the state colour. Notifications, screen readers and toasts use the caption only.

| State | Tagline | Caption (main text) | Colour |
|---|---|---|---|
| Queued, not grabbed yet | **Charted** | Looking for a copy | `--mist` |
| Downloading | **Sailing** | Downloading · 40% | `--jelly-blue` |
| Downloaded, Jellyfin does not list it yet | **Docking** | Downloaded, waiting for Jellyfin | `--jelly-blue` |
| Imported, playable | **Boarded** | Ready to watch in Jellyfin | `--kelp` |
| Failed or stalled | **Capsized** | Couldn't find a good copy. We'll keep trying, or send up a Flare | `--coral` |
| Already on the server | **Already Aboard** | Play in Jellyfin | `--sea-glass` |
| Removed by the guest | (gone from the list) | Space freed: 18 GB | — |
| Promoted to the main library | **Stowaway Aboard** | Moved to the main library, your space is back | `--glow` |

### Other moments

| Moment | Copy |
|---|---|
| Guest drive offline | Banner: "The harbour is fogged in. Requests are paused, everything already aboard still plays." |
| Over budget on a request | "Not enough room in your quarters. This needs 24 GB and you have 9 GB free. Remove something to make room." |
| Empty search | "Nothing on the horizon. Try another title or check the spelling." |
| Empty quarters | "Your quarters are empty. Use the Spyglass to find something." |
| Recommend for the main library | Button: "Recommend to the fleet". Plain line: "The admins review it. It doesn't use your space." |
| Missing season of a main-library show (guest) | Button on the title page: "Ask for this season" (the sheet's confirm reads the same). Sheet: "This show is in the main library, so an admin decides. If they say yes, the season goes in the main library and doesn't use your space." with an optional note. Afterwards the season reads "Asked, waiting for an admin". The answer and "ready" arrive in the Log. |
| Missing season of a main-library show (admin) | Button on the title page: "Add to library · size" (the sheet's confirm reads the same). Sheet: "This show is in the main library. Adding the season there doesn't use anyone's space." Waiting asks sit under "Season asks" on the Bridge with Approve and Decline (optional message). |
| First-time setup (instead of sign-in, until the server is set up) | "Set up Spyglass" and the setup code, then four steps with a progress line: "Connect Jellyfin", "Connect Radarr", "Connect Sonarr", "Last details", and "Ready to sail". Plain words only; every error says what to check. |
| Guest guide (admins, "Guest guide" on the Bridge, `#/guide`) | Phone-sized pages with this server's addresses, made into a PDF by the server. A phone opens its share sheet with it, a computer downloads it. Tailscale or a web address, read from Spyglass's own address. It says "your Jellyfin Admin", never a name. |
| Install screen (before sign-in, phones and tablets in a browser) | "Add Spyglass to your Home Screen", then only this device's steps, one at a time, with the real Share / ••• / plus-in-a-square symbols. Quiet "Continue in browser" link, remembered on the device. |
| Welcome guide (after a first sign-in on a device; again from Quarters) | Three cards: "Welcome aboard" with their space, "Get the app to watch on" (Swiftfin on iPhone/iPad, with a note that the Jellyfin app works too but Play only opens the app; Jellyfin on Android, the website on a computer, plus a TV line), "Connect it" with the server address and Copy: on a computer "On this computer, open this address in your browser:", on a phone or tablet "When <app> asks for a server, enter:", then "Sign in with the same username and password you used here." (if the address can't be loaded, only the error shows, not the line above it). Skip at the top right on every card; Skip and Done are remembered on the device. Done on iPhone/iPad sets "Open titles in" to Swiftfin. While this or the install screen is open the page behind is inert, so Tab stays inside; closing either from Quarters puts focus back on the link that opened it. |
| Sign-in | "Welcome aboard". Use the Jellyfin username and password, and say that in the copy. |

**Rule for agents writing copy:** the caption is the main text and must make sense alone, because it is what
screen readers, notifications and error toasts use. The sea word is the tagline: small, optional, never the only
place information lives.

## 3. Colour

Tokens (replace the placeholders in `frontend/src/app.css`). Checked against both backgrounds: every text and
accent colour passes WCAG AA (4.5:1) or better.

| Token | Hex | Use | On `--abyss` |
|---|---|---|---|
| `--abyss` | `#07111c` | page background (deep water at night) | — |
| `--deep` | `#0f1f2e` | cards, sheets, the empty part of the tank | — |
| `--shallow` | `#17304a` | raised surfaces, hover, the nav bar | — |
| `--foam` | `#e6f0f6` | main text | 16.4 |
| `--mist` | `#8ea7ba` | secondary text, legends | 7.6 |
| `--jelly-blue` | `#00a4dc` | primary accent (Jellyfin blue), **movies water** | 6.6 |
| `--sea-glass` | `#4fd1c5` | **TV water**, links in body copy | 10.2 |
| `--glow` | `#b36fd0` | bioluminescence: "new", unread badges, the spotlight on the icon (Jellyfin purple, lifted for contrast) | 5.5 |
| `--coral` | `#ff7a6b` | errors, over budget, destructive actions | 7.5 |
| `--brass` | `#f2c14e` | warnings, the fog banner, spyglass brass in the icon | 11.3 |
| `--kelp` | `#5cc98a` | success ("Boarded") | 9.2 |

Background: a very soft vertical gradient from `--abyss` at the bottom to `#0b1826` at the top, as if light
comes in from the surface. No photos or texture behind content.

## 4. Type

Still being played with; try the options in the real UI before deciding.

- **Wordmark:** Fredoka Bold (700), for "Spyglass" on the sign-in screen and the header only. SIL Open Font
  License 1.1, self-hosted via `@fontsource/fredoka` (latin 700 only; no font CDN, the app should work on a weak
  connection and the PWA caches its shell).
- **Everything else:** something friendlier and more lighthearted than Noto Sans, but still very readable at
  small sizes on a phone. **Nunito** everywhere (headings, taglines, body, Bridge), free and
  self-hosted. Bridge numbers use `font-variant-numeric: tabular-nums`.
- Titles in sentence case. State taglines in small caps (600 weight, 0.7rem, letter-spacing 0.06em).
- Two weights only per family (regular + semibold) to keep the bundle small.

## 5. The water level (storage)

The budget is shown as water filling a container. The same data drives two forms:

### Porthole (top of Quarters)

show only what's used for now (no free-space number).

A round porthole, about 160 px, with a brass rim (`--brass` at 60% opacity, 3 px). It takes on water as the
friend's storage fills.

- Water fills from the bottom, in two layers: **movies** (`--jelly-blue`) at the bottom, **TV** (`--sea-glass`)
  on top of it. The layers are stacked like liquids, not side by side.
- The top surface is a slow sine wave (one cycle every ~6 s, amplitude 3 px), and the water sloshes gently when
  the level changes (fills after a new download, drains after a removal) before settling.
- **A fish swims by every so often:** a small line-drawn fish crosses the porthole once at a random interval
  (roughly every 30–90 s while the page is visible), only inside the water, so it never appears in an empty
  porthole. a tiny jellyfish drifts up now and then instead of the fish (about 1 in 5 appearances; the
  Jellyfin nod), and a stream of bubbles rises when a request is Boarded. Never more than one creature at a time; no animation at all while the page is hidden.
- In the middle, over the water: "**62 GB** used" in `--foam` with a soft text shadow, so it reads over water
  and air. The budget appears only in the legend under it ("of 150 GB").
- Under the porthole: a two-line legend with the coloured dots for Movies and TV.
- With `prefers-reduced-motion`: flat water, no sloshing, no fish.
- Build it as one inline SVG with CSS/`requestAnimationFrame` animation, no animation library, to stay light.

### Depth gauge (everywhere else)

The existing horizontal `StorageBar`, restyled as a tank seen from the side: rounded ends, the same two water
colours, a 2 px lighter line on top of each segment as the surface.

- **Incoming tide (the ghost segment):** when a request is being considered (confirm sheet), its estimated size
  shows as white-on-blue diagonal hatching after the current water, with a dashed "high-water mark" line where
  the level would end up. If it would overflow, the hatching turns `--coral` and the confirm button is disabled
  with the plain reason.
- **Over budget** (can happen when a file is bigger than estimated): water at the brim, the rim turns
  `--coral`, legend "Over by 4 GB. New requests are paused until you free space."
- **Freeing space:** after a removal, the water drains to the new level over ~600 ms, with "18 GB freed" next to
  it.

## 6. Screens

### Spyglass (search)

a search box, a closed-by-default "Filters" button and nothing else above the fold. No "what others
are watching": each friend's view is siloed. (Browse rows of public TMDB trending and popular
titles, people pages and filters are welcome; they say nothing about other guests.) Below the box, the faint
spyglass illustration and the line "Search for a movie, show or actor", then the Browse rows Trending, Popular movies and Popular shows,
then one row per streaming service, movies and shows together, newest first (Picked for you and Recently added are Deck only). With a filter set and nothing typed, the rows give way to one list of matches.
A person (actor or director) comes back above the results as a round photo, name and "known for"; tapping it
opens their page (`#/spyglass/person/<id>`): their titles, newest first, as the usual cards. Results
appear as poster cards. A show's card has a Seasons button (the title page) where a movie has its action; a
title that is not downloaded yet (or only a Coming Soon stand-in) shows an outlined, non-playing Requested. The state is a small round badge in the
poster's top-right corner: a check (sea-glass) for on the server, a clock (brass) for requested or waiting.
Its words ("On the server", "Requested, on its way") are the badge's `title` and `aria-label`, never whose
request it is. Under the poster: the title on one line (ellipsis) and "year · Movie/TV". At most one button,
in a slot of fixed height so every card is the same height: Play when aboard, "Request · 9.4 GB" for a
movie that can be requested, otherwise none. Tapping the poster opens the title page; for a show that is
how you reach its seasons (no "Seasons" button). The badge is static, so there is no motion to reduce.

### Title page

Tapping a poster or title in Spyglass (or Enter on it) opens a page for that one movie or show at
`#/spyglass/movie/<TMDB id>` or `#/spyglass/series/<TVDB id>`. Full page on a phone, one centred column on a
computer. Top to bottom:

- **Back** (plain button). Back, the browser's Back and the phone's back gesture all return to the same
  results, search text and scroll position without searching again, with focus on the poster that opened
  the page. Opened from a link or after a reload, Back goes to an empty Spyglass.
- **Hero:** the wide backdrop at full brightness (only a light scrim), edge to edge on a phone, fading into
  the page background at the bottom; with no backdrop, a soft gradient from the theme's `--shallow`. The
  poster overlaps the backdrop's lower edge, and the title, facts, ratings, state and main action sit beside
  it, so the action is visible without scrolling on a 390×844 phone. Images fade in (0.3 s) unless
  `prefers-reduced-motion` is set. Focus moves to the title when the page opens.
- **Facts** on one line, separated by `·`, each only when known: year, age rating, runtime ("2 h 35 min") or
  the number of seasons, up to three genres, studio or network, and for shows "Still running" or "Ended".
- **Ratings** on one compact line, each named: "IMDb 8.0 · RT 83% · Metacritic 74" (IMDb and TMDB out of 10,
  Rotten Tomatoes as a percentage, Metacritic out of 100; screen readers hear the full name). It wraps only
  on very narrow screens. Missing or zero ones are hidden. Show ratings are left out: Sonarr's lookup gives
  one number without saying whose it is.
- **State and main action:** one short line ("Aboard · On the server": tagline, then caption), directly
  above Play (the same Swiftfin, Jellyfin app or website choice as the cards), "Request · 9.4 GB" for a
  movie, or for a show not on the server "Pick a season below."
  Movies with a trailer get "Watch trailer", a plain link out to YouTube (never an embedded player).
  The page keeps room under it for the bottom navigation plus the device's safe area.
- **Description**, in full.
- **Seasons** (shows): one row per season, specials left out: "Season 2", the episode count only when Sonarr
  really knows it (never a guess), and that season's state or action: "Request · about 12 GB", "Add to
  library · about 12 GB", "Ask for this season", "Asked, waiting for an admin", or Aboard / Charted with their caption.

Anything unknown is simply left out: no empty labels, no placeholder images, and an image that fails to load
disappears. A title the databases don't know says "This title could not be found." A lookup that is down says
so with Retry; Search itself keeps working. Requests made on the page show on the result cards under it too.

### Quarters

Porthole at the top (section 5), then **Your titles**: one list, each movie or season once, in the order Sailing →
Docking → Charted → Capsized → Boarded. A card has the poster, the title, tagline and size on one line, the plain
caption, a progress bar while downloading, and Remove. The size is what is on disk; before that it reads
"about 9 GB", what was set aside. Removing a title still on its way cancels the request, and the sheet says so. A
request whose add failed has no Remove. On phones the name uses the card's full width, with Remove beside the status.

A title Jellyfin lists for the friend is a link with a small `›`: it opens that exact movie or season like "Play in
Jellyfin" (Swiftfin or the website, "Where do you watch?" when nothing is chosen yet; a season Jellyfin does not
list on its own opens its show). A title still downloading or not listed yet stays plain text, and so does every
title while Jellyfin is down.

Cards start with a **small poster thumbnail** (40 × 60). Its size is reserved so rows never jump; the image fades in
as it loads. It is Jellyfin's poster (`poster_url`) once listed, before that the one Radarr or Sonarr knows
(`poster`). No poster, or the image fails: a neutral placeholder of the same size with the state's icon.

### Log

Entries are grouped by day under small muted headings ("Today", "Yesterday", "Dec 9"; the year only when it is
not this year). **Unread** entries keep the `--glow` edge and get a small `--glow` dot before the tagline.
**Read** entries are quiet: no glow, no filled card, muted (`--mist`) title and text, plus Dismiss.

### Flare (help desk)

The one playful screen. - **While filling in the form:** a small dinghy / lifeboat bobs on a calm sea along the bottom third of the
  screen, behind the form (form on a `--deep` card at 92% opacity so text stays readable). Steps: pick the
  title; for a show, "Which part?" (Whole show, the default; One season; One episode); tick one or more
  problems under "What's wrong?" (Missing subtitles, Want a dubbed edition, Won't play, Something else;
  none ticked at first, and Send stays off with "Tick at least one problem to send."); optional note.
- **On Submit:** the form card slides down, a flare shoots up from the dinghy with a thin smoke trail, bursts
  into a bright `--coral`/`--brass` point high in the sky, and the caption reads **"Flare sent"** with the plain
  line "We'll look at it. You'll see the answer in your Log." About 1.5 s; reduced motion = a static burst.
- **The flare keeps burning until it's addressed:** the Flare tab shows the friend's open flares as small
  burning points in a night sky above the dinghy (one per open ticket, gently flickering), each tappable for
  its status caption ("Waiting for a look", "Searching for subtitles"). The tab icon gets a small
  `--coral` dot while any flare is open.
- **When it's resolved** (fixed, can't fix, or answered), that flare fades out and the verdict is posted to the
  friend's **Log** as a per-account entry, e.g. tagline RESCUED / caption "Subtitles added to Severance S2",
  or tagline LOST AT SEA / caption "No English dub exists for this title yet". Plain caption first, as always.

### Bridge (admin only)

efficient and analytical, not playful. It has to scale to many accounts and give a clear view.

- **Fleet list:** one row per account, sorted by % used (highest first), searchable/filterable by name.
  Each row: account name, a slim nautical iCloud-style bar (same water colours, movies + TV segments, a thin
  brass tick at 90%), "62 / 150 GB", count of open flares, and last request date. Over-budget rows get a
  `--coral` bar and float to the top.
- **Totals strip** above the list: guest drive used / free, number of accounts, open flares, pending
  recommendations. Numbers only, no porthole, no animation. On a phone it is two compact rows of three small
  stats (label above number, no boxes), so the Fleet list starts near the top.
- **Open an account** (tap the row) → a detail page with admin options that apply only to that user: budget,
  their requests with remove/promote, their flares, their Log (post a per-account notice), enable/disable.
- **Recommendations queue** and **server-wide announcements** are separate Bridge sections.
- No creatures, waves or ripples on the Bridge; a static water surface line on the bars is the only nautical
  touch. Desktop width gets a table; phone width gets the same rows stacked.

### TV mode (Fire TV)

The same app with a 10-foot layout, on when the user agent names a Fire TV model (`AFT…`), or with `?tv=1`
(`?tv=0` turns it off; the choice is remembered on the device). Off, nothing changes. Styles are all in
`frontend/src/tv/tv.css` under `html.tv`.

- A rail of icons on the left: Search, Home (Spyglass browsing), Deck, Quarters, Flare, Log, and the
  profile picture at the bottom (Switch account). No header and no Bridge (admin stays on the phone). The open
  page's icon stays marked. Search and Home are both the Spyglass page: Search puts focus in the box, Home
  empties it and starts on the first poster.
- Left from a left-most control goes into the rail, which slides open to show the labels while the page dims.
  Right (or picking the open page) returns to exactly where focus was; picking another page starts on its
  first control. Up and down never lead between the page and the rail.
- 5% safe area on every edge. 1rem is 24 px at 1080p. Poster rows scroll sideways.
- No text under 24 px at 1080p; new smaller text goes on the floor list in `tv.css`.
- The text boxes (Search, and Flare's "Search the library" and note) open the Fire TV keyboard on Select only, never
  when the D-pad moves onto them. Done, Next or Back closes it and leaves focus on the box. The letter grid stays
  under the Search box for quick edits.
- A button that is not ready yet still takes the remote's focus (`aria-disabled`, not `disabled`), and says what
  is missing. Pressed, it goes there. So far: Flare's "Send up a flare".
- Arrows move to the nearest control that way, Select activates. Focus is a light ring with a glow and a
  slight lift, never colour alone, and is never left on nothing.
- **Quarters** is a slim storage strip (bar, numbers, "Ask for more space") over a wall of posters with a fixed
  number across: 5, or 4 on screens below 1080p. No hero, so the posters get the screen. The remote starts on the
  first poster, and every title can be reached. Movie or season and the size are under the poster; a title not
  ready yet says so over its foot ("Downloading 42%", with a bar). Select opens the title page. Nothing can be
  removed on a TV: one line says "Remove titles on your phone or computer."
- **Flare** puts the form on the left and the scene over "Your flares" on the right, so an empty form fits one
  screen. **Log** starts on the newest entry and moves entry by entry; Down from an entry reaches its Dismiss.
- Back goes one level up: sheet or dialog, title or person page, page, rail, then "Close Spyglass?" (Cancel
  focused). Only Close leaves. The TV shell calls `window.spyglassBack()`: true means Spyglass handled it,
  false (only after Close) means the shell may close.
- **Who's watching?** comes first, every time TV mode opens: the accounts saved on this TV (profile picture,
  else initial, and name) and **+ Add account**. Selecting one goes straight in; no password. **Switch account**,
  at the bottom of the rail, returns there. **Manage** removes a saved account from this TV (two presses), and
  Sign out on a TV forgets that account too. Accounts unused for 180 days drop off.
- **Add account** shows a Jellyfin Quick Connect code: "On your phone, open Jellyfin → Settings → Quick Connect
  and enter this code." Codes last 5 minutes. "Sign in with password" is the fallback.
- **Hero:** the top 45% of Home (browsing) and Deck shows the focused title: backdrop, name, year,
  rating, two lines of summary and "Added by <name>" (only for titles on the server). It stays put while the
  rows scroll under it, at a fixed height; it changes once focus rests (~120 ms), and the old picture stays
  until the next one is ready, then they crossfade (~250 ms).
  Further down it is a slim band, and the row leaving under it fades out. On Home, **Filters** sits over the
  hero's top left corner (not in the slim band), so it is always there and nothing moves when it takes focus.
- **Posters have no buttons** (anywhere in TV mode): Select opens the title page. The cover carries a gold
  anchor with its count (only above zero) and the Requested clock; neither can be focused. Anchoring is on
  the title page. The focused poster grows with a glow.
- **Title page:** one screen over the backdrop. Title block top-left (title, facts, ratings, "Added by <name>",
  three lines of description). The name takes at most two lines, smaller when long. Under it (beside it for a title on the server, so all stay above "More like this") a column of buttons, in this order: Play (focused first; or a still
  "Requested"), Request or Seasons, **Gold anchor** with its count (the only place a TV anchors), Watch
  trailer. A show's seasons are a list on the right that scrolls by itself: Right from the column goes in,
  Left comes back, and each season shows its state or its own Request. No Back button (the remote has one);
  Back returns to the same poster in the same row. It comes in with a short fade and slide (~200 ms), not
  with reduced motion.
- **Loading:** Home shows the rows saved from last time at once and refreshes them; a row not there yet holds
  its place with a skeleton, so the order is fixed and nothing jumps. The app opens from the cached shell, so a
  release shows one launch later.
- **Deck** is three rows, no switches: Picked for you, Top 10 (all-time anchors, big rank numerals, "+N this week" on the cover), New on the server.
- Play (on the title page) opens the Jellyfin Android TV app, never
  Swiftfin or the website, and never asks where to watch. A note at the bottom says "Opening Jellyfin. Look
  for <title>.", since the app may open on its home screen.

## 7. Shapes, cards and icons

- **Posters:** 2:3, 8 px radius, same as Jellyfin. The state badge sits bottom-left on the poster, on a
  `--abyss` pill at 85% opacity.
- **Sheets:** confirm and detail views slide up from the bottom (mobile first) with a 16 px top radius and a
  short grab handle.
- **Icons:** a single line-icon set (1.75 px stroke, rounded caps), e.g. Lucide, which has `telescope`, `anchor`,
  `ship-wheel`, `life-buoy`, `flag`, `waves`. Don't mix icon sets.
- **Skeleton loaders:** a shimmer that moves left to right like light under water (`--deep` → `--shallow` →
  `--deep`), not the default grey pulse.

## 8. App icon and splash

The view through the lens, is the app icon and logo. Its outer brass ring
(radius 204 of 256) sits inside the maskable safe zone (radius 205), so the same art works as the maskable
icon. A porthole is the Quarters tab icon. Source: `frontend/public/icons/icon.svg`.

- **Icon:** looking through the spyglass: a near-black surround, a round brass-ringed view of a
  night sea with a crescent moon, a teal horizon wave with moonlight on the water, and a glowing purple
  jellyfish below the surface. Small brass sight marks at the four points of the ring. Reads at 48 px.
- **Manifest:** `name` "Spyglass", `short_name` "Spyglass", `theme_color` `#07111c`, `background_color`
  `#07111c`.
- **Splash / sign-in:** the wordmark over the gradient, with the porthole empty and a slow wave at the bottom of
  the screen.

## 9. Motion

- Everything slow and soft: 200–300 ms, ease-out. The only continuous movement is the water surface.
- Requests moving to "Boarded" get one gentle ripple on the poster (an expanding ring, 600 ms). No confetti.
- **Loading:** lists and pages fade in over 180 ms (`.fade-in`), and posters fade in as their image loads inside
  a box whose size is already reserved (no layout jump). None of it with `prefers-reduced-motion`.
- `prefers-reduced-motion`: no waves, no ripples, instant drains. Fades are allowed.

## 10. Notifications (Web Push)

Plain first, sea word optional, never more than one emoji (⚓ only for "ready"):

- "⚓ Dune: Part Two is ready to watch"
- "Severance season 2 couldn't be found yet. We'll keep trying."
- "Notice from the admins: maintenance tonight 11 pm–midnight"

## 11. Still to decide

- Whether Jellyfin's purple–blue gradient appears anywhere (e.g. the active tab indicator) to make the family
  link explicit.
- Fish details: line drawing vs. silhouette.
- Light mode: none planned (Jellyfin is dark-first).
