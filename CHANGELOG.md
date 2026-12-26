# Changelog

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
