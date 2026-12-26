"""Private Jellyfin playlists per user, "My Movies" and "My TV", holding exactly what they own.

Ownership comes from SQLite; the playlists live in Jellyfin. A sync looks up the user's owned
movies (by TMDB id) and owned seasons (by TVDB id, then the episodes of that season) in one listing
of the user's Jellyfin library, then adds what is missing and removes what no longer belongs. Titles
not in Jellyfin yet (still downloading) are simply left out until a later sync. Seasons are stored
as their episodes, because Jellyfin expands a season into episodes when it is added to a playlist
anyway.

The app remembers which playlist it made (table `playlists`) and only ever edits that one, so a
playlist with the same name made by someone else is never touched. A playlist deleted in Jellyfin
is made again on the next sync; an empty one is never created.

Syncs run after a request, an import and a removal (for that user), and for everyone in a
background loop no more often than every 15 minutes.
"""

import asyncio
import logging
import sqlite3
from collections import defaultdict

from app import db
from app.config import settings
from app.integrations.jellyfin import JellyfinClient, JellyfinError

log = logging.getLogger(__name__)

MIN_INTERVAL_SECONDS = 15 * 60
NAMES = {"movies": "My Movies", "tv": "My TV"}

# One sync at a time, so two triggers never both create a playlist for the same user.
_lock = asyncio.Lock()


def _provider_id(item: dict, name: str) -> int | None:
    for key, value in (item.get("ProviderIds") or {}).items():
        if key.lower() == name:
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
    return None


async def wanted_items(conn: sqlite3.Connection, jf: JellyfinClient, user_id: int, jf_user: str) -> dict:
    """Jellyfin item ids that belong in each playlist: {"movies": [...], "tv": [...]}, in ownership order."""
    owned = db.owned_items(conn, user_id)
    tmdb_ids = [r["tmdb_id"] for r in owned if r["media_type"] == "movie"]
    seasons: dict[int, set[int]] = defaultdict(set)
    for r in owned:
        if r["media_type"] == "season":
            seasons[r["tvdb_id"]].add(r["season_number"])

    # Read fresh: a sync right after an import must see the new title. One library listing per sync.
    found = await jf.items_by_provider_ids(jf_user, tmdb_ids, list(seasons), max_age=0) if owned else []

    movies: list[str] = []
    wanted_tmdb = set(tmdb_ids)
    for item in found:
        if item.get("Type") == "Movie" and _provider_id(item, "tmdb") in wanted_tmdb:
            movies.append(item["Id"])

    tv: list[str] = []
    for item in found:
        tvdb_id = _provider_id(item, "tvdb")
        if item.get("Type") != "Series" or tvdb_id not in seasons:
            continue
        for episode in await jf.series_episodes(jf_user, item["Id"]):
            if episode.get("ParentIndexNumber") in seasons[tvdb_id]:
                tv.append(episode["Id"])
    return {"movies": movies, "tv": tv}


async def _sync_one(
    conn: sqlite3.Connection, jf: JellyfinClient, user_id: int, jf_user: str, kind: str, wanted: list[str]
) -> None:
    playlist = db.playlist_id(conn, user_id, kind)
    entries = await jf.playlist_items(playlist, jf_user) if playlist else None
    if entries is None:
        # Never made, or deleted in Jellyfin: make it again, but not while there is nothing to show.
        if playlist:
            db.set_playlist_id(conn, user_id, kind, None)
        if wanted:
            new_id = await jf.create_playlist(jf_user, NAMES[kind], "Video", wanted)
            db.set_playlist_id(conn, user_id, kind, new_id)
        return

    keep = set(wanted)
    present = {e.get("Id") for e in entries}
    extra = [e["PlaylistItemId"] for e in entries if e.get("Id") not in keep and e.get("PlaylistItemId")]
    # The same item twice is one too many: drop the later copies.
    seen: set[str] = set()
    for e in entries:
        if e.get("Id") in keep and e.get("Id") in seen and e.get("PlaylistItemId"):
            extra.append(e["PlaylistItemId"])
        seen.add(e.get("Id"))
    missing = [i for i in wanted if i not in present]
    if extra:
        await jf.remove_from_playlist(playlist, extra)
    if missing:
        await jf.add_to_playlist(playlist, jf_user, missing)


async def sync_user(conn: sqlite3.Connection, jf: JellyfinClient, user_id: int) -> None:
    """Bring the user's "My Movies" and "My TV" playlists in line with what they own."""
    user = db.get_user(conn, user_id)
    if user is None:
        return
    async with _lock:
        wanted = await wanted_items(conn, jf, user_id, user["jellyfin_id"])
        for kind in ("movies", "tv"):
            await _sync_one(conn, jf, user_id, user["jellyfin_id"], kind, wanted[kind])


async def sync_all(conn: sqlite3.Connection, jf: JellyfinClient) -> None:
    """Sync every user who owns something or already has a playlist. One user's failure does not
    stop the others."""
    for row in db.playlist_users(conn):
        try:
            await sync_user(conn, jf, row["id"])
        except JellyfinError as exc:
            log.warning("playlist sync failed for one user: %s", exc)


def configured() -> bool:
    return bool(settings.jellyfin_url and settings.jellyfin_api_key)


async def sync_user_from_settings(user_id: int) -> None:
    """Sync one user with the database and Jellyfin from settings. Meant as a background task after
    a request, an import or a removal: never raises, does nothing while Jellyfin is not set up."""
    if not configured():
        return
    conn = db.connect(settings.database_path)
    try:
        async with JellyfinClient(settings.jellyfin_url, settings.jellyfin_api_key) as jf:
            await sync_user(conn, jf, user_id)
    except JellyfinError as exc:
        log.warning("playlist sync failed: %s", exc)
    except Exception:
        log.exception("playlist sync failed unexpectedly")
    finally:
        conn.close()


async def run_periodic(interval: float = MIN_INTERVAL_SECONDS, sleep=asyncio.sleep) -> None:
    """Sync everyone forever, at least `MIN_INTERVAL_SECONDS` apart. Only cancellation stops it."""
    interval = max(interval, MIN_INTERVAL_SECONDS)
    while True:
        conn = db.connect(settings.database_path)
        try:
            async with JellyfinClient(settings.jellyfin_url, settings.jellyfin_api_key) as jf:
                await sync_all(conn, jf)
        except Exception:
            log.exception("playlist sync failed unexpectedly")
        finally:
            conn.close()
        await sleep(interval)
