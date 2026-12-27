<div align="center">

<img src="docs/images/banner.png" alt="Spyglass: requests for Jellyfin, with room for everyone" width="100%">

<br>

[![CI](https://github.com/laith-droid/spyglass-for-jellyfin/actions/workflows/ci.yml/badge.svg)](https://github.com/laith-droid/spyglass-for-jellyfin/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/laith-droid/spyglass-for-jellyfin?color=00a4dc)](https://github.com/laith-droid/spyglass-for-jellyfin/releases)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-4fd1c5)](LICENSE)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-f2c14e)](CONTRIBUTING.md)

**Your friends ask for movies and shows. Spyglass gives each of them their own space on your server,<br>so nobody fills the drive and you don't approve every request by hand.**

[Install](#install) · [Try the demo](#try-it-without-a-server) · [How it works](#how-it-works) · [Contribute](#contribute)

</div>

---

## Why Spyglass

Most request apps count *requests*. Spyglass counts *gigabytes*, because that is what runs out.

Give a friend 100 GB. They search, tap Request, and it downloads. When they are full they remove something they
have finished, and the space comes back at once. You only step in when someone asks for more.

| | |
|---|---|
| **A budget per person** | Each request is sized before it is made, and refused only when it won't fit. |
| **One season at a time** | Nobody has to spend 300 GB to try a long show. |
| **Your library stays yours** | Guest downloads live in their own folder. Guests can only ever remove what is in it. |
| **Promote the good ones** | Move a guest's title into your main library without downloading it again. |
| **A help desk** | Missing subtitles or the wrong language? Guests send up a flare, and the answer lands in their Log. |
| **A shared Deck** | What's new, who brought it aboard, and which titles the crew likes most. |
| **Feels like an app** | Installs on iPhone and Android from the browser, with notifications. No app store. |

<p align="center">
  <img src="docs/images/search.png" width="24%" alt="Search and browse, with posters">
  <img src="docs/images/title.png" width="24%" alt="A title page with a Request button">
  <img src="docs/images/quarters.png" width="24%" alt="Quarters: storage shown as water in a porthole">
  <img src="docs/images/deck.png" width="24%" alt="The Deck: recently added titles">
</p>
<p align="center"><sub>Every title and poster shown is made up for the demo.</sub></p>

## Install

You need **Docker**, **Jellyfin**, **Radarr** and **Sonarr**. Seerr is optional and adds trending titles, a row
for each streaming service, filters and actor pages.

**1. Make a guest folder.** Add a second root folder in both Radarr and Sonarr, for example `/data/guest/movies` and
`/data/guest/tv`. Then add those folders to Jellyfin as their own libraries.

**2. Start Spyglass.** Save this as `compose.yml`, set the path to your guest folder, and run `docker compose up -d`.

```yaml
services:
  spyglass:
    image: ghcr.io/laith-droid/spyglass-for-jellyfin:latest
    container_name: spyglass
    restart: unless-stopped
    ports:
      - "8000:8000"
    volumes:
      - spyglass-data:/data
      - /path/to/guest:/guest:ro   # read-only: Spyglass only checks that the drive is there

volumes:
  spyglass-data:
```

**3. Open `http://your-server:8000`.** A setup wizard connects everything and lets you pick folders and quality from
lists. It asks for a one-time code, which you get with `docker logs spyglass`.

<p align="center"><img src="docs/images/setup.png" width="88%" alt="The setup wizard: connect Jellyfin, Radarr and Sonarr"></p>

That's all. Sign in with your Jellyfin account, open the **Bridge**, and give people space. Everyone starts with
none, you too.

> [!TIP]
> Phones only install web apps and allow notifications over **HTTPS**. Put Spyglass behind your reverse proxy or
> `tailscale serve` *before* you run setup. [docs/install.md](docs/install.md) has examples, plus updates and backups.

**Inviting people:** on the Bridge, **Guest guide** makes a phone-sized PDF with your server's own addresses, for
Tailscale or a normal web address. Share it straight from your phone, and your guests can do the rest.

### Where it runs

Anywhere Docker runs Linux containers. No particular system is required.

| System | Status |
|---|---|
| Linux with Docker (amd64) | Tested on every change |
| TrueNAS | Tested with Docker Compose, not yet as a TrueNAS app |
| Raspberry Pi and other 64-bit ARM | Image published, not tested yet |
| Unraid, Synology | Should work, not tested yet |
| Docker Desktop on Windows or Mac | Not tested yet |

If Radarr, Sonarr and Jellyfin run directly on **Windows** (folders like `D:\media\guest`), Spyglass may not find your
guest libraries in Jellyfin. Got it running somewhere new? [Tell us](https://github.com/laith-droid/spyglass-for-jellyfin/issues/new/choose)
and we'll update this table.

## Try it without a server

The demo runs the whole interface on made-up movies. All it needs is Node 22 or newer.

```bash
git clone https://github.com/laith-droid/spyglass-for-jellyfin.git
cd spyglass-for-jellyfin/frontend
npm ci && npm run demo
```

Open the address it prints. You start as a guest; sign out and sign in as `robin` (any password) to see the admin's side.

## How it works

```mermaid
flowchart LR
    Guest["Guest's phone<br/>(installed web app)"] -- HTTPS --> S["Spyglass<br/>FastAPI + Svelte + SQLite"]
    S -- "sign-in, what's already here" --> J["Jellyfin"]
    S -- "add, size, remove" --> A["Radarr / Sonarr"]
    S -. "trending, people (optional)" .-> E["Seerr"]
```

One container, one SQLite file. Jellyfin, Radarr and Sonarr stay the source of truth, and Spyglass only talks to their APIs.

| Layer | Built with | Where |
|---|---|---|
| Interface | Svelte 5, TypeScript, Vite. No UI framework, no tracking | [`frontend/src`](frontend/src) |
| API | Python 3.13, FastAPI, httpx | [`backend/app`](backend/app) |
| Data | SQLite, plain SQL, numbered migrations | [`backend/app/db.py`](backend/app/db.py) |
| Tests | 730+ backend and 160+ interface tests, all offline | [`backend/tests`](backend/tests), [`frontend/tests`](frontend/tests) |

Read [docs/architecture.md](docs/architecture.md) for the rules behind it, and [docs/design.md](docs/design.md) for the
look, the words and the motion.

### Safety, in short

- Guests sign in with their Jellyfin account. Passwords are never stored or logged.
- Files are only ever deleted through Radarr and Sonarr, and only inside the guest folder.
- It never starts a library-wide search, so your indexers stay happy.
- API keys stay on the server. Found a hole? See [SECURITY.md](SECURITY.md).

## Contribute

Spyglass is small enough to read in an afternoon, and pull requests are welcome.

- **Interface work needs no media server.** `npm run demo` is a complete playground.
- **The backend tests need nothing either.** `cd backend && uv run pytest` runs in about 15 seconds.
- **Not sure where to start?** [CONTRIBUTING.md](CONTRIBUTING.md) lists ideas that would really help.

If Spyglass is useful to you, a ⭐ helps other people find it.

## Credits

Built by [laith-droid](https://github.com/laith-droid) with [Claude Code](https://claude.com/claude-code). It stands on
[Jellyfin](https://jellyfin.org), [Radarr](https://radarr.video), [Sonarr](https://sonarr.tv) and
[Seerr](https://github.com/seerr-team/seerr), and is not affiliated with any of them. The typefaces are
[Nunito](https://fonts.google.com/specimen/Nunito) and [Fredoka](https://fonts.google.com/specimen/Fredoka), under the
SIL Open Font License. Title details and posters come from TMDB and TheTVDB through your own Radarr, Sonarr and Seerr;
Spyglass is not endorsed or certified by TMDB.

[AGPL-3.0](LICENSE): use it, change it, share it. If you let others use a changed version, share your changes too.
Please only download what you have the right to.
