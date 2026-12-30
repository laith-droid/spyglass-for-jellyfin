"""Promote to main: an admin moves a guest title into the main library.

The files are never deleted and downloaded again. Radarr/Sonarr get a path change to the main root
folder with "move files" on and move the files themselves; the guest tags come off in the same
update. Then the seeding torrents of that title (download ids from its Radarr/Sonarr history) are
removed from qBittorrent, but only those in the guest category. Their data goes too only when it
lies under the guest downloads folder (GL_QBITTORRENT_GUEST_DOWNLOADS_PATH, in qBittorrent's own
paths, which may differ from Radarr/Sonarr's mounts) and on no Radarr/Sonarr root folder path;
otherwise it may be the title's own files, which Radarr/Sonarr are still moving, so the torrent goes
and its files stay. With no downloads folder set, the files are always kept.
Last, every guest ownership of the title is dropped (ledger "promoted"), the owners' usage drops by
the bytes that moved, and each owner gets a per-account announcement.

Sonarr holds one entry per series, so promoting a series moves all of it: every guest who owns a
season of it is freed and told. No search and no delete is sent to Radarr/Sonarr from here.
"""

import logging
import posixpath
import sqlite3
from dataclasses import dataclass

from app import db, push
from app.config import Settings, settings
from app.integrations.arr import ArrClient
from app.integrations.qbittorrent import QbitClient, QbitError, Torrent
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.requests import _lock, is_under
from app.usage import UsageTracker

log = logging.getLogger(__name__)

GUEST_TAG_PREFIX = "guest-"  # see app.requests.guest_tag_label
ANNOUNCEMENT_BODY = "It stays on the server for everyone and no longer counts against your storage."


@dataclass(frozen=True)
class PromoteConfig:
    radarr_guest_root: str
    sonarr_guest_root: str
    radarr_main_root: str
    sonarr_main_root: str
    guest_category: str  # qBittorrent category of guest downloads; empty = remove no torrent
    guest_downloads_path: str = ""  # qBittorrent's guest downloads folder; empty = never delete files

    @classmethod
    def from_settings(cls, cfg: Settings = settings) -> "PromoteConfig":
        return cls(
            radarr_guest_root=cfg.radarr_guest_root_folder,
            sonarr_guest_root=cfg.sonarr_guest_root_folder,
            radarr_main_root=cfg.radarr_main_root_folder,
            sonarr_main_root=cfg.sonarr_main_root_folder,
            guest_category=cfg.qbittorrent_guest_category,
            guest_downloads_path=cfg.qbittorrent_guest_downloads_path,
        )


@dataclass(frozen=True)
class Promoted:
    title: str
    new_path: str
    freed: dict[int, int]  # owner user id -> bytes that left their budget
    torrents_removed: int
    warning: str = ""  # set when the move worked but the torrent could not be removed


class NotPromoted(Exception):
    """Nothing was moved and every ownership is as it was."""

    def __init__(self, reason: str, status_code: int):
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


def main_path(main_root: str, current_path: str) -> str:
    """The title's folder name under the main root folder."""
    return posixpath.join(main_root.rstrip("/"), posixpath.basename(posixpath.normpath(current_path)))


async def _guest_tag_ids(arr: ArrClient) -> set[int]:
    return {t.id for t in await arr.tags() if t.label.lower().startswith(GUEST_TAG_PREFIX)}


async def promote(
    conn: sqlite3.Connection,
    *,
    admin_id: int,
    admin_name: str,
    tmdb_id: int | None = None,
    tvdb_id: int | None = None,
    cfg: PromoteConfig,
    radarr: RadarrClient,
    sonarr: SonarrClient,
    qbit: QbitClient | None,
    usage: UsageTracker,
) -> Promoted:
    """Promote one movie (`tmdb_id`) or one series (`tvdb_id`), or raise `NotPromoted`.
    `ArrError` before or during the move passes through with nothing changed in the database."""
    if (tmdb_id is None) == (tvdb_id is None):
        raise NotPromoted("Give either a movie or a series", 422)
    async with _lock:  # the request/removal lock: ownership cannot change underneath
        owners = db.owners_of_title(conn, tmdb_id=tmdb_id, tvdb_id=tvdb_id)
        if not owners:
            raise NotPromoted("No guest owns this title", 404)
        if tmdb_id is not None:
            title, new_path, download_ids, freed = await _move_movie(tmdb_id, owners, cfg, radarr)
            kind = "movies"
        else:
            title, new_path, download_ids, freed = await _move_series(tvdb_id, owners, cfg, sonarr)
            kind = "tv"

        # The move is done; from here on nothing undoes it, so the database always follows.
        removed, warning = await _remove_torrents(download_ids, cfg, qbit)

        message = f"{admin_name} moved {title} to the Main Library"
        for row in owners:
            db.drop_ownership(conn, row["id"], state="promoted")
        for user_id, size in freed.items():
            usage.subtract(user_id, **{kind: size})
            db.add_announcement(conn, message, ANNOUNCEMENT_BODY, user_id=user_id)
        db.log_event(conn, admin_id, "title_promoted", f"{title} -> {new_path}; torrents removed: {removed}")
        conn.commit()
    # Outside the lock: a slow push service must not hold up requests and removals.
    for user_id in freed:
        await push.announced(conn, message, ANNOUNCEMENT_BODY, user_id)
    return Promoted(title, new_path, freed, removed, warning)


async def _move_movie(tmdb_id: int, owners: list[sqlite3.Row], cfg: PromoteConfig, radarr: RadarrClient):
    if not cfg.radarr_main_root or not cfg.radarr_guest_root:
        raise NotPromoted("The Radarr main or guest root folder is not set.", 503)
    movie = await radarr.movie_by_tmdb(tmdb_id)
    if movie is None:
        raise NotPromoted("Radarr does not have this movie any more.", 404)
    if not is_under(movie.path, cfg.radarr_guest_root):
        raise NotPromoted("This movie is not on guest storage.", 409)
    if await radarr.queue(movie.id):
        raise NotPromoted("It is still downloading; promote it once it is ready.", 409)
    download_ids = await radarr.download_ids(movie.id)
    new_path = main_path(cfg.radarr_main_root, movie.path)
    await radarr.move_movie(
        movie.id, new_path, root_folder_path=cfg.radarr_main_root, drop_tags=await _guest_tag_ids(radarr)
    )
    freed: dict[int, int] = {}
    for row in owners:
        freed[row["user_id"]] = freed.get(row["user_id"], 0) + movie.size_on_disk
    return movie.title, new_path, download_ids, freed


async def _move_series(tvdb_id: int, owners: list[sqlite3.Row], cfg: PromoteConfig, sonarr: SonarrClient):
    if not cfg.sonarr_main_root or not cfg.sonarr_guest_root:
        raise NotPromoted("The Sonarr main or guest root folder is not set.", 503)
    series = await sonarr.series_by_tvdb(tvdb_id)
    if series is None:
        raise NotPromoted("Sonarr does not have this series any more.", 404)
    if not is_under(series.path, cfg.sonarr_guest_root):
        raise NotPromoted("This series is not on guest storage.", 409)
    if await sonarr.queue(series.id):
        raise NotPromoted("It is still downloading; promote it once it is ready.", 409)
    season_sizes: dict[int, int] = {}
    for f in await sonarr.episode_files(series.id):
        season_sizes[f.season_number] = season_sizes.get(f.season_number, 0) + f.size
    download_ids = await sonarr.download_ids(series.id)
    new_path = main_path(cfg.sonarr_main_root, series.path)
    await sonarr.move_series(
        series.id, new_path, root_folder_path=cfg.sonarr_main_root, drop_tags=await _guest_tag_ids(sonarr)
    )
    freed: dict[int, int] = {}
    for row in owners:
        freed[row["user_id"]] = freed.get(row["user_id"], 0) + season_sizes.get(row["season_number"], 0)
    return series.title, new_path, download_ids, freed


def _safe_to_delete_files(torrent: Torrent, cfg: PromoteConfig) -> bool:
    """True only when the torrent's data is clearly a separate downloads copy: under the configured
    guest downloads folder (qBittorrent's own path, so no mount mapping is guessed) and on no
    Radarr/Sonarr root folder path. No downloads folder set, or an unknown path: keep the files."""
    path = torrent.content_path or torrent.save_path
    if not path or not is_under(path, cfg.guest_downloads_path):
        return False
    roots = (cfg.radarr_guest_root, cfg.sonarr_guest_root, cfg.radarr_main_root, cfg.sonarr_main_root)
    return not any(is_under(path, root) for root in roots)


async def _remove_torrents(
    download_ids: set[str], cfg: PromoteConfig, qbit: QbitClient | None
) -> tuple[int, str]:
    """Remove the title's torrents that are in the guest category. Never raises: the files have
    moved already, so a failure here is only reported back."""
    if not download_ids or qbit is None:  # no download client set up: nothing to report
        return 0, ""
    if not cfg.guest_category:
        return 0, "No guest category is set for the download client, so no torrent was removed."
    try:
        torrents = await qbit.torrents(sorted(download_ids))
        guest = [t for t in torrents if t.category == cfg.guest_category]
        # A copy in the guest downloads folder goes with its data. Anything else may be the title's
        # own files (Radarr/Sonarr move them in the background after the PUT), so it is kept.
        separate = [t.hash for t in guest if _safe_to_delete_files(t, cfg)]
        in_library = [t.hash for t in guest if not _safe_to_delete_files(t, cfg)]
        await qbit.delete(separate, delete_files=True)
        await qbit.delete(in_library, delete_files=False)
    except QbitError as exc:
        log.warning("removing the seeding torrent failed: %s", exc)
        return 0, "The title moved, but its seeding torrent could not be removed from the download client."
    warning = ""
    if in_library:
        warning = (
            "The seeding torrent was removed, but its files were kept because they are not in the "
            "guest downloads folder. Check the guest drive for a leftover copy."
        )
    return len(guest), warning
