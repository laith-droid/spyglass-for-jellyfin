"""Missing seasons of main-library shows (see app.season_asks).

`POST /api/season-asks` lets anyone signed in ask for one; it sends nothing to Sonarr. The
`/api/admin/...` routes (add now, the waiting asks, approve, decline) depend on `AdminUser`, so
guests get 403.
"""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import db, season_asks
from app.api.estimate import get_arrs, get_estimator
from app.api.tickets import clean_note
from app.auth import DB, AdminUser, CurrentUser
from app.config import settings
from app.estimate import Estimator
from app.integrations.arr import ArrError
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient

router = APIRouter()

NOTE_MAX = 500
Arrs = Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)]


def get_ask_config() -> season_asks.AskConfig:
    return season_asks.AskConfig(
        guest_root=settings.sonarr_guest_root_folder,
        profile_id=settings.sonarr_main_quality_profile_id or settings.sonarr_quality_profile_id,
    )


AskCfg = Annotated[season_asks.AskConfig, Depends(get_ask_config)]


class SeasonIn(BaseModel):
    tvdb_id: int = Field(gt=0)
    season_number: int = Field(ge=1)  # specials are not requestable


class AskIn(SeasonIn):
    note: str = Field(default="", max_length=NOTE_MAX)


class AskOut(BaseModel):
    id: int
    tvdb_id: int
    season_number: int
    title: str
    estimate: int
    status: str  # "waiting", "approved" or "declined"


class AskerOut(BaseModel):
    name: str
    note: str  # guest text: show as plain text only


class AdminAskOut(AskOut):
    error: str  # why the last approve failed, '' when it did not
    created_at: str
    askers: list[AskerOut]


class DeclineIn(BaseModel):
    message: str = Field(default="", max_length=1000)


def _out(row: sqlite3.Row) -> AskOut:
    return AskOut(
        id=row["id"],
        tvdb_id=row["tvdb_id"],
        season_number=row["season_number"],
        title=row["title"],
        estimate=row["estimate_bytes"],
        status=row["status"],
    )


def _admin_out(conn: sqlite3.Connection, row: sqlite3.Row) -> AdminAskOut:
    people = [AskerOut(name=p["user_name"], note=p["note"]) for p in db.askers(conn, row["id"])]
    return AdminAskOut(
        **_out(row).model_dump(), error=row["error"], created_at=row["created_at"], askers=people
    )


def _failed(exc: season_asks.NotAllowed) -> HTTPException:
    return HTTPException(exc.status_code, exc.reason)


def _configured() -> None:
    if not settings.sonarr_guest_root_folder:
        raise HTTPException(503, "Requests are not set up yet")


@router.post("/season-asks", status_code=201)
async def post_ask(
    body: AskIn,
    user: CurrentUser,
    conn: DB,
    arrs: Arrs,
    cfg: AskCfg,
    est: Annotated[Estimator, Depends(get_estimator)],
) -> AskOut:
    """Ask for a missing season of a main-library show. Asking again returns the same ask."""
    _configured()
    radarr, sonarr = arrs
    try:
        row = await season_asks.ask(
            conn,
            user_id=user.id,
            tvdb_id=body.tvdb_id,
            season_number=body.season_number,
            note=clean_note(body.note),
            cfg=cfg,
            radarr=radarr,
            sonarr=sonarr,
            estimator=est,
        )
    except season_asks.NotAllowed as exc:
        raise _failed(exc) from None
    except ArrError:
        raise HTTPException(502, "Sonarr is not reachable right now") from None
    return _out(row)


@router.post("/admin/main-seasons")
async def add_main_season(
    body: SeasonIn,
    admin_user: AdminUser,
    conn: DB,
    arrs: Arrs,
    cfg: AskCfg,
    est: Annotated[Estimator, Depends(get_estimator)],
) -> AskOut:
    """Add a missing season of a main-library show now: one monitor update and one search."""
    _configured()
    radarr, sonarr = arrs
    try:
        row = await season_asks.add_now(
            conn,
            admin_id=admin_user.id,
            tvdb_id=body.tvdb_id,
            season_number=body.season_number,
            cfg=cfg,
            radarr=radarr,
            sonarr=sonarr,
            estimator=est,
        )
    except season_asks.NotAllowed as exc:
        raise _failed(exc) from None
    except ArrError:
        raise HTTPException(502, "Sonarr is not reachable right now") from None
    return _out(row)


@router.get("/admin/season-asks")
def waiting(_admin: AdminUser, conn: DB) -> list[AdminAskOut]:
    """Asks waiting for an admin, oldest first, with who asked and their notes."""
    return [_admin_out(conn, row) for row in db.waiting_asks(conn)]


@router.post("/admin/season-asks/{ask_id}/approve")
async def approve(ask_id: int, admin_user: AdminUser, conn: DB, arrs: Arrs, cfg: AskCfg) -> AdminAskOut:
    _configured()
    _, sonarr = arrs
    try:
        row = await season_asks.approve(conn, ask_id=ask_id, admin_id=admin_user.id, cfg=cfg, sonarr=sonarr)
    except season_asks.NotAllowed as exc:
        raise _failed(exc) from None
    return _admin_out(conn, row)


@router.post("/admin/season-asks/{ask_id}/decline")
async def decline(ask_id: int, body: DeclineIn, admin_user: AdminUser, conn: DB) -> AdminAskOut:
    try:
        row = await season_asks.decline(
            conn, ask_id=ask_id, admin_id=admin_user.id, message=body.message.strip()
        )
    except season_asks.NotAllowed as exc:
        raise _failed(exc) from None
    return _admin_out(conn, row)
