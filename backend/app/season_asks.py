"""Missing seasons of main-library shows: an admin adds them, a guest asks and an admin decides.

Only one season of a series Sonarr already keeps outside the guest root folder, which is neither
monitored nor has files, is in scope. Movies, new shows and guest-library shows go through
app.requests as before, for admins too.

- An admin's add (`add_now`) and an approve (`approve`) do the same thing: check again that the
  season is still missing and the show still in the main library, then one monitor update of that
  season on the existing series (Sonarr monitors its episodes with it; folder, quality profile
  and tags stay as they are, no guest tag is added) and one search for that season. Approving an
  ask that is already approved does nothing, so pressing twice never searches twice.
- A guest's ask (`ask`) only reads from Sonarr and stores the ask: nothing is added, monitored or
  searched until an admin approves. At most one waiting ask per season; a second guest joins it.
  Each guest has at most `MAX_WAITING_PER_USER` waiting asks. The note is guest text: stored and
  shown as plain data, never acted on.
- None of it touches budgets, ownership or the guest drive: the season has no guest owner, so it
  never shows in anyone's quarters, counts in no one's usage and cannot be removed by a guest.
  Each asker gets a ledger row with `main` set ("main_added", never reserved) so app.usage and
  app.arrival can tell them when it is ready.
- Askers get a Log entry and a push on approve and decline; admins get one when a new ask arrives.
"""

import logging
import sqlite3
from dataclasses import dataclass

from app import db, push
from app.auth import role_for
from app.estimate import Estimator, episodes_in
from app.integrations.arr import ArrError
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import Series, SonarrClient
from app.requests import _lock, is_guest_series

log = logging.getLogger(__name__)

MAX_WAITING_PER_USER = 10


@dataclass(frozen=True)
class AskConfig:
    guest_root: str  # the Sonarr guest root folder: anything outside it is main library
    profile_id: int  # quality profile the estimate is made for


class NotAllowed(Exception):
    """Nothing was sent to Sonarr; `reason` is shown as is."""

    def __init__(self, reason: str, status_code: int):
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


def label(title: str, season_number: int) -> str:
    return f"{title}, season {season_number}"


async def missing_main_season(
    sonarr: SonarrClient, tvdb_id: int, season_number: int, guest_root: str
) -> Series:
    """The main-library series when this season of it is missing, else `NotAllowed`. Reads only."""
    series = await sonarr.series_by_tvdb(tvdb_id)
    if series is None or not guest_root or is_guest_series(series, guest_root):
        raise NotAllowed("Only a missing season of a show in the main library can be asked for here.", 409)
    season = next((s for s in series.seasons if s.season_number == season_number), None)
    if season is None:
        raise NotAllowed("No such season", 404)
    files = season.statistics.episode_file_count if season.statistics else 0
    if season.monitored or files > 0:
        raise NotAllowed("This season is already on the server.", 409)
    return series


async def _estimate(
    series: Series, season_number: int, cfg: AskConfig, estimator: Estimator, radarr, sonarr
) -> int:
    season = next(s for s in series.seasons if s.season_number == season_number)
    return episodes_in(season) * await estimator.episode(radarr, sonarr, cfg.profile_id, series.runtime)


async def _open_or_join(
    conn, *, user_id, tvdb_id, season_number, note, cfg, radarr, sonarr, estimator
) -> tuple[int, bool]:
    """Join the waiting ask for the season, or open one. Returns (ask id, opened). Commits."""
    series = await missing_main_season(sonarr, tvdb_id, season_number, cfg.guest_root)
    existing = db.waiting_ask(conn, tvdb_id, season_number)
    if existing is not None:
        ask_id, opened = existing["id"], False
    else:
        estimate = await _estimate(series, season_number, cfg, estimator, radarr, sonarr)
        ask_id = db.add_ask(
            conn, tvdb_id=tvdb_id, season_number=season_number, title=series.title, estimate_bytes=estimate
        )
        opened = True
    db.join_ask(conn, ask_id, user_id, note)
    conn.commit()
    return ask_id, opened


async def ask(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    tvdb_id: int,
    season_number: int,
    note: str,
    cfg: AskConfig,
    radarr: RadarrClient,
    sonarr: SonarrClient,
    estimator: Estimator,
) -> sqlite3.Row:
    """Ask for the season (or join the waiting ask) and return the ask. Sends nothing to Sonarr.
    Raises `NotAllowed`; `ArrError` from the reads passes through."""
    async with _lock:
        existing = db.waiting_ask(conn, tvdb_id, season_number)
        if existing is not None and any(r["user_id"] == user_id for r in db.askers(conn, existing["id"])):
            return existing  # asked before: the same answer, nothing new
        if len(db.waiting_asks_of(conn, user_id)) >= MAX_WAITING_PER_USER:
            raise NotAllowed(
                "You have many seasons waiting already. Wait for an admin to answer some first.", 429
            )
        ask_id, opened = await _open_or_join(
            conn,
            user_id=user_id,
            tvdb_id=tvdb_id,
            season_number=season_number,
            note=note,
            cfg=cfg,
            radarr=radarr,
            sonarr=sonarr,
            estimator=estimator,
        )
    row = db.get_ask(conn, ask_id)
    if opened:
        await _tell_admins(conn, row)
    return row


async def add_now(
    conn: sqlite3.Connection,
    *,
    admin_id: int,
    tvdb_id: int,
    season_number: int,
    cfg: AskConfig,
    radarr: RadarrClient,
    sonarr: SonarrClient,
    estimator: Estimator,
) -> sqlite3.Row:
    """An admin adds the season to the main library now. Guests who asked for it are told, as on
    approve. Raises `NotAllowed` (502 when Sonarr refused the update)."""
    async with _lock:
        ask_id, _ = await _open_or_join(
            conn,
            user_id=admin_id,
            tvdb_id=tvdb_id,
            season_number=season_number,
            note="",
            cfg=cfg,
            radarr=radarr,
            sonarr=sonarr,
            estimator=estimator,
        )
    return await approve(conn, ask_id=ask_id, admin_id=admin_id, cfg=cfg, sonarr=sonarr)


async def approve(
    conn: sqlite3.Connection, *, ask_id: int, admin_id: int, cfg: AskConfig, sonarr: SonarrClient
) -> sqlite3.Row:
    """Monitor and search the season once, mark the ask approved and tell the askers. Raises
    `NotAllowed`; when the check or Sonarr fails the ask stays waiting with `error` set."""
    async with _lock:
        row = db.get_ask(conn, ask_id)
        if row is None:
            raise NotAllowed("No such ask", 404)
        if row["status"] == "approved":
            return row  # pressed twice: nothing more is sent
        if row["status"] != "waiting":
            raise NotAllowed(f"This ask is already {row['status']}.", 409)
        tvdb_id, number = row["tvdb_id"], row["season_number"]
        try:
            series = await missing_main_season(sonarr, tvdb_id, number, cfg.guest_root)
            await sonarr.monitor_season(series.id, number)
        except (NotAllowed, ArrError) as exc:
            reason = exc.reason if isinstance(exc, NotAllowed) else "Sonarr did not take it. Try again later."
            db.set_ask_error(conn, ask_id, reason)
            conn.commit()
            if isinstance(exc, ArrError):
                log.warning("approving season %s of tvdb %s failed: %s", number, tvdb_id, exc)
                raise NotAllowed(reason, 502) from None
            raise
        db.decide_ask(conn, ask_id, "approved", admin_id)
        people = db.askers(conn, ask_id)
        for person in people:
            db.record_request(
                conn,
                user_id=person["user_id"],
                media_type="season",
                tvdb_id=tvdb_id,
                season_number=number,
                title=row["title"],
                estimate_bytes=row["estimate_bytes"],
                state="main_added",
                main=True,
            )
        db.log_event(conn, admin_id, "season_ask_approved", str(ask_id))
        conn.commit()
        # The one search for this season. A failure is logged, never retried: the season is
        # monitored now, so its episodes still arrive, and the owner can search by hand in Sonarr.
        try:
            await sonarr.search_season(series.id, number)
        except Exception:
            log.warning("season search failed for series %s season %s", series.id, number)
    name = label(row["title"], number)
    for person in people:
        if person["user_id"] != admin_id:
            await _tell(
                conn,
                person["user_id"],
                f"{name} is on its way",
                "An admin added it to the main library. You will hear here when it is ready.",
                row["tvdb_id"],
            )
    return db.get_ask(conn, ask_id)


async def decline(conn: sqlite3.Connection, *, ask_id: int, admin_id: int, message: str = "") -> sqlite3.Row:
    """Mark the ask declined (no Sonarr call) and tell the askers. Declining twice changes nothing."""
    async with _lock:
        row = db.get_ask(conn, ask_id)
        if row is None:
            raise NotAllowed("No such ask", 404)
        if row["status"] == "declined":
            return row
        if not db.decide_ask(conn, ask_id, "declined", admin_id, message):
            raise NotAllowed(f"This ask is already {row['status']}.", 409)
        db.log_event(conn, admin_id, "season_ask_declined", str(ask_id))
        conn.commit()
        people = db.askers(conn, ask_id)
    name = label(row["title"], row["season_number"])
    for person in people:
        if person["user_id"] != admin_id:
            await _tell(conn, person["user_id"], f"No to {name} for now", message, row["tvdb_id"])
    return db.get_ask(conn, ask_id)


async def _tell(conn: sqlite3.Connection, user_id: int, title: str, body: str, tvdb_id: int) -> None:
    """A Log entry and, where turned on, a push, both opening the show's title page. Never fails the
    action."""
    link = db.series_link(tvdb_id)
    db.add_announcement(conn, title, body, user_id, link=link)
    await push.announced(conn, title, body, user_id, link)


async def _tell_admins(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    title = f"Someone asked for {label(row['title'], row['season_number'])}"
    body = "It is waiting on the Bridge for an admin to approve or decline."
    for user in db.all_users(conn):
        if role_for(user["jellyfin_id"]) == "admin":
            await _tell(conn, user["id"], title, body, row["tvdb_id"])
