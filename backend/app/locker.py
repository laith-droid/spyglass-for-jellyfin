"""My Locker: the guest's own movies and seasons, and removing them.

Removing goes through Radarr/Sonarr only; the app never touches files itself. A movie is deleted
with its files. A season is unmonitored first (so nothing re-downloads it), then its episode files
are deleted one by one; the series itself is deleted only when no owned season is left in it and
none of its other seasons has files. Seasons of other guests in the same series are never touched.

A guest can only remove what they own (`NotOwned`, 403). Main-library titles have no guest owner,
and as a second guard nothing outside the guest root folders is ever deleted (`NotGuestTitle`).
After removal the ownership row is gone, the ledger row is "removed" (its estimate no longer
reserved) and the usage snapshot drops by the freed bytes right away.
"""

import sqlite3
from dataclasses import dataclass

from app import db
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.requests import _lock, is_under
from app.search import poster_url
from app.usage import UsageTracker


@dataclass(frozen=True)
class LockerRoots:
    """Guest root folders from settings: the only places a removal may delete from."""

    radarr: str
    sonarr: str


@dataclass(frozen=True)
class Item:
    id: int  # ownership id, the `{item}` in `DELETE /api/locker/{item}`
    kind: str  # "movie" or "season"
    title: str
    season_number: int | None
    size: int  # bytes on disk now
    tmdb_id: int | None = None  # movie
    tvdb_id: int | None = None  # season's series
    poster: str | None = None  # full-size, from Radarr/Sonarr, so it is there before Jellyfin lists it


class NotFound(Exception):
    """No such locker item."""


class NotOwned(Exception):
    """The item belongs to another guest."""


class NotGuestTitle(Exception):
    """Radarr/Sonarr has the title outside the guest root folder: never deleted from here."""


async def list_items(
    conn: sqlite3.Connection, user_id: int, radarr: RadarrClient, sonarr: SonarrClient
) -> list[Item]:
    """The guest's movies and seasons with their size on disk (0 while not downloaded yet)."""
    items: list[Item] = []
    season_sizes: dict[int, dict[int, int]] = {}  # tvdb id -> season -> bytes, one call per series
    posters: dict[int, str | None] = {}  # tvdb id -> the show's poster
    for row in db.owned_items(conn, user_id):
        if row["media_type"] == "movie":
            movie = await radarr.movie_by_tmdb(row["tmdb_id"])
            size = movie.size_on_disk if movie else 0
            poster = poster_url(movie.images) if movie else None
            items.append(
                Item(row["id"], "movie", row["title"], None, size, tmdb_id=row["tmdb_id"], poster=poster)
            )
            continue
        tvdb_id = row["tvdb_id"]
        if tvdb_id not in season_sizes:
            sizes: dict[int, int] = {}
            series = await sonarr.series_by_tvdb(tvdb_id)
            if series is not None:
                for f in await sonarr.episode_files(series.id):
                    sizes[f.season_number] = sizes.get(f.season_number, 0) + f.size
            season_sizes[tvdb_id] = sizes
            posters[tvdb_id] = poster_url(series.images) if series else None
        size = season_sizes[tvdb_id].get(row["season_number"], 0)
        items.append(
            Item(
                row["id"],
                "season",
                row["title"],
                row["season_number"],
                size,
                tvdb_id=tvdb_id,
                poster=posters[tvdb_id],
            )
        )
    return items


async def remove_item(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    item_id: int,
    roots: LockerRoots,
    radarr: RadarrClient,
    sonarr: SonarrClient,
    usage: UsageTracker,
) -> int:
    """Remove one owned item and return the bytes freed. `ArrError` passes through with ownership kept."""
    async with _lock:
        row = db.ownership(conn, item_id)
        if row is None:
            raise NotFound()
        if row["user_id"] != user_id:
            raise NotOwned()
        if row["media_type"] == "movie":
            freed = await _remove_movie(row["tmdb_id"], roots.radarr, radarr)
            usage.subtract(user_id, movies=freed)
        else:
            others = db.other_owned_seasons(conn, row["tvdb_id"], row["season_number"])
            freed = await _remove_season(row["tvdb_id"], row["season_number"], others, roots.sonarr, sonarr)
            usage.subtract(user_id, tv=freed)
        db.drop_ownership(conn, item_id)
        conn.commit()
        return freed


async def _remove_movie(tmdb_id: int, root: str, radarr: RadarrClient) -> int:
    movie = await radarr.movie_by_tmdb(tmdb_id)
    if movie is None:
        return 0  # already gone from Radarr: only the ownership is left to drop
    # Only where the files really are decides a delete; a stale guest rootFolderPath does not.
    if not is_under(movie.path, root):
        raise NotGuestTitle()
    await radarr.delete_movie(movie.id, delete_files=True)
    return movie.size_on_disk


async def _remove_season(
    tvdb_id: int, season_number: int, other_owned: int, root: str, sonarr: SonarrClient
) -> int:
    series = await sonarr.series_by_tvdb(tvdb_id)
    if series is None:
        return 0
    if not is_under(series.path, root):
        raise NotGuestTitle()
    files = await sonarr.episode_files(series.id)
    mine = [f for f in files if f.season_number == season_number]
    rest = [f for f in files if f.season_number != season_number]
    if other_owned == 0 and not rest:
        # Nothing else in this series belongs to anyone: remove the whole series with its files.
        await sonarr.delete_series(series.id, delete_files=True)
    else:
        # Unmonitor before deleting, so Sonarr does not fetch the episodes again in between.
        await sonarr.unmonitor_season(series.id, season_number)
        for f in mine:
            await sonarr.delete_episode_file(f.id)
    return sum(f.size for f in mine)
