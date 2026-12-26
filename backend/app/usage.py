"""Used bytes per guest: movie files from Radarr plus episode files of each owned season from Sonarr.

Ownership comes from SQLite; sizes always come from Radarr/Sonarr. One series in Sonarr can hold
seasons owned by different guests, so TV is summed per season from episode files, never per series.
The result is a small snapshot (two integers per owner) kept in memory and recomputed by a
background task no more often than every 15 minutes, or on demand after an import.

Each refresh also moves "added" ledger rows whose title now has its files (the movie file, or
every episode of the season) to "ready", in the same step that puts those files in the snapshot,
so a title counts once: as its estimate while on its way, as its files once imported. The guest
is told it is ready once Jellyfin lists it (see app.arrival).
While a season is on its way, the same refresh reads Sonarr's queue once and records the real size
of its download, so a download larger than the estimate holds its real size (see
`db.reserved_bytes`).
Approved main-library seasons someone asked for (app.season_asks) are only checked for being in, the
same way, and move to "ready"; they have no owner and never count in anyone's usage.
"""

import asyncio
import logging
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field

from app import arrival, db
from app.config import settings
from app.integrations.arr import ArrError, QueueItem
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient

log = logging.getLogger(__name__)

# Background recompute never runs more often than this (hard rule: arr jobs ≥ 15 minutes apart).
MIN_INTERVAL_SECONDS = 15 * 60


@dataclass(frozen=True)
class Usage:
    movies: int = 0
    tv: int = 0


async def compute_usage(
    conn: sqlite3.Connection, radarr: RadarrClient, sonarr: SonarrClient
) -> dict[int, Usage]:
    """Bytes on disk per owner (user id). Titles missing from Radarr/Sonarr count as 0."""
    usage, _ = await _compute(conn, radarr, sonarr)
    return usage


@dataclass
class _Imported:
    """Owned titles whose files are all on disk (see `db.mark_ready`)."""

    tmdb_ids: list[int] = field(default_factory=list)
    seasons: list[tuple[int, int]] = field(default_factory=list)
    # (tvdb id, season number) -> bytes of its downloads in Sonarr's queue, for seasons on their way.
    downloads: dict[tuple[int, int], int] = field(default_factory=dict)
    # Approved main-library seasons (no owner, see app.season_asks) whose aired episodes are all in.
    main_seasons: list[tuple[int, int]] = field(default_factory=list)


def queued_bytes(items: list[QueueItem]) -> int:
    """Total size of the downloads behind these queue entries. Sonarr lists a season pack once per
    episode, each entry with the pack's full size, so each download counts once."""
    sizes: dict[str, float] = {}
    for item in items:
        sizes[item.download_id or f"entry-{item.id}"] = item.size
    return int(sum(sizes.values()))


async def _queue(sonarr: SonarrClient) -> list[QueueItem]:
    """Sonarr's queue, or nothing when it cannot be read (sizes then stay as they were)."""
    try:
        return await sonarr.queue()
    except ArrError as exc:
        log.warning("could not read the Sonarr queue: %s", exc)
        return []


async def _compute(
    conn: sqlite3.Connection, radarr: RadarrClient, sonarr: SonarrClient
) -> tuple[dict[int, Usage], _Imported]:
    imported = _Imported()
    movies: dict[int, int] = defaultdict(int)
    tv: dict[int, int] = defaultdict(int)

    for row in conn.execute("SELECT user_id, tmdb_id FROM ownership WHERE media_type = 'movie'"):
        movie = await radarr.movie_by_tmdb(row["tmdb_id"])
        movies[row["user_id"]] += movie.size_on_disk if movie else 0
        if movie is not None and movie.has_file:
            imported.tmdb_ids.append(row["tmdb_id"])

    # (tvdb id) -> {season number: owner}; one Sonarr lookup per series however many owners it has.
    seasons: dict[int, dict[int, int]] = defaultdict(dict)
    for row in conn.execute(
        "SELECT user_id, tvdb_id, season_number FROM ownership WHERE media_type = 'season'"
    ):
        seasons[row["tvdb_id"]][row["season_number"]] = row["user_id"]
    # One queue call per refresh, and only while a season is on its way.
    on_the_way = db.added_seasons(conn)
    queue = await _queue(sonarr) if on_the_way else []
    for tvdb_id, owners in seasons.items():
        for user_id in owners.values():
            tv.setdefault(user_id, 0)  # an owner whose files are not there yet still gets an entry
        series = await sonarr.series_by_tvdb(tvdb_id)
        if series is None:
            continue
        for season in series.seasons:
            stats = season.statistics
            if season.season_number in owners and stats and stats.aired_complete:
                imported.seasons.append((tvdb_id, season.season_number))
            key = (tvdb_id, season.season_number)
            if season.season_number in owners and key in on_the_way:
                items = [i for i in queue if i.series_id == series.id and i.season_number == key[1]]
                if items:
                    imported.downloads[key] = queued_bytes(items)
        for episode_file in await sonarr.episode_files(series.id):
            owner = owners.get(episode_file.season_number)
            if owner is not None:
                tv[owner] += episode_file.size

    # Main-library seasons approved for guests who asked: never counted as anyone's usage, only
    # checked for being in, so the askers can be told. One lookup per series, only while one waits.
    main_waiting = db.main_added_seasons(conn)
    for tvdb_id in sorted({t for t, _ in main_waiting}):
        series = await sonarr.series_by_tvdb(tvdb_id)
        for season in series.seasons if series is not None else []:
            stats = season.statistics
            if (tvdb_id, season.season_number) in main_waiting and stats and stats.aired_complete:
                imported.main_seasons.append((tvdb_id, season.season_number))

    usage = {uid: Usage(movies=movies.get(uid, 0), tv=tv.get(uid, 0)) for uid in movies.keys() | tv.keys()}
    return usage, imported


class UsageTracker:
    """Holds the latest snapshot. `refresh()` recomputes it; concurrent callers share one run."""

    def __init__(self) -> None:
        self._snapshot: dict[int, Usage] | None = None
        self._lock = asyncio.Lock()

    @property
    def ready(self) -> bool:
        return self._snapshot is not None

    def get(self, user_id: int) -> Usage:
        return (self._snapshot or {}).get(user_id, Usage())

    def subtract(self, user_id: int, *, movies: int = 0, tv: int = 0) -> None:
        """Take freed bytes off the snapshot right away (after a removal), without asking Radarr/Sonarr."""
        if self._snapshot is None or user_id not in self._snapshot:
            return
        cur = self._snapshot[user_id]
        self._snapshot[user_id] = Usage(movies=max(cur.movies - movies, 0), tv=max(cur.tv - tv, 0))

    async def refresh(self, conn: sqlite3.Connection, radarr: RadarrClient, sonarr: SonarrClient) -> None:
        async with self._lock:
            snapshot, imported = await _compute(conn, radarr, sonarr)
            # No await between the ledger write and the swap: a budget check sees either the old
            # snapshot with the reservation or the new one without it, never neither or both.
            for (tvdb_id, number), size in imported.downloads.items():
                db.set_download_bytes(conn, tvdb_id, number, size)
            ready = db.mark_ready(conn, tmdb_ids=imported.tmdb_ids, seasons=imported.seasons)
            ready = db.mark_main_ready(conn, imported.main_seasons) or ready
            conn.commit()
            self._snapshot = snapshot
        if ready:
            # Announced as ready once Jellyfin lists them (see app.arrival).
            arrival.watcher.poke()

    async def refresh_from_settings(self) -> None:
        """Recompute with clients and database from settings. Call this after an import finishes."""
        conn = db.connect(settings.database_path)
        try:
            async with RadarrClient.from_settings() as radarr, SonarrClient.from_settings() as sonarr:
                await self.refresh(conn, radarr, sonarr)
        finally:
            conn.close()

    async def run_periodic(self, interval: float = MIN_INTERVAL_SECONDS, sleep=asyncio.sleep) -> None:
        """Recompute forever, waiting at least `MIN_INTERVAL_SECONDS` between runs.

        A failed run never ends the loop: Radarr/Sonarr errors are logged briefly, anything else
        (a locked database, a bad row) with its traceback. Only cancellation stops it.
        """
        interval = max(interval, MIN_INTERVAL_SECONDS)
        while True:
            try:
                await self.refresh_from_settings()
            except ArrError as exc:
                log.warning("usage refresh failed: %s", exc)
            except Exception:
                log.exception("usage refresh failed unexpectedly")
            await sleep(interval)


tracker = UsageTracker()
