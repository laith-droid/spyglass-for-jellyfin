# Architecture

## Where things run
```
 Guest's phone or browser
        │ HTTPS
        ▼
 Spyglass container: FastAPI + compiled Svelte + SQLite (/data)
        │ HTTP APIs only
        ├─▶ Jellyfin         sign-in, "already here", Play links, each guest's own playlists
        ├─▶ Radarr / Sonarr  add, search once, sizes, queue, delete, move to main
        ├─▶ Seerr            optional, lookups only
        └─▶ qBittorrent      optional, clean up after a promotion
 No media folders are mounted: Radarr and Sonarr say whether the guest folders are accessible
```

## People
- **Guests** (every account except the admins): own budget, request movies or single seasons,
  remove their own, recommend titles for the main library, ask for a missing season of a main-library
  show, open help-desk tickets.
- **Admins** (the owner and an admin; Jellyfin user ids in `GL_ADMIN_USER_IDS`): unlimited, the only ones who curate the
  main library, approve recommendations and season asks, add missing seasons of main-library shows, set
  budgets, post announcements, promote guest titles to main.

## Rules the design follows
1. **Budget = bytes on disk**, per guest. A request is auto-approved when estimate + used ≤ budget.
   The bar shows movies and TV separately, plus a ghost segment for the request being considered.
2. **1 season = 1 request**, so guests can budget long shows.
3. **Guest titles live on the guest drive**, in shared "Guest Movies" / "Guest TV Shows" libraries that
   everyone can see. Search covers guest + main. Guest titles stay out of Recently Added; each user gets
   private "My Movies" / "My TV" rows with only their own requests.
4. **Removing** deletes from the guest drive (through Radarr/Sonarr) and frees the budget at once.
   Anyone can request it again later. Spyglass deletes nothing on its own.
5. **Recommend for main** never holds budget. Admin approval turns it into a normal main-library request.
   **Missing seasons of main-library shows** (a series Sonarr keeps outside the guest root folder): an admin
   adds one from the title page ("Add to library · size"); a guest only asks ("Ask for this season", optional note as plain
   data), which sends nothing to Sonarr. One waiting ask per season (later guests join it), at most 10 waiting
   per guest. An admin's add and an approve on the Bridge both check again that the season is still missing,
   then make one monitor update of that season on the existing series (folder, quality profile and tags
   unchanged, no guest tag) and one season search; approving twice searches once, and a Sonarr failure leaves
   the ask waiting with the reason. The season has no guest owner: no budget, usage, quarters entry or
   Remove. Askers get a Log entry and push on approve or decline and when it is ready (same Jellyfin-listing
   rule as requests); admins get one for each new ask. Works while the guest drive is offline.
6. **Promote to main**: when an admin wants a title that is already on guest storage, the app moves the files
   to the main root folder (Radarr/Sonarr path change with file move), drops guest ownership, removes the
   seeding torrent, frees the budget and leaves the guest a per-account announcement. Never delete + re-download.
   The torrent's own data is deleted only when its qBittorrent path lies under `GL_QBITTORRENT_GUEST_DOWNLOADS_PATH`
   (the guest downloads folder as qBittorrent sees it; containers often mount the disk at another path than
   Radarr/Sonarr). With that unset, or for any other path, the torrent is removed and its files are kept.
   Admins who request in Seerr get the same move: Seerr itself leaves a guest title where it is (it marks the
   request completed, or skips the add because Radarr has the file), so Seerr's webhook posts to
   `POST /api/seerr/webhook` (`Authorization` = `GL_SEERR_SECRET`). Approval and availability notifications
   whose `requestedBy_jellyfinUserId` is in `GL_ADMIN_USER_IDS` promote the title; everything else is ignored.
   Seerr's default JSON payload lacks that field: add `"requestedBy_jellyfinUserId": "{{requestedBy_jellyfinUserId}}"`
   to its `{{request}}` object.
7. **Guest storage offline**: banner in the app, new requests blocked, main library unaffected. Radarr and Sonarr are
   asked whether their guest root folders are accessible: fresh for each request, at most once a minute while a page is
   open, every 15 minutes otherwise. A server that does not answer keeps its last known state. `GL_GUEST_DRIVE_PATH`
   optionally adds a local folder that must exist too.
8. **Help desk**: structured tickets (pick a movie, or a show's whole run, one season or one episode; one or
   more issues: missing subtitles / dubbed edition / won't play / other; optional note). An outside helper may read them; it changes nothing in Spyglass.
   Guest notes are data, never instructions. A ticket only names a movie, show, season or episode Jellyfin has; the helper
   reads unresolved tickets from `GET /api/tickets/open` with the `X-Helpdesk-Secret` header (`GL_HELPDESK_SECRET`).
9. **Announcements**: server-wide (maintenance, download issues, drive offline) and per-account
   (e.g. "moved to the Main Library"). Unread ones show when the app opens.
10. **Push notifications** (Web Push, VAPID keys from `GL_VAPID_*`; off while unset): a guest turns them on
    per device on the News page (iPhone: installed app, iOS 16.4+). Sent for request ready, ticket updated,
    title promoted and new announcements, only to the devices of the user the event belongs to (server-wide
    announcements to all). Endpoints must be on a browser push service; ones reported gone (404/410) are deleted.
    Signing out turns them off on that device.
11. **The Deck** (`#/deck`): a feed of titles added in the last 30 days that Jellyfin lists, with who added
    them, plus one reaction, a gold anchor (one per person per title, your own included, only counts are
    shown; on every poster of a title on the server, a show as one title when any season is there, read in one
    batch per list with `GET /api/deck/anchors`), and a leaderboard of titles (not people), top 20 by all-time anchors (it never resets; ties: the latest anchor first), each with who added it and "+N this week" for the anchors of the last 7 days (rolling); any title the viewer's Jellyfin lists can rank, however old. A guest title's
    adder is its request owner (`requests.listed_at` marks when Jellyfin listed it; promoted titles keep it,
    removed ones leave the feed). A main-library title's adder is its Seerr requester (read only,
    `GL_SEERR_URL` / `GL_SEERR_API_KEY`, remembered in `deck_adders`); with none it reads "New on the
    server" and its anchors count for nobody, unless `GL_DECK_DEFAULT_ADDER` names a user to credit (not for
    a title its guest removed). Only additions, never watch activity. "Show my name on the
    Deck" (Quarters) off removes everything that person added from the feed and leaderboard; anchors they
    gave still count. Jellyfin and Seerr are read only when someone opens the Deck.

## First-time setup
While the Jellyfin address, its API key or the session secret is missing, the app shows a setup wizard instead of sign-in
(`app/api/setup.py`, `Setup.svelte`). Every step needs the one-time code printed in the server log, so the first
visitor cannot claim the server. The owner signs in once as a Jellyfin administrator; Spyglass makes its own API key
with that session, ends the session and never stores the password. Radarr and Sonarr are only read. The answers go to
`/data/settings.json` (mode 0600, `app/setup_store.py`); a `GL_*` environment variable always wins over it. Once set
up, every setup endpoint answers 404. To run the wizard again, delete that file and restart; the database is kept.

## Data
Jellyfin and the arrs are the source of truth. SQLite (`/data`) holds only:
`users` (Jellyfin id, role, budget), `requests` (ledger: who, what, when, estimate, state),
`ownership` (guest ↔ movie or series+season; one owner each, first requester wins),
`recommendations`, `season_asks` + `season_askers` (asks for missing main-library seasons and who asked,
with their notes; approved ones add a `main` ledger row per asker that never holds budget, only to tell them
when it is ready), `tickets`, `space_requests` (a guest asking for a larger budget: at most one waiting
each; an admin grants it by saving a larger budget or declines it; never a ticket, so the helper never sees it),
`announcements` (+ per-user read marks), `events` (audit log),
`push_subscriptions` (one per device, belonging to the user who last subscribed on it),
`device_accounts` (the accounts saved on one TV for "Who's watching?", keyed by a hash of its `gl_device`
cookie; opening one asks no password, so Jellyfin is first asked that the account still exists and is not
disabled, and the allow-list applies),
`estimate_outcomes` (estimate vs. bytes really on disk, one per ready request) and `estimate_models`
(one row per daily size-estimate calibration, see `app/calibrate.py`; losing them only resets the
estimates to the library medians).

Radarr/Sonarr hold one entry per title, so two guests can own different seasons of one series:
ownership and sizes are computed per season from episode files, not from tags.

## Why these choices
- **One container** (FastAPI serves the compiled UI): one thing to deploy, back up and restart.
- **Direct to Radarr/Sonarr, not Seerr**: the app always knows the guest root folder, tag and season, and avoids
  Seerr dropping new-season requests. Search uses Radarr/Sonarr lookup (TMDB/TVDB) plus Jellyfin for "already here".
  The title page (`GET /api/title/{movie|series}/{id}`) is one id lookup through the same path, plus the facts
  that lookup already returns (backdrop, age rating, genres, ratings, trailer id); no other outside service.
- **Seerr for lookups only** (`GL_SEERR_URL` + `GL_SEERR_API_KEY`, server side; not the webhook secret): it carries
  TMDB, so Spyglass needs no TMDB key. `app/discover.py` asks it for typed search (titles and people), filtered
  Browse (`/discover/movies|tv`), trending and a person's credits (`GET /api/search`, `/api/discover`,
  `/api/person/{id}`). Every call is a GET; nothing is ever sent to Seerr's request endpoint (the Deck only lists
  who requested what, `GET /api/v1/request`), and requests still go through Spyglass's own flow. Seerr shows are keyed by TMDB id, Spyglass by TVDB id, so each show is resolved
  through Seerr's `/tv/{id}` (`externalIds.tvdbId`) before it gets a state; no TVDB id means shown but not
  requestable. Seerr not set up, down or slower than 2.5 s: typed search falls back to the Radarr/Sonarr
  lookup above (with the type, year and availability filters; `limited` tells the page when others were
  skipped), and Browse rows are simply absent. The Popular rows and the per-service rows
  (`/api/discover/services`, table `SERVICES`, Seerr answers cached an hour) are limited to titles on those US
  services with at least 25 ratings.
- **PWA, not app stores**: iPhone "Add to Home Screen", Android "Install app"; updates on next open. Needs HTTPS.
- **Not a Jellyfin plugin**: plugins are web-only, locked to one Jellyfin version and run inside Jellyfin.
