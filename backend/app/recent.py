"""Recently added titles from the main Movies and TV libraries, shown under the empty Spyglass box.

One tile per movie or show (never per episode), newest first, at most `MAX_RECENT`. Only the owner's
main libraries are read: a library is skipped when it sits inside a guest root folder, has "guest" in
its name, or is Coming Soon, YouTube or Commercials; and every item is checked again by its own path,
so a guest title never shows even if Jellyfin hands it back. Asked as the signed-in user, so they only
see what their account can see. The answer is kept per user for a few minutes; Jellyfin being down gives
an empty list rather than an error. Reads only: nothing here adds or searches for anything.
"""

import logging
import time
from pathlib import PurePosixPath

from app.images import jellyfin_image
from app.integrations.jellyfin import JellyfinClient, JellyfinError
from app.library_access import _inside, guest_roots
from app.search import SearchHit, app_link, is_placeholder, play_link

log = logging.getLogger(__name__)

MAX_RECENT = 12
CACHE_SECONDS = 300.0
# Library kinds that hold titles to watch; anything else (music, photos, mixed) is skipped.
MAIN_KINDS = {"movies", "tvshows"}
# Libraries that are not "the main Movies and TV" even though they hold movies or shows.
EXCLUDED_NAMES = ("guest", "coming soon", "youtube", "commercial")
# (server, user id) -> (monotonic time read, hits). Small: 12 hits per user.
_cache: dict[tuple[str, str], tuple[float, list[SearchHit]]] = {}


def main_library_ids(folders: list[dict], roots: list[PurePosixPath]) -> list[str]:
    """Ids of the libraries recent titles may come from."""
    ids = []
    for f in folders:
        name = str(f.get("Name") or "").lower()
        locations = [loc for loc in f.get("Locations") or [] if isinstance(loc, str)]
        if not f.get("ItemId") or str(f.get("CollectionType") or "").lower() not in MAIN_KINDS:
            continue
        if any(word in name for word in EXCLUDED_NAMES):
            continue
        if any(_inside(loc, root) for loc in locations for root in roots):
            continue
        ids.append(str(f["ItemId"]))
    return ids


def _in_guest_root(item: dict, roots: list[PurePosixPath]) -> bool:
    path = item.get("Path")
    return isinstance(path, str) and any(_inside(path, root) for root in roots)


def _hit(item: dict, public_url: str, server_id: str | None, user_id: str) -> SearchHit | None:
    kind = {"Movie": "movie", "Series": "series"}.get(str(item.get("Type")))
    item_id, name = item.get("Id"), item.get("Name")
    if not kind or not isinstance(item_id, str) or not isinstance(name, str) or not name:
        return None
    ids = {str(k).lower(): v for k, v in (item.get("ProviderIds") or {}).items()}
    try:
        external = int(ids["tmdb" if kind == "movie" else "tvdb"])
    except (KeyError, TypeError, ValueError):
        return None
    if external <= 0:
        return None
    year = item.get("ProductionYear")
    tags = item.get("ImageTags")
    poster = None
    if isinstance(tags, dict) and tags.get("Primary"):
        poster = jellyfin_image(item_id, "poster")
    return SearchHit(
        kind=kind,
        title=name,
        year=year if isinstance(year, int) else 0,
        overview="",
        poster=poster,
        tmdb_id=external if kind == "movie" else None,
        tvdb_id=external if kind == "series" else None,
        state="play",
        play_url=play_link(public_url, item_id),
        app_url=app_link(server_id, user_id, item_id),
    )


async def recent(user_jellyfin_id: str, jellyfin: JellyfinClient, public_url: str) -> list[SearchHit]:
    """Up to MAX_RECENT recently added main-library titles for this user; [] when Jellyfin fails."""
    key = (public_url, user_jellyfin_id)
    now = time.monotonic()
    cached = _cache.get(key)
    if cached is not None and now - cached[0] < CACHE_SECONDS:
        return cached[1]
    roots = guest_roots()
    try:
        libraries = main_library_ids(await jellyfin.virtual_folders(), roots)
        items: list[dict] = []
        for library_id in libraries:
            items += await jellyfin.newest_in_library(user_jellyfin_id, library_id, MAX_RECENT * 2)
        server_id = await jellyfin.server_id() if items else None
    except JellyfinError as exc:
        # Not cached: the next visit tries again.
        log.warning("recently added could not be read: %s", exc)
        return []
    items.sort(key=lambda i: str(i.get("DateCreated") or ""), reverse=True)
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for item in items:
        if _in_guest_root(item, roots) or is_placeholder(item.get("Path")) or item.get("Id") in seen:
            continue
        hit = _hit(item, public_url, server_id, user_jellyfin_id)
        if hit is None:
            continue
        seen.add(item["Id"])
        hits.append(hit)
        if len(hits) == MAX_RECENT:
            break
    for stale in [k for k, (at, _) in _cache.items() if now - at >= CACHE_SECONDS]:
        del _cache[stale]
    _cache[key] = (now, hits)
    return hits
