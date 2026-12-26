"""News: server-wide announcements and per-account messages, newest first, with an unread count.

Opening the News page marks what it showed as read. Only admins post; a message with `user_id`
is visible to that user alone. Text is stored and returned as plain data.
"""

import sqlite3

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import db, push
from app.auth import DB, CurrentUser

router = APIRouter()


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=4000)
    # None = everyone; otherwise the app user id the message is for.
    user_id: int | None = Field(default=None, gt=0)


class AnnouncementOut(BaseModel):
    id: int
    title: str
    body: str
    personal: bool  # True = only for this user
    # '' = a plain notice; 'rescued' / 'lost' = the verdict on one of the user's flares
    kind: str = ""
    link: str | None = None  # a title page in the app, opened from the Log
    read: bool
    created_at: str


class ReadIn(BaseModel):
    # Mark only up to this id, so something posted while the page was open stays unread.
    up_to_id: int | None = None


class UnreadOut(BaseModel):
    unread: int


def _out(row: sqlite3.Row) -> AnnouncementOut:
    return AnnouncementOut(
        id=row["id"],
        title=row["title"],
        body=row["body"],
        personal=row["user_id"] is not None,
        kind=row["kind"],
        link=row["link"],
        read=bool(row["read"]),
        created_at=row["created_at"],
    )


@router.get("/announcements")
def my_announcements(user: CurrentUser, conn: DB) -> list[AnnouncementOut]:
    """Server-wide announcements and the signed-in user's own messages, newest first."""
    return [_out(r) for r in db.announcements_for(conn, user.id)]


@router.get("/announcements/unread")
def unread(user: CurrentUser, conn: DB) -> UnreadOut:
    return UnreadOut(unread=db.unread_announcements(conn, user.id))


@router.post("/announcements/read")
def mark_read(body: ReadIn, user: CurrentUser, conn: DB) -> UnreadOut:
    """Called when the News page is opened. Returns the unread count left."""
    db.mark_announcements_read(conn, user.id, body.up_to_id)
    return UnreadOut(unread=db.unread_announcements(conn, user.id))


@router.post("/announcements/{announcement_id}/dismiss", status_code=204)
def dismiss(announcement_id: int, user: CurrentUser, conn: DB) -> None:
    """Clear one notice from this user's Log only; it stays for everyone else and in the database."""
    if not db.dismiss_announcement(conn, user.id, announcement_id):
        raise HTTPException(404, "No such notice")


@router.post("/announcements", status_code=201)
async def post_announcement(body: AnnouncementIn, user: CurrentUser, conn: DB) -> dict:
    if user.role != "admin":
        raise HTTPException(403, "Only an admin can post announcements")
    title = body.title.strip()
    if not title:
        raise HTTPException(422, "A title is needed")
    if body.user_id is not None and db.get_user(conn, body.user_id) is None:
        raise HTTPException(404, "No such user")
    text = body.body.strip()
    announcement_id = db.add_announcement(conn, title, text, body.user_id)
    await push.announced(conn, title, text, body.user_id)
    return {"id": announcement_id}
