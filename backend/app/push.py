"""Web Push notifications: request ready, ticket updated, title promoted, new announcement.

Each notification goes only to the subscriptions of the user it is about (or, for a server-wide
announcement, to every subscription). A subscription the push service reports as gone (404/410)
is deleted. Off while the VAPID settings are empty. A push failure never fails the action that
triggered it: it is logged and the action carries on.
"""

import asyncio
import json
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app import db
from app.config import settings

log = logging.getLogger(__name__)

PUSH_TIMEOUT_SECONDS = 10
# Push services answer these for a subscription that no longer exists.
GONE = {404, 410}


@dataclass(frozen=True)
class Message:
    title: str
    body: str = ""
    url: str = "/"  # page the notification opens

    def payload(self) -> str:
        return json.dumps({"title": self.title, "body": self.body, "url": self.url})


# Sends one payload to one subscription row and returns the push service's HTTP status (0 when
# it could not be reached). Tests replace `send` with a fake.
Sender = Callable[[sqlite3.Row, str], Awaitable[int]]


def _webpush_blocking(sub: sqlite3.Row, payload: str) -> int:
    from pywebpush import WebPushException, webpush

    info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
    try:
        res = webpush(
            info,
            payload,
            vapid_private_key=settings.vapid_private_key,
            vapid_claims={"sub": settings.vapid_subject},
            timeout=PUSH_TIMEOUT_SECONDS,
            ttl=24 * 3600,
        )
        return res.status_code
    except WebPushException as exc:
        return exc.response.status_code if exc.response is not None else 0


async def _webpush(sub: sqlite3.Row, payload: str) -> int:
    return await asyncio.to_thread(_webpush_blocking, sub, payload)


send: Sender = _webpush


async def notify(conn: sqlite3.Connection, user_id: int | None, message: Message) -> int:
    """Push `message` to `user_id`'s devices, or (None) to everyone's. Removes subscriptions that
    are gone. Returns how many were delivered. Never raises for a push failure."""
    if not settings.push_enabled():
        return 0
    subs = db.push_subscriptions(conn, user_id)
    if not subs:
        return 0
    payload = message.payload()
    results = await asyncio.gather(*(send(sub, payload) for sub in subs), return_exceptions=True)
    delivered = 0
    for sub, result in zip(subs, results, strict=True):
        if isinstance(result, BaseException):
            log.warning("push failed: %s", type(result).__name__)
        elif result in GONE:
            db.delete_push_subscription(conn, sub["endpoint"], sub["user_id"])
        elif 200 <= result < 300:
            delivered += 1
        else:
            log.warning("push service answered %s", result)
    return delivered


def _season_label(row: sqlite3.Row) -> str:
    if row["media_type"] == "season" and row["season_number"] is not None:
        return f"{row['title']}, season {row['season_number']}"
    return row["title"]


async def requests_ready(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> None:
    """Tell each requester that their movie or season is ready to watch (a main-library season
    someone asked for is in the main library, not in their quarters)."""
    for row in rows:
        if row["main"]:
            message = Message(ready_title(row), MAIN_READY_BODY, _url(ready_link(row)))
        else:
            message = Message(ready_title(row), "It is in your quarters now.", "/#/quarters")
        await notify(conn, row["user_id"], message)


MAIN_READY_BODY = "It is in the main library now."


def ready_title(row: sqlite3.Row) -> str:
    return f"{_season_label(row)} is ready"


def ready_link(row: sqlite3.Row) -> str | None:
    """The title page for a main-library season that is ready."""
    if row["media_type"] == "season" and row["tvdb_id"] is not None:
        return db.series_link(row["tvdb_id"])
    return None


def _url(link: str | None) -> str:
    """Where a notice's push opens: its title page, else the Log."""
    link = db.title_link(link)
    return f"/{link}" if link else "/#/log"


async def announced(
    conn: sqlite3.Connection, title: str, body: str, user_id: int | None, link: str | None = None
) -> None:
    """A new announcement: server-wide (None) or one user's message, such as "title promoted"."""
    await notify(conn, user_id, Message(title, body, _url(link)))


TICKET_STATUS_TEXT = {
    "open": "is open",
    "working": "is being worked on",
    "fixed": "is fixed",
    "closed": "could not be fixed",
    "needs_owner": "needs the owner",
}


async def ticket_updated(conn: sqlite3.Connection, ticket: sqlite3.Row) -> None:
    """Tell the guest who opened the ticket that its status changed. For whatever updates ticket
    statuses (the help-desk automation); nothing else calls it."""
    status = TICKET_STATUS_TEXT.get(ticket["status"], "was updated")
    await notify(
        conn, ticket["user_id"], Message(f"Your ticket for {ticket['title']} {status}", url="/#/flare")
    )
