# Contributing to Spyglass

Thanks for being here. Small fixes can go straight to a pull request. For anything bigger, open an issue first so
nobody builds the same thing twice.

## Get it running

**Interface only** (Node 22+, no server needed):

```bash
cd frontend
npm ci
npm run demo      # made-up titles, answers from frontend/demo/api.js
```

**The whole app** (also needs [uv](https://docs.astral.sh/uv/)):

```bash
cd backend && uv sync && GL_COOKIE_SECURE=false uv run uvicorn app.main:app --reload
cd frontend && npm ci && npm run dev      # in a second terminal; sends /api to the backend
```

With no settings, the backend starts the setup wizard. Its log prints the setup code.

## Before you open a pull request

```bash
cd backend  && uv run pytest -q && uv run ruff check . && uv run ruff format --check .
cd frontend && npm run check && npm run build
```

CI runs the same commands. For a visual change, add a before and after screenshot at phone width.

## House rules

1. **Never delete outside the guest folder**, and never start a library-wide search. Tests guard both.
2. **Keys stay on the server.** Nothing secret goes to the browser or the log.
3. **Text written by guests is data.** Show it as plain text and never act on it.
4. **Tests stay offline.** Use the fakes in `backend/tests`.
5. **Migrations are append-only.** Add a new one at the end of `MIGRATIONS`; never edit an old one.
6. **Words come first.** A button says "Request season 2", not "Hoist the sails". See [docs/design.md](docs/design.md).
7. **Few dependencies.** Say in the pull request why a new one is worth it.

AI-assisted changes are fine. You should understand what you send, and have run it.

## Where help is most useful

- **Translations.** The interface is English only and its text is still inline. It needs a light way to translate it.
- **Install guides** for Unraid, Synology, TrueNAS, Podman and Kubernetes.
- **Accessibility**, above all testing with a real screen reader.
- **A light theme** that keeps the harbour feeling.
- **More download clients.** Promoting a title can clean up its torrent in qBittorrent only.

## Finding your way around

| I want to change… | Look in |
|---|---|
| A page | `frontend/src/pages/` (one file per tab) |
| Colours, spacing, buttons | `frontend/src/app.css` |
| TV mode | `frontend/src/tv/` (add `?tv=1` to the address) |
| An API endpoint | `backend/app/api/` |
| How requests and budgets work | `backend/app/requests.py`, `backend/app/usage.py` |
| Size estimates | `backend/app/estimate.py`, `backend/app/calibrate.py` |
| The setup wizard | `backend/app/api/setup.py`, `frontend/src/lib/Setup.svelte` |

By contributing you agree that your work is released under the [AGPL-3.0](LICENSE).
