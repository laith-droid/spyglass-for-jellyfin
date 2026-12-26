"""Jellyfin links for the titles in Quarters: a movie or season row opens that exact title.

Each wanted title is a `Want` (movie by TMDB id, season by TVDB id and number). The user's library
listing (`JellyfinClient.items_by_provider_ids`, cached) finds movies and series in one go; seasons
take one more listing of the user's seasons (`JellyfinClient.seasons`, cached the same way), only
when a wanted series is found. Never one call per row. A season Jellyfin
does not list on its own links to its series. Titles Jellyfin does not have get no link.
Jellyfin being down, or any answer it gives that cannot be used, means no links, never an error.
"""

import logging
from dataclasses import dataclass

from app.images import jellyfin_image
from app.integrations.jellyfin import JellyfinClient, JellyfinError
from app.search import app_link, jellyfin_index, play_link

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Want:
    tmdb_id: int | None = None  # movie
    tvdb_id: int | None = None  # season of this series
    season_number: int | None = None


@dataclass(frozen=True)
class Links:
    play_url: str
    app_url: str | None
    poster_url: str | None = None  # small Jellyfin poster of the same item


async def watch_links(
    wants: list[Want], *, jellyfin: JellyfinClient, user_jellyfin_id: str, public_url: str
) -> dict[Want, Links]:
    """The links for each wanted title Jellyfin lists for this user; absent ones are left out."""
    tmdb_ids = sorted({w.tmdb_id for w in wants if w.tmdb_id})
    tvdb_ids = sorted({w.tvdb_id for w in wants if w.tvdb_id and w.season_number is not None})
    if not tmdb_ids and not tvdb_ids:
        return {}
    try:
        items = await jellyfin.items_by_provider_ids(user_jellyfin_id, tmdb_ids=tmdb_ids, tvdb_ids=tvdb_ids)
        jf_movies, jf_series = jellyfin_index(items)
        season_ids: dict[tuple[str, int], str] = {}
        if any(w.tvdb_id in jf_series for w in wants if w.season_number is not None):
            for s in await jellyfin.seasons(user_jellyfin_id):
                if isinstance(s.get("IndexNumber"), int) and s.get("SeriesId") and s.get("Id"):
                    season_ids.setdefault((str(s["SeriesId"]), s["IndexNumber"]), str(s["Id"]))
    except (JellyfinError, ValueError, TypeError, AttributeError) as exc:
        log.warning("Jellyfin links for Quarters unavailable: %s", type(exc).__name__)
        return {}
    links: dict[Want, Links] = {}
    server_id = None
    for want in wants:
        item_id = None
        if want.tmdb_id and want.season_number is None:
            item_id = jf_movies.get(want.tmdb_id)
        elif want.tvdb_id and want.season_number is not None:
            series_id = jf_series.get(want.tvdb_id)
            if series_id:
                item_id = season_ids.get((series_id, want.season_number), series_id)
        if not item_id:
            continue
        if server_id is None:
            # Only the Swiftfin link needs it; failing to read it leaves app_url empty, nothing more.
            server_id = await jellyfin.server_id() or ""
        poster = jellyfin_image(item_id, "thumb")
        links[want] = Links(
            play_link(public_url, item_id), app_link(server_id, user_jellyfin_id, item_id), poster
        )
    return links
