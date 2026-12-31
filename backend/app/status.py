"""Request status for My Locker: queued → downloading (percent) → waiting → ready, or failed.

Read from the ledger and, for requests still on their way (ledger state "added"), from Radarr and
Sonarr: one queue call per service that has something on its way, plus one library lookup per
title. Nothing here adds, searches or deletes.

- ready: the movie has its file, or every aired, monitored episode of the season has one
  (Sonarr's `episodeCount`, not `totalEpisodeCount`, which also counts episodes yet to air).
  Written back to the ledger as "ready", which ends the budget reservation (the files now count
  on disk) and means the title is never asked about again. For a season still airing the
  reservation therefore ends once the aired episodes are in; later episodes count on disk as
  they land, so the season's usage can grow past its estimate.
- waiting: "ready" in the ledger, but Jellyfin does not list it for the guest yet (app.arrival
  checks and announces it). Shown as "Downloaded, waiting for Jellyfin".
- failed: the add itself failed (ledger), the title is gone from Radarr/Sonarr (written back as
  "failed", which also ends the reservation), or its download failed in the queue (shown only:
  Radarr/Sonarr may still grab another release, so the ledger keeps "added").
- downloading: in the queue and moving; `progress` is the share already downloaded, 0-100.
- queued: added, waiting for a release or for the download client.
"""

import sqlite3
from dataclasses import dataclass

from app import db
from app.integrations.arr import QueueItem
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import Series, SonarrClient

# Queue entries that will not finish on their own.
_FAILED_STATUS = {"failed"}
_FAILED_TRACKED = {"failed", "failedPending", "importFailed"}
# Queue entries that are still waiting rather than moving.
_WAITING_STATUS = {"queued", "delay", "paused", "downloadClientUnavailable", ""}


@dataclass(frozen=True)
class RequestStatus:
    id: int
    media_type: str  # "movie" or "season"
    title: str
    tmdb_id: int | None
    tvdb_id: int | None
    season_number: int | None
    state: str  # "queued", "downloading", "waiting" (for Jellyfin), "ready" or "failed"
    progress: int | None  # percent downloaded while "downloading", else None
    created_at: str
    estimate: int  # bytes set aside when it was requested


def _key(row: sqlite3.Row) -> tuple:
    return (row["media_type"], row["tmdb_id"], row["tvdb_id"], row["season_number"])


def _from_queue(items: list[QueueItem]) -> tuple[str, int | None]:
    """State and percent of a title from its queue entries (an empty list means queued)."""
    if any(i.status in _FAILED_STATUS or i.tracked_download_state in _FAILED_TRACKED for i in items):
        return "failed", None
    size = sum(i.size for i in items)
    left = sum(i.sizeleft for i in items)
    moving = any(i.status not in _WAITING_STATUS for i in items)
    if not items or (not moving and left >= size):
        return "queued", None
    percent = int((size - left) * 100 / size) if size > 0 else 0
    return "downloading", max(0, min(100, percent))


def _set_state(conn: sqlite3.Connection, request_id: int, state: str) -> None:
    conn.execute(
        "UPDATE requests SET state = ?, updated_at = ? WHERE id = ? AND state = 'added'",
        (state, db.utcnow(), request_id),
    )


async def request_statuses(
    conn: sqlite3.Connection, user_id: int, radarr: RadarrClient, sonarr: SonarrClient
) -> tuple[list[RequestStatus], list[sqlite3.Row]]:
    """The guest's requests, newest first, and the ledger rows of those that became ready just now.

    Refused attempts, requests removed from the locker and main-library seasons the guest asked
    for (those are told in their Log, see app.season_asks) are left out, and so is an older row
    for a title that has a newer one (a failed add followed by a successful retry shows once).
    `ArrError` passes through.
    """
    rows = conn.execute(
        "SELECT * FROM requests WHERE user_id = ? AND main = 0 AND state IN ('added', 'ready', 'failed')"
        " ORDER BY id DESC",
        (user_id,),
    ).fetchall()
    latest: dict[tuple, sqlite3.Row] = {}
    for row in rows:
        latest.setdefault(_key(row), row)
    rows = list(latest.values())

    pending_movies = any(r["state"] == "added" and r["media_type"] == "movie" for r in rows)
    pending_seasons = any(r["state"] == "added" and r["media_type"] == "season" for r in rows)
    movie_queue = await radarr.queue() if pending_movies else []
    tv_queue = await sonarr.queue() if pending_seasons else []
    series_cache: dict[int, Series | None] = {}

    out: list[RequestStatus] = []
    became_ready: list[sqlite3.Row] = []
    for row in rows:
        state, progress = row["state"], None
        if state == "added":
            if row["media_type"] == "movie":
                movie = await radarr.movie_by_tmdb(row["tmdb_id"])
                if movie is None:
                    state = "failed"
                    _set_state(conn, row["id"], "failed")
                elif movie.has_file:
                    state = "ready"
                else:
                    state, progress = _from_queue([i for i in movie_queue if i.movie_id == movie.id])
            else:
                tvdb_id, number = row["tvdb_id"], row["season_number"]
                if tvdb_id not in series_cache:
                    series_cache[tvdb_id] = await sonarr.series_by_tvdb(tvdb_id)
                series = series_cache[tvdb_id]
                season = (
                    next((s for s in series.seasons if s.season_number == number), None) if series else None
                )
                stats = season.statistics if season else None
                if season is None:
                    state = "failed"
                    _set_state(conn, row["id"], "failed")
                elif stats and stats.aired_complete:
                    state = "ready"
                else:
                    items = [i for i in tv_queue if i.series_id == series.id and i.season_number == number]
                    state, progress = _from_queue(items)
            if state == "ready":
                _set_state(conn, row["id"], "ready")
                became_ready.append(row)
                state = "waiting"  # Jellyfin has not been asked yet (see app.arrival)
        elif state == "ready" and row["listed_at"] is None:
            state = "waiting"
        out.append(
            RequestStatus(
                id=row["id"],
                media_type=row["media_type"],
                title=row["title"],
                tmdb_id=row["tmdb_id"],
                tvdb_id=row["tvdb_id"],
                season_number=row["season_number"],
                state=state,
                progress=progress,
                created_at=row["created_at"],
                estimate=row["estimate_bytes"],
            )
        )
    conn.commit()
    return out, became_ready
