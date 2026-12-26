"""TV mode's "Who's watching?": the accounts saved on one TV, and adding one with Jellyfin Quick Connect.

A TV is known only by its long-lived device cookie. It can list, open and remove the accounts saved on
it, nothing else. The Quick Connect secret stays here; the TV gets the code and a pending id."""

import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app import db
from app.api.auth import (
    JELLYFIN_DOWN,
    Me,
    clear_session,
    device_id,
    ensure_device,
    get_jellyfin,
    is_disabled,
    jellyfin_failed,
    session_for,
    sign_in,
)
from app.auth import DB, NOT_ALLOWED, SESSION_COOKIE, is_allowed, read_session
from app.config import settings
from app.integrations.jellyfin import (
    JellyfinAuthError,
    JellyfinClient,
    JellyfinError,
    JellyfinQuickConnectOff,
)

router = APIRouter()

Jellyfin = Annotated[JellyfinClient, Depends(get_jellyfin)]

UNUSED_FOR = timedelta(days=180)
NOT_SAVED = "That account isn't saved on this TV. Add it again."
GONE = "This account can't sign in any more."
EXPIRED = "That code has expired."
QUICK_CONNECT_OFF = "Quick Connect is off on the server. Sign in with your password."

PENDING_SECONDS = 300.0
# Starting needs no sign-in, so the number of waiting codes is bounded.
MAX_PENDING = 50


@dataclass(frozen=True)
class Pending:
    secret: str
    device: str
    expires: float


# pending id -> the Quick Connect it stands for. In memory: a restart just means a new code.
_pending: dict[str, Pending] = {}
_now = time.monotonic


class Account(BaseModel):
    user_id: int
    name: str
    image_url: str


class SwitchBody(BaseModel):
    user_id: int


class Started(BaseModel):
    pending: str
    code: str


class Poll(BaseModel):
    status: Literal["waiting", "done"]
    me: Me | None = None


def expire_accounts(conn: sqlite3.Connection) -> None:
    db.expire_device_accounts(conn, (datetime.now(UTC) - UNUSED_FOR).isoformat(timespec="seconds"))


@router.get("/device/accounts")
def accounts(request: Request, response: Response, conn: DB) -> list[Account]:
    if device_id(request) is None:
        return []
    expire_accounts(conn)
    device = ensure_device(request, response)
    return [
        Account(user_id=row["id"], name=row["name"], image_url=f"/api/img/device/{row['id']}")
        for row in db.device_accounts(conn, device)
        if is_allowed(row["jellyfin_id"])
    ]


@router.post("/device/switch")
async def switch(body: SwitchBody, request: Request, response: Response, jellyfin: Jellyfin, conn: DB) -> Me:
    expire_accounts(conn)
    device = device_id(request)
    row = db.device_account(conn, device, body.user_id) if device else None
    if row is None:
        raise HTTPException(403, NOT_SAVED)
    if not is_allowed(row["jellyfin_id"]):
        raise HTTPException(403, NOT_ALLOWED)
    # No password is asked, so Jellyfin is asked whether the account still exists and may sign in.
    try:
        jf_user = await jellyfin.find_user(row["jellyfin_id"])
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None
    if jf_user is None or is_disabled(jf_user):
        db.remove_device_account(conn, device, row["id"])
        raise HTTPException(403, GONE)
    db.save_device_account(conn, ensure_device(request, response), row["id"])
    return session_for(response, row)


@router.delete("/device/accounts/{user_id}", status_code=204)
def remove(user_id: int, request: Request, response: Response, conn: DB) -> None:
    device = device_id(request)
    if device is None or db.device_account(conn, device, user_id) is None:
        raise HTTPException(404, NOT_SAVED)
    db.remove_device_account(conn, device, user_id)
    # The removed account may be the one still signed in on this TV.
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie and read_session(cookie) == user_id:
        clear_session(response)


@router.post("/auth/quickconnect/start")
async def quick_connect_start(request: Request, response: Response, jellyfin: Jellyfin) -> Started:
    if not settings.session_secret:
        raise HTTPException(503, "Sign-in is not configured (GL_SESSION_SECRET is empty)")
    device = ensure_device(request, response)
    try:
        code, secret = await jellyfin.quick_connect_initiate(_jellyfin_device(device))
    except JellyfinQuickConnectOff:
        raise HTTPException(409, QUICK_CONNECT_OFF) from None
    except JellyfinError:
        raise HTTPException(502, JELLYFIN_DOWN) from None
    now = _now()
    # Expired codes go, and so does this TV's previous one.
    for key in [k for k, p in _pending.items() if p.expires <= now or p.device == device]:
        del _pending[key]
    while len(_pending) >= MAX_PENDING:
        del _pending[next(iter(_pending))]
    pending = secrets.token_urlsafe(16)
    _pending[pending] = Pending(secret, device, now + PENDING_SECONDS)
    return Started(pending=pending, code=code)


def _jellyfin_device(device: str) -> str:
    return f"spyglass-tv-{device[:16]}"


@router.get("/auth/quickconnect/{pending}")
async def quick_connect_poll(
    pending: str, request: Request, response: Response, jellyfin: Jellyfin, conn: DB
) -> Poll:
    entry = _pending.get(pending)
    # Only the TV that asked for the code can collect the sign-in.
    if entry is None or entry.device != device_id(request):
        raise HTTPException(410, EXPIRED)
    if entry.expires <= _now():
        del _pending[pending]
        raise HTTPException(410, EXPIRED)
    jf_device = _jellyfin_device(entry.device)
    try:
        authorized = await jellyfin.quick_connect_authorized(entry.secret, jf_device)
        if authorized is None:
            _pending.pop(pending, None)
            raise HTTPException(410, EXPIRED)
        if not authorized:
            return Poll(status="waiting")
        jf_user = await jellyfin.authenticate_with_quick_connect(entry.secret, jf_device)
    except JellyfinAuthError:
        _pending.pop(pending, None)
        raise HTTPException(401, "Jellyfin refused that sign-in. Try a new code.") from None
    except JellyfinError:
        raise HTTPException(502, JELLYFIN_DOWN) from None
    _pending.pop(pending, None)
    return Poll(status="done", me=sign_in(request, response, conn, jf_user, tv=True))
