"""Admin decisions on recommendations. Approving one is a normal main-library request.

The title goes to the main root folder from settings with the main quality profile and no tag at
all, so it never counts as a guest title. The add asks Radarr/Sonarr to search for that one title,
once; nothing else here searches. A title already in Radarr/Sonarr (main or guest) is not added
again: a guest copy is moved with "promote to main", never downloaded twice.
"""

import asyncio
import sqlite3
from dataclasses import dataclass

from app import db
from app.config import Settings, settings
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient

# One decision at a time, so two quick taps cannot add the same title twice.
_lock = asyncio.Lock()


@dataclass(frozen=True)
class MainConfig:
    radarr_root_folder: str
    radarr_quality_profile_id: int
    sonarr_root_folder: str
    sonarr_quality_profile_id: int

    @classmethod
    def from_settings(cls, cfg: Settings = settings) -> "MainConfig":
        return cls(
            radarr_root_folder=cfg.radarr_main_root_folder,
            radarr_quality_profile_id=cfg.radarr_main_quality_profile_id,
            sonarr_root_folder=cfg.sonarr_main_root_folder,
            sonarr_quality_profile_id=cfg.sonarr_main_quality_profile_id,
        )


class NotApproved(Exception):
    """Nothing was added and the recommendation is still as it was."""

    def __init__(self, reason: str, status_code: int):
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


async def approve(
    conn: sqlite3.Connection,
    *,
    rec_id: int,
    admin_id: int,
    cfg: MainConfig,
    radarr: RadarrClient,
    sonarr: SonarrClient,
) -> sqlite3.Row:
    """Add the recommended title to the main library and mark it approved, or raise `NotApproved`.
    `ArrError` from the add passes through (the recommendation stays pending)."""
    async with _lock:
        rec = db.get_recommendation(conn, rec_id)
        if rec is None:
            raise NotApproved("No such recommendation", 404)
        if rec["state"] != "pending":
            raise NotApproved(f"This recommendation is already {rec['state']}.", 409)
        if rec["media_type"] == "movie":
            await _add_movie(rec, cfg, radarr)
        else:
            await _add_series(rec, cfg, sonarr)
        db.decide_recommendation(conn, rec_id, "approved")
        db.log_event(conn, admin_id, "recommendation_approved", str(rec_id))
        conn.commit()
        return db.get_recommendation(conn, rec_id)


async def _add_movie(rec: sqlite3.Row, cfg: MainConfig, radarr: RadarrClient) -> None:
    if not cfg.radarr_root_folder or not cfg.radarr_quality_profile_id:
        raise NotApproved("The main Radarr root folder or quality profile is not set.", 503)
    tmdb_id = rec["tmdb_id"]
    if tmdb_id is None:
        raise NotApproved("This recommendation has no TMDB id; add it in Radarr by hand.", 422)
    if await radarr.movie_by_tmdb(tmdb_id) is not None:
        raise NotApproved("It is already on the server.", 409)
    movie = await radarr.lookup_tmdb(tmdb_id)
    await radarr.add_movie(
        movie,
        root_folder_path=cfg.radarr_root_folder,
        quality_profile_id=cfg.radarr_quality_profile_id,
        tags=[],
        search=True,
    )


async def _add_series(rec: sqlite3.Row, cfg: MainConfig, sonarr: SonarrClient) -> None:
    if not cfg.sonarr_root_folder or not cfg.sonarr_quality_profile_id:
        raise NotApproved("The main Sonarr root folder or quality profile is not set.", 503)
    tvdb_id = rec["tvdb_id"]
    if tvdb_id is None:
        raise NotApproved("This recommendation has no TVDB id; add it in Sonarr by hand.", 422)
    if await sonarr.series_by_tvdb(tvdb_id) is not None:
        raise NotApproved("It is already on the server.", 409)
    series = await sonarr.lookup_tvdb(tvdb_id)
    if series is None:
        raise NotApproved("Sonarr does not know this series.", 404)
    await sonarr.add_series(
        series,
        root_folder_path=cfg.sonarr_root_folder,
        quality_profile_id=cfg.sonarr_quality_profile_id,
        # Every regular season, like a normal main-library request; specials stay off.
        monitored_seasons=[s.season_number for s in series.seasons if s.season_number > 0],
        tags=[],
        search=True,
    )


def decline(conn: sqlite3.Connection, *, rec_id: int, admin_id: int) -> sqlite3.Row:
    """Mark a pending recommendation declined (no Radarr/Sonarr call), or raise `NotApproved`."""
    rec = db.get_recommendation(conn, rec_id)
    if rec is None:
        raise NotApproved("No such recommendation", 404)
    if not db.decide_recommendation(conn, rec_id, "declined"):
        raise NotApproved(f"This recommendation is already {rec['state']}.", 409)
    db.log_event(conn, admin_id, "recommendation_declined", str(rec_id))
    conn.commit()
    return db.get_recommendation(conn, rec_id)
