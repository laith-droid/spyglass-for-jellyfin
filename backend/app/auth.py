"""Sessions and the `current_user()` dependency. Passwords and Jellyfin tokens are never stored or logged."""

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app import db
from app.config import normalise_id, settings

SESSION_COOKIE = "gl_session"
SESSION_MAX_AGE = 30 * 24 * 3600  # seconds


@dataclass(frozen=True)
class User:
    id: int
    jellyfin_id: str
    name: str
    role: str


def role_for(jellyfin_id: str) -> str:
    """Admin comes only from GL_ADMIN_USER_IDS; everyone else is a guest."""
    return "admin" if jellyfin_id.lower() in settings.admin_ids() else "guest"


NOT_ALLOWED = "This is the test version. Use your usual Spyglass link."


def is_allowed(jellyfin_id: str) -> bool:
    """Whether this account may use this copy: GL_ALLOWED_USER_IDS empty, listed, or an admin."""
    allowed = settings.allowed_ids()
    if not allowed:
        return True
    admins = {normalise_id(i) for i in settings.admin_ids()}
    return normalise_id(jellyfin_id) in allowed | admins


def _serializer() -> URLSafeTimedSerializer:
    if not settings.session_secret:
        raise HTTPException(503, "Sign-in is not configured (GL_SESSION_SECRET is empty)")
    return URLSafeTimedSerializer(settings.session_secret, salt="gl-session")


def make_session(user_id: int) -> str:
    return _serializer().dumps({"uid": user_id})


def read_session(value: str) -> int | None:
    try:
        data = _serializer().loads(value, max_age=SESSION_MAX_AGE)
    except BadSignature:
        return None
    uid = data.get("uid") if isinstance(data, dict) else None
    return uid if isinstance(uid, int) else None


def get_db() -> Iterator[sqlite3.Connection]:
    """One connection per request. FastAPI may open it on a worker thread and use it on the event loop
    thread, so the same-thread check is off; the connection is still used by one request at a time."""
    conn = db.connect(settings.database_path, check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()


DB = Annotated[sqlite3.Connection, Depends(get_db)]


def current_user(request: Request, conn: DB) -> User:
    """The signed-in user, or 401. Use as a dependency on every endpoint that needs a login."""
    cookie = request.cookies.get(SESSION_COOKIE)
    uid = read_session(cookie) if cookie else None
    row = db.get_user(conn, uid) if uid is not None else None
    if row is None:
        raise HTTPException(401, "Not signed in")
    # Checked on every request, so a session from before GL_ALLOWED_USER_IDS was set stops working.
    # 401 (not 403) so the app drops back to the sign-in page, which then shows NOT_ALLOWED.
    if not is_allowed(row["jellyfin_id"]):
        raise HTTPException(401, NOT_ALLOWED)
    # Role is re-derived on every request so removing an id from GL_ADMIN_USER_IDS takes effect at once.
    return User(
        id=row["id"], jellyfin_id=row["jellyfin_id"], name=row["name"], role=role_for(row["jellyfin_id"])
    )


CurrentUser = Annotated[User, Depends(current_user)]


def admin_user(user: CurrentUser) -> User:
    """The signed-in admin; 403 for guests. Use on every admin-only endpoint."""
    if user.role != "admin":
        raise HTTPException(403, "Only an admin can do this")
    return user


AdminUser = Annotated[User, Depends(admin_user)]
