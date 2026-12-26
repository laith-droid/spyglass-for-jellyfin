"""Usage events: which pages and features people use, for the media-stats collector.

One `events` row per action: kind and a short fixed-shape detail, never search text, addresses or
user agents. The front end reports; every kind and detail is checked here, so a client can not
store free text. A visit is kept at most once per user per half hour (in memory: a restart only
means one extra row)."""

import re
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import db
from app.auth import DB, CurrentUser

router = APIRouter()

VISIT_EVERY = 30 * 60.0
MAX_VISITORS = 5000

# user id -> when their last visit row was written (monotonic seconds)
_last_visit: dict[int, float] = {}

PATH = re.compile(r"^/[A-Za-z0-9_\-./#]{0,119}$")
COUNT = re.compile(r"^[0-9]{1,6}$")
INSTALL = {"ios", "android", "other"}
OPEN = {"movie", "season"}
PLAY = {"app", "jellyfin", "web", "tv"}
EMPTY_KINDS = {"deck_view", "log_view"}


class EventIn(BaseModel):
    kind: str = Field(max_length=20)
    detail: str = Field(default="", max_length=130)


def valid(kind: str, detail: str) -> bool:
    if kind == "visit":
        path, _, app = detail.partition(" ")
        return bool(PATH.match(path)) and app in ("", "app")
    if kind == "search":
        return bool(COUNT.match(detail))
    if kind == "request_open":
        return detail in OPEN
    if kind == "install_view":
        return detail in INSTALL
    if kind == "play_tap":
        return detail in PLAY
    return kind in EMPTY_KINDS and detail == ""


@router.post("/me/events", status_code=204)
def add_event(body: EventIn, user: CurrentUser, conn: DB) -> None:
    if not valid(body.kind, body.detail):
        raise HTTPException(422, "Unknown event.")
    if body.kind == "visit":
        now = time.monotonic()
        last = _last_visit.get(user.id)
        if last is not None and now - last < VISIT_EVERY:
            return
        if len(_last_visit) >= MAX_VISITORS:
            _last_visit.clear()
        _last_visit[user.id] = now
    db.log_event(conn, user.id, body.kind, body.detail)
    conn.commit()
