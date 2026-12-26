"""What the server's own search index adds: "On the server" results for a description, and the
"Picked for you" row.

Both ask Jellyfin as the signed-in user (library permissions apply) or with the admin key for the
recommendations, and both return `play` hits only: titles that are already here. Nothing is added or
searched for. Jellyfin's search plugin answers a plain `searchTerm` with keyword and meaning-based
results and falls back to keyword on its own after a second, so the section never waits longer than
`SEMANTIC_TIMEOUT`; a slow or failing server just means no section. Reads only.
"""

import asyncio
import logging
import time

from app.integrations.jellyfin import JellyfinClient, JellyfinError
from app.recent import _hit
from app.search import SearchHit, is_placeholder

log = logging.getLogger(__name__)

# Seconds the "On the server" section may take; the plugin itself gives up on meaning-based search at 1 s.
SEMANTIC_TIMEOUT = 1.0
MAX_ON_SERVER = 12
MAX_PICKED = 12
MAX_SIMILAR = 12
PICKED_CACHE_SECONDS = 600.0
# (server, user id) -> (monotonic time read, hits). Small: a dozen hits per user.
_picked_cache: dict[tuple[str, str], tuple[float, list[SearchHit]]] = {}


def reads_as_description(term: str, found_names: list[str]) -> bool:
    """A search that describes a title rather than names one: more than two words, or (a short
    term) none of the server's matches has the term in its name."""
    words = term.split()
    if len(words) > 2:
        return True
    needle = " ".join(words).casefold()
    return not any(needle in name.casefold() for name in found_names)


async def on_the_server(
    term: str, user_jellyfin_id: str, jellyfin: JellyfinClient, public_url: str
) -> list[SearchHit]:
    """Titles on the server for a description, as `play` hits; [] when the term names a title, or when
    Jellyfin is slow (over SEMANTIC_TIMEOUT) or failing."""
    try:
        items = await asyncio.wait_for(
            jellyfin.semantic_items(user_jellyfin_id, term, MAX_ON_SERVER, SEMANTIC_TIMEOUT), SEMANTIC_TIMEOUT
        )
        if not items or not reads_as_description(term, [str(i.get("Name") or "") for i in items]):
            return []
        server_id = await asyncio.wait_for(jellyfin.server_id(), SEMANTIC_TIMEOUT)
    except TimeoutError:
        log.info("semantic search took longer than %ss; showing without it", SEMANTIC_TIMEOUT)
        return []
    except JellyfinError as exc:
        log.warning("semantic search failed: %s", exc)
        return []
    return _hits(items, public_url, server_id, user_jellyfin_id, MAX_ON_SERVER)


def _hits(
    items: list[dict], public_url: str, server_id: str | None, user_id: str, cap: int
) -> list[SearchHit]:
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for item in items:
        hit = _hit(item, public_url, server_id, user_id)
        if hit is None or item["Id"] in seen:
            continue
        seen.add(item["Id"])
        hits.append(hit)
        if len(hits) == cap:
            break
    return hits


def already_started(item: dict) -> bool:
    """The user has watched this movie, or watched or begun any of this show's episodes."""
    data = item.get("UserData")
    if not isinstance(data, dict):
        return False
    if data.get("Played") or (data.get("PlaybackPositionTicks") or 0) > 0:
        return True
    unplayed, total = data.get("UnplayedItemCount"), item.get("RecursiveItemCount")
    return isinstance(unplayed, int) and isinstance(total, int) and total > 0 and unplayed < total


async def picked_for_you(user_jellyfin_id: str, jellyfin: JellyfinClient, public_url: str) -> list[SearchHit]:
    """Up to MAX_PICKED recommended titles (movies and shows alternating) that this user has not watched
    or started, as `play` hits. [] for a user with no history, or when Jellyfin or its plugin fails."""
    key = (public_url, user_jellyfin_id)
    now = time.monotonic()
    cached = _picked_cache.get(key)
    if cached is not None and now - cached[0] < PICKED_CACHE_SECONDS:
        return cached[1]
    try:
        movie_ids, series_ids = await asyncio.gather(
            jellyfin.recommendations(user_jellyfin_id, "Movie"),
            jellyfin.recommendations(user_jellyfin_id, "Series"),
        )
        order = [i for pair in zip(movie_ids, series_ids, strict=False) for i in pair]
        order += movie_ids[len(series_ids) :] + series_ids[len(movie_ids) :]
        items = await jellyfin.items_by_ids(user_jellyfin_id, order)
        server_id = await jellyfin.server_id() if items else None
    except JellyfinError as exc:
        # Not cached: the next visit tries again.
        log.warning("picked for you could not be read: %s", exc)
        return []
    rank = {item_id: n for n, item_id in enumerate(order)}
    fresh = sorted(
        (i for i in items if i.get("Id") in rank and not already_started(i)), key=lambda i: rank[i["Id"]]
    )
    hits = _hits(fresh, public_url, server_id, user_jellyfin_id, MAX_PICKED)
    for stale in [k for k, (at, _) in _picked_cache.items() if now - at >= PICKED_CACHE_SECONDS]:
        del _picked_cache[stale]
    _picked_cache[key] = (now, hits)
    return hits


async def more_like_this(
    kind: str, external_id: int, user_jellyfin_id: str, jellyfin: JellyfinClient, public_url: str
) -> list[SearchHit]:
    """Up to MAX_SIMILAR titles on the server that Jellyfin finds similar to this movie (TMDB id) or show
    (TVDB id), as `play` hits. [] for a title that is not on the server, when nothing is similar, or when
    Jellyfin fails (the row is simply hidden). Reads only."""
    try:
        own = await jellyfin.items_by_provider_ids(
            user_jellyfin_id,
            tmdb_ids=[external_id] if kind == "movie" else [],
            tvdb_ids=[external_id] if kind == "series" else [],
        )
        wanted = "Movie" if kind == "movie" else "Series"
        own = [i for i in own if i.get("Type") == wanted and isinstance(i.get("Id"), str)]
        if not own:
            return []
        order = await jellyfin.similar_ids(user_jellyfin_id, own[0]["Id"], MAX_SIMILAR * 2)
        items = await jellyfin.items_by_ids(user_jellyfin_id, order)
        server_id = await jellyfin.server_id() if items else None
    except JellyfinError as exc:
        log.warning("more like this could not be read: %s", exc)
        return []
    rank = {item_id: n for n, item_id in enumerate(order)}
    # Coming Soon placeholders are in Jellyfin but cannot be played.
    ready = sorted(
        (i for i in items if i.get("Id") in rank and not is_placeholder(i.get("Path"))),
        key=lambda i: rank[i["Id"]],
    )
    return _hits(ready, public_url, server_id, user_jellyfin_id, MAX_SIMILAR)
