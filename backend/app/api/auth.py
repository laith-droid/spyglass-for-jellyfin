"""Sign-in with the guest's own Jellyfin account, sign-out, and who-am-I."""

import hashlib
import secrets
import sqlite3
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import db
from app.auth import (
    DB,
    NOT_ALLOWED,
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    CurrentUser,
    User,
    is_allowed,
    make_session,
    read_session,
    role_for,
)
from app.config import settings
from app.integrations.jellyfin import JellyfinAuthError, JellyfinClient, JellyfinError, JellyfinKeyError

router = APIRouter()

# Identifies one TV, for the accounts saved on it. Browsers cap cookie lifetimes at 400 days.
DEVICE_COOKIE = "gl_device"
DEVICE_MAX_AGE = 400 * 24 * 3600  # seconds


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=256)
    # Jellyfin allows accounts without a password, so an empty one is passed through.
    password: str = Field(default="", max_length=1024)
    # Sent by TV mode: save the account on this TV.
    tv: bool = False


class Me(BaseModel):
    name: str
    role: str
    jellyfin_id: str


JELLYFIN_DOWN = "Jellyfin is not reachable right now"
JELLYFIN_KEY_REJECTED = "Spyglass can't sign in to Jellyfin. Ask the admin to check its API key."


def jellyfin_failed(exc: JellyfinError) -> HTTPException:
    """The 502 to send when a Jellyfin call with the server API key failed: a rejected key reads
    differently from Jellyfin being down, so the admin knows where to look."""
    return HTTPException(502, JELLYFIN_KEY_REJECTED if isinstance(exc, JellyfinKeyError) else JELLYFIN_DOWN)


async def get_jellyfin() -> AsyncIterator[JellyfinClient]:
    async with JellyfinClient(settings.jellyfin_url, settings.jellyfin_api_key) as client:
        yield client


def _me(user: User) -> Me:
    return Me(name=user.name, role=user.role, jellyfin_id=user.jellyfin_id)


def _set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_session(response: Response) -> None:
    response.delete_cookie(
        SESSION_COOKIE, httponly=True, samesite="lax", secure=settings.cookie_secure, path="/"
    )


def device_id(request: Request) -> str | None:
    """What the database knows this TV by (a hash of its cookie), or None without the cookie."""
    cookie = request.cookies.get(DEVICE_COOKIE)
    return hashlib.sha256(cookie.encode()).hexdigest() if cookie else None


def ensure_device(request: Request, response: Response) -> str:
    """This TV's id, giving it a cookie first if it has none; also renews the cookie."""
    cookie = request.cookies.get(DEVICE_COOKIE) or secrets.token_urlsafe(32)
    _set_cookie(response, DEVICE_COOKIE, cookie, DEVICE_MAX_AGE)
    return hashlib.sha256(cookie.encode()).hexdigest()


def session_for(response: Response, row: sqlite3.Row) -> Me:
    """Set the session cookie for this user row."""
    _set_cookie(response, SESSION_COOKIE, make_session(row["id"]), SESSION_MAX_AGE)
    role = role_for(row["jellyfin_id"])
    return _me(User(id=row["id"], jellyfin_id=row["jellyfin_id"], name=row["name"], role=role))


def is_disabled(jf_user: dict) -> bool:
    return bool((jf_user.get("Policy") or {}).get("IsDisabled"))


def sign_in(
    request: Request,
    response: Response,
    conn: sqlite3.Connection,
    jf_user: dict,
    *,
    tv: bool,
    fallback_name: str = "",
) -> Me:
    """What every Jellyfin sign-in (password or Quick Connect) ends in: the access rules, the user row,
    the session cookie and, on a TV, the account saved on it."""
    jellyfin_id = str(jf_user["Id"])
    if not is_allowed(jellyfin_id):
        raise HTTPException(403, NOT_ALLOWED)
    if is_disabled(jf_user):
        raise HTTPException(403, "This account is disabled")
    name = str(jf_user.get("Name") or fallback_name)
    row = db.upsert_user(conn, jellyfin_id, name, role_for(jellyfin_id))
    me = session_for(response, row)
    if tv:
        db.save_device_account(conn, ensure_device(request, response), row["id"])
    return me


@router.post("/login")
async def login(
    body: LoginBody,
    request: Request,
    response: Response,
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
    conn: DB,
) -> Me:
    if not settings.session_secret:
        raise HTTPException(503, "Sign-in is not configured (GL_SESSION_SECRET is empty)")
    try:
        jf_user = await jellyfin.authenticate_by_name(body.username, body.password)
    except JellyfinAuthError:
        raise HTTPException(401, "Wrong username or password") from None
    except JellyfinError:
        raise HTTPException(502, JELLYFIN_DOWN) from None

    return sign_in(request, response, conn, jf_user, tv=body.tv, fallback_name=body.username)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, conn: DB) -> None:
    # Signing out on a TV also forgets the account there; "Switch account" is how to keep it.
    device, cookie = device_id(request), request.cookies.get(SESSION_COOKIE)
    if device and cookie and (uid := read_session(cookie)) is not None:
        db.remove_device_account(conn, device, uid)
    clear_session(response)


@router.get("/me")
def me(user: CurrentUser) -> Me:
    return _me(user)


class Server(BaseModel):
    url: str


@router.get("/me/server")
def server(user: CurrentUser) -> Server:
    """The Jellyfin address to type into a Jellyfin app (welcome guide). Signed in only: the address
    is never shown to someone signed out."""
    return Server(url=(settings.jellyfin_public_url or settings.jellyfin_url).rstrip("/"))
