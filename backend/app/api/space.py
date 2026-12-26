"""A guest asking for more space. Asking never changes the budget; an admin decides on the Bridge.

Kept apart from help-desk tickets on purpose: it names no title, and the helper (which reads open
tickets) must never see it. The note is guest text: cleaned like a Flare note, stored and returned
as plain data.
"""

import sqlite3

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import db
from app.api.tickets import NOTE_MAX, clean_note
from app.auth import DB, CurrentUser

router = APIRouter()

GB = 1e9  # decimal GB, the unit the app shows
MAX_ASK_GB = 1_000_000  # 1 PB: anything above is a typo


class SpaceRequestIn(BaseModel):
    gb: float | None = Field(default=None, gt=0, le=MAX_ASK_GB)  # how many more GB; optional
    note: str = Field(default="", max_length=NOTE_MAX)


class SpaceRequestOut(BaseModel):
    id: int
    bytes: int | None  # how much more was asked for; None = no amount given
    note: str  # plain text
    status: str  # "waiting", "granted" or "declined"
    created_at: str


def space_out(row: sqlite3.Row) -> SpaceRequestOut:
    return SpaceRequestOut(**{k: row[k] for k in SpaceRequestOut.model_fields})


@router.get("/me/space-request")
def my_space_request(user: CurrentUser, conn: DB) -> SpaceRequestOut | None:
    """The signed-in user's waiting request, or null."""
    row = db.waiting_space_request(conn, user.id)
    return space_out(row) if row else None


@router.post("/me/space-request", status_code=201)
def ask_for_space(body: SpaceRequestIn, user: CurrentUser, conn: DB) -> SpaceRequestOut:
    amount = round(body.gb * GB) if body.gb is not None else None
    try:
        row = db.add_space_request(conn, user.id, amount or None, clean_note(body.note))
    except sqlite3.IntegrityError:
        conn.rollback()
        raise HTTPException(409, "You already asked for more space. An admin will answer soon.") from None
    db.log_event(conn, user.id, "space_requested", str(row["id"]))
    conn.commit()
    return space_out(row)
