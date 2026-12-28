"""Guest requests: check the budget, add to Radarr/Sonarr once, record ownership and the ledger.

A movie request is approved automatically when estimate + used ≤ budget, where used is the bytes
on disk (usage snapshot) plus the estimates of the guest's requests still on their way (ledger
state "added"). It is refused, with nothing added, when the guest storage is offline, when the
title is already in Radarr or owned, or when it would go over budget. Every attempt, approved or
refused, leaves one ledger row: who, what, estimate and result.

The movie always goes to the guest root folder from settings with the guest's own tag, never to a
path taken from the request, so no guest request can reach the main library. The add asks Radarr
to search for that one movie, once; nothing else here searches.

A season request follows the same rules with one season's estimate. A series not in Sonarr yet is
added to the Sonarr guest root folder with only that season monitored and no search; once Sonarr
knows the season's real episode count the estimate is made from it, and if that no longer fits the
series is removed again and the request refused, so nothing is searched. A series already under
the guest root folder (another guest's season) gets just that season monitored. Either way the
season then gets one search. A series anywhere else is main library: none of its seasons can
be requested here (a missing one is asked for, and added by an admin, see app.season_asks).
Ownership is per season; the first requester owns it.
"""

import asyncio
import logging
import posixpath
import sqlite3
from dataclasses import dataclass

from app import db
from app.estimate import Estimator, episodes_guessed, episodes_in
from app.guest_storage import mount_missing, root_accessible
from app.integrations.arr import ArrClient, ArrError
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import Series, SonarrClient
from app.usage import UsageTracker

log = logging.getLogger(__name__)

# One request at a time, so two quick taps cannot both pass the budget check.
_lock = asyncio.Lock()


def guest_tag_label(user_id: int) -> str:
    """Radarr/Sonarr tag of one guest. Built from the app's user id, never from a name."""
    return f"guest-{user_id}"


@dataclass(frozen=True)
class RequestConfig:
    root_folder: str
    quality_profile_id: int


@dataclass(frozen=True)
class Outcome:
    request_id: int
    state: str  # "added" or "refused_<reason>"
    title: str
    estimate: int
    reason: str = ""  # shown to the guest when refused


class Refused(Exception):
    def __init__(self, outcome: Outcome, status_code: int):
        super().__init__(outcome.reason)
        self.outcome = outcome
        self.status_code = status_code


class NoSuchSeason(Exception):
    """The series or the season does not exist (nothing recorded)."""


async def guest_tag_id(arr: ArrClient, user_id: int) -> int:
    label = guest_tag_label(user_id)
    for tag in await arr.tags():
        if tag.label.lower() == label:
            return tag.id
    return (await arr.create_tag(label)).id


async def _fits_budget(conn, user_id: int, estimate: int, radarr, sonarr, usage: UsageTracker) -> bool:
    """Bytes on disk + requests on their way + this estimate ≤ the guest's budget."""
    if not usage.ready:
        await usage.refresh(conn, radarr, sonarr)
    on_disk = usage.get(user_id)
    used = on_disk.movies + on_disk.tv + db.reserved_bytes(conn, user_id)
    row = db.get_user(conn, user_id)
    budget = row["budget_bytes"] if row else 0
    return used + estimate <= budget


async def request_movie(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    tmdb_id: int,
    cfg: RequestConfig,
    radarr: RadarrClient,
    sonarr: SonarrClient,
    estimator: Estimator,
    usage: UsageTracker,
) -> Outcome:
    """Add the movie for the guest or raise `Refused`. `ArrError` passes through (ledger: "failed")."""
    async with _lock:
        return await _request_movie(conn, user_id, tmdb_id, cfg, radarr, sonarr, estimator, usage)


async def _request_movie(conn, user_id, tmdb_id, cfg, radarr, sonarr, estimator, usage) -> Outcome:
    def refuse(state: str, reason: str, status_code: int, title: str = "", estimate: int = 0):
        rid = db.record_request(
            conn,
            user_id=user_id,
            media_type="movie",
            tmdb_id=tmdb_id,
            title=title,
            estimate_bytes=estimate,
            state=state,
        )
        conn.commit()
        raise Refused(Outcome(rid, state, title, estimate, reason), status_code)

    # First of all: Radarr must be able to write to the guest folder. Asked fresh for every request.
    if mount_missing() or await root_accessible(radarr, cfg.root_folder) is False:
        refuse("refused_offline", "Guest storage is offline right now, so new requests are paused.", 503)

    owner = db.movie_owner(conn, tmdb_id)
    if owner is not None:
        mine = owner == user_id
        refuse(
            "refused_exists",
            "It is already in your quarters." if mine else "Another guest already has it.",
            409,
        )

    if await radarr.movie_by_tmdb(tmdb_id) is not None:
        refuse("refused_exists", "It is already on the server.", 409)

    movie = await radarr.lookup_tmdb(tmdb_id)
    estimate = await estimator.movie(radarr, sonarr, cfg.quality_profile_id, movie.runtime)

    if not await _fits_budget(conn, user_id, estimate, radarr, sonarr, usage):
        refuse(
            "refused_over_budget",
            "Not enough space left in your quarters for this one.",
            409,
            movie.title,
            estimate,
        )

    try:
        tag = await guest_tag_id(radarr, user_id)
        await radarr.add_movie(
            movie,
            root_folder_path=cfg.root_folder,
            quality_profile_id=cfg.quality_profile_id,
            tags=[tag],
            search=True,
        )
    except Exception:
        db.record_request(
            conn,
            user_id=user_id,
            media_type="movie",
            tmdb_id=tmdb_id,
            title=movie.title,
            estimate_bytes=estimate,
            state="failed",
        )
        conn.commit()
        raise

    rid = db.record_request(
        conn,
        user_id=user_id,
        media_type="movie",
        tmdb_id=tmdb_id,
        title=movie.title,
        estimate_bytes=estimate,
        state="added",
    )
    db.add_movie_owner(conn, user_id, tmdb_id, rid)
    conn.commit()
    return Outcome(rid, "added", movie.title, estimate)


def is_under(path: str | None, root: str) -> bool:
    """True when `path` is `root` or inside it (a string compare, no filesystem access).

    Both are normalised first, so `/guest/../movies/x` does not count as being under `/guest`.
    """
    if not path or not root.strip("/"):
        return False
    root = posixpath.normpath(root).rstrip("/")
    path = posixpath.normpath(path)
    return path == root or path.startswith(root + "/")


def is_guest_series(series: Series, guest_root: str) -> bool:
    """A series lives in the guest library when its folder is under the Sonarr guest root folder."""
    return is_under(series.path, guest_root) or is_under(series.root_folder_path, guest_root)


async def request_season(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    tvdb_id: int,
    season_number: int,
    cfg: RequestConfig,
    radarr: RadarrClient,
    sonarr: SonarrClient,
    estimator: Estimator,
    usage: UsageTracker,
) -> Outcome:
    """Add one season for the guest or raise `Refused` / `NoSuchSeason`.

    `ArrError` from the add or the monitor call passes through (ledger: "failed"). A new show whose
    episode count Sonarr does not report in time is taken back and refused with 503 (ledger:
    "failed", nothing reserved). A failed search
    after the monitor call is only logged: the season is already the guest's.
    """
    async with _lock:
        return await _request_season(
            conn, user_id, tvdb_id, season_number, cfg, radarr, sonarr, estimator, usage
        )


async def _request_season(
    conn, user_id, tvdb_id, season_number, cfg, radarr, sonarr, estimator, usage
) -> Outcome:
    def record(state: str, title: str, estimate: int) -> int:
        return db.record_request(
            conn,
            user_id=user_id,
            media_type="season",
            tvdb_id=tvdb_id,
            season_number=season_number,
            title=title,
            estimate_bytes=estimate,
            state=state,
        )

    def refuse(state: str, reason: str, status_code: int, title: str = "", estimate: int = 0):
        rid = record(state, title, estimate)
        conn.commit()
        raise Refused(Outcome(rid, state, title, estimate, reason), status_code)

    # First of all: Sonarr must be able to write to the guest folder. Asked fresh for every request.
    if mount_missing() or await root_accessible(sonarr, cfg.root_folder) is False:
        refuse("refused_offline", "Guest storage is offline right now, so new requests are paused.", 503)

    owner = db.season_owner(conn, tvdb_id, season_number)
    if owner is not None:
        mine = owner == user_id
        refuse(
            "refused_exists",
            "This season is already in your quarters." if mine else "Another guest already has this season.",
            409,
        )

    lookup = None
    series = await sonarr.series_by_tvdb(tvdb_id)
    if series is not None:
        title = series.title
        if not is_guest_series(series, cfg.root_folder):
            # Main library: curated by the owner and an admin only, whatever is on disk. A missing
            # season is asked for (or, by an admin, added) through app.season_asks instead.
            refuse(
                "refused_exists",
                "This show is in the main library, so its seasons are asked for, not requested.",
                409,
                title,
            )
        season = next((s for s in series.seasons if s.season_number == season_number), None)
        files = season.statistics.episode_file_count if season and season.statistics else 0
        if season is not None and (season.monitored or files > 0):
            refuse("refused_exists", "This season is already on the server.", 409, title)
    else:
        lookup = await sonarr.lookup_tvdb(tvdb_id)
        title = lookup.title if lookup else ""
        seasons = lookup.seasons if lookup else []
        season = next((s for s in seasons if s.season_number == season_number), None)
    if season is None:
        raise NoSuchSeason()

    runtime = series.runtime if series is not None else lookup.runtime
    episode_bytes = await estimator.episode(radarr, sonarr, cfg.quality_profile_id, runtime)
    estimate = episodes_in(season) * episode_bytes
    # A show new to Sonarr has no episode count yet (the guess is checked again below, once Sonarr
    # knows the real one), so before adding it only refuse what cannot fit even one episode.
    guessed = series is None and episodes_guessed(season)
    if not await _fits_budget(conn, user_id, episode_bytes if guessed else estimate, radarr, sonarr, usage):
        refuse(
            "refused_over_budget",
            "Not enough space left in your quarters for this one.",
            409,
            title,
            estimate,
        )

    try:
        tag = await guest_tag_id(sonarr, user_id)
        if series is None:
            # No search on add: the search waits until the real estimate is known to fit.
            series = await sonarr.add_series(
                lookup,
                root_folder_path=cfg.root_folder,
                quality_profile_id=cfg.quality_profile_id,
                monitored_seasons=[season_number],
                tags=[tag],
                search=False,
            )
            count = await _episode_count(sonarr, series.id, season_number)
            if count is None:
                # Sonarr has not made the season's episodes yet, so a search now would match
                # nothing and is never retried. Take the show back; the guest can try again.
                await _take_back(sonarr, series.id)
                refuse(
                    "failed",
                    "The server is busy setting up this show. Please try again in a few minutes.",
                    503,
                    title,
                    estimate,
                )
            estimate = count * episode_bytes
            if not await _fits_budget(conn, user_id, estimate, radarr, sonarr, usage):
                await _take_back(sonarr, series.id)
                refuse(
                    "refused_over_budget",
                    "Not enough space left in your quarters for this one.",
                    409,
                    title,
                    estimate,
                )
        else:
            await sonarr.monitor_season(series.id, season_number, add_tags=[tag])
    except Refused:
        raise
    except Exception:
        record("failed", title, estimate)
        conn.commit()
        raise

    # The season is monitored in Sonarr now, so it is the guest's from here on. Recording that
    # before the search means a failed search cannot leave a monitored season with no owner,
    # which a retry would refuse as "already on the server".
    rid = record("added", title, estimate)
    db.add_season_owner(conn, user_id, tvdb_id, season_number, rid)
    conn.commit()

    # The one search for this request. A failure is logged, never retried: new episodes still
    # arrive through monitoring, and the owner can search by hand in Sonarr.
    try:
        await sonarr.search_season(series.id, season_number)
    except Exception:
        log.warning("season search failed for series %s season %s", series.id, season_number)

    return Outcome(rid, "added", title, estimate)


# Sonarr fills in a new series' episodes in a refresh it runs right after the add. Read the series
# a few times while it does (a failed read only uses up one try); past that the request is taken
# back, since a search would have no episodes to match. Library reads only, nothing is searched.
EPISODE_COUNT_TRIES = 15
EPISODE_COUNT_WAIT_SECONDS = 1.0
_sleep = asyncio.sleep


async def _episode_count(sonarr: SonarrClient, series_id: int, season_number: int) -> int | None:
    """The season's real episode count once Sonarr knows it, or None if it does not in time."""
    for attempt in range(EPISODE_COUNT_TRIES):
        if attempt:
            await _sleep(EPISODE_COUNT_WAIT_SECONDS)
        try:
            found = await sonarr.series(series_id)
        except ArrError as exc:
            log.warning("could not read the episode count of series %s: %s", series_id, exc)
            continue
        season = next((s for s in found.seasons if s.season_number == season_number), None)
        if season is not None and not episodes_guessed(season):
            return episodes_in(season)
    return None


async def _take_back(sonarr: SonarrClient, series_id: int) -> None:
    """Remove a series this request has just added (nothing was searched, so it has no files)."""
    try:
        await sonarr.delete_series(series_id, delete_files=False)
    except Exception:
        log.warning("could not remove series %s after a refused season request", series_id)
