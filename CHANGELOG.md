# Changelog

## 1.20.2 (2027-01-02)

- **Security:** updated the image library Pillow to 13.1.0, which fixes CVE-2026-137940 and other flaws. Spyglass uses it
  only for its own two pictures in the guest guide PDF, so earlier versions were not exposed. Update as usual

## 1.20.1 (2027-01-02)

- Fixed on TV: Select opens the TV's keyboard in the search box, in Flare's title box and in its note. On a Fire TV
  nothing opened, so a flare could not be filled in
- Fixed on TV: the remote reaches "Send up a flare" every time. Pressed too early, it goes to what is missing

## 1.20.0 (2026-12-31)

- Changed: Quarters shows each title once. Requests and Aboard are one list with the status, the size and Remove
  together, and titles on their way have a poster too
- Changed: removing a title that is still on its way says that it cancels the request
- New on TV: Quarters is a wall of posters, 5 across, or 4 on screens below 1080p. Every title can be reached with the
  remote, and nothing can be removed on a TV
- New on TV: Flare fits one screen, with the form beside your flares, and the Log moves message by message
- `GET /api/requests` adds `estimate`, and `GET /api/locker` adds `poster`

## 1.19.0 (2026-12-30)

- Fixed: moving a guest title to the main library no longer says a seeding torrent was left in place when no download
  client is set up. Spyglass had not checked, and often there was no torrent
- New: the message after a move says that Jellyfin can take a minute or two to show the title in its new place
- Changed: messages in the app say "download client" and no longer name one
- Changed: on the Deck's leaderboard, a new anchor drops into place, the count ticks up, and the top 3 stand out in brass

## 1.18.0 (2026-12-28)

- **Security:** Docker reads `GL_X=   # note` as the value `# note`, so an unchanged copy of the old `.env.example`
  used as an `env_file` set the session secret and others to text anyone can read. Spyglass now ignores such values, and
  the example keeps its comments on their own lines. **If you use a copy of `.env.example`:** update, and check that
  `GL_SESSION_SECRET` is empty (the setup wizard makes one) or your own long random text. Everyone signs in again once.
  The compose file in the README does not use `.env` and is not affected
- Changed: Spyglass now asks Radarr and Sonarr whether the guest folders are accessible, and pauses requests while one
  is not. Before, it only checked that its own `/guest` mount existed
- The `/guest` mount is no longer needed. **Removing it?** Also remove `GL_GUEST_DRIVE_PATH` from your environment if you
  set it. Keeping both works as before
- `GET /api/health` answers `guest_drive_online: null` until the state is known, for example right after a start
- Setup says that your server's app page also shows the log with the setup code

## 1.17.0 (2026-12-28)

- New: a flare can be about a whole show or one season, not only a movie or a single episode
- New: one flare can name several problems at once, and there is a new one: "Won't play"
- Flares sent before the update are kept. `GET /api/tickets/open` keeps its old fields and adds `issues`

## 1.16.0 (2026-12-27)

First published as 1.1.0 the same day. The number jumped so that public releases carry the same version as the copy
they are made from; the code is the same.

- New: a row for each streaming service (Netflix, Apple TV, Disney+, HBO Max, Prime Video, Hulu, Peacock, Paramount+)
  under the Popular rows, newest first. Needs Seerr. The services and the region (US) are one table in
  `backend/app/discover.py`
- Changed: Popular movies and Popular shows now list titles that are on one of those services in the US and have at
  least 25 ratings, instead of the worldwide list
- Changed: the Deck's leaderboard is an all-time total that never resets. Titles anchored in the last 7 days show
  "+N this week"
- A request shows at once on every copy of that title on the page
- TV mode: Select on a search box opens the TV's own keyboard; rows are remembered and loaded ahead, and pictures fade
  into each other; long titles, rank numbers and the Filters button are no longer cut off

## 1.0.2 (2026-12-26)

- Fixed: "Save as PDF" in the guest guide did nothing in the app on an iPhone's home screen. Spyglass now makes the PDF
  itself: phones open the share sheet, computers download it.
- Setup wizard on phones: long quality profile names are readable, and the HTTPS note agrees with the error below it

## 1.0.1 (2026-12-26)

- Fixed: copying `.env.example` unchanged and finishing setup over plain http left nobody able to sign in. The two
  lines that caused it are now commented out, and setup stops with a clear message when `GL_COOKIE_SECURE=true` is set
  but Spyglass is opened over http.
- README: where Spyglass runs, and what has been tested

**Already locked out on 1.0.0?** Remove `GL_COOKIE_SECURE` from your `.env` (or set it to `false`), then run
`docker compose up -d`. Your setup is kept.

## 1.0.0 (2026-12-26)

First public release.

- Requests with a storage budget per guest, for movies and single TV seasons
- Setup wizard in the browser: no settings file needed
- Guest guide: a PDF with your server's addresses to send to the people you invite
- Help desk (Flare), announcements (Log), the Deck with its leaderboard, and admin tools (Bridge)
- Installable on iPhone and Android, with notifications, and a TV mode for the living room
- Demo mode for trying the interface without a server
