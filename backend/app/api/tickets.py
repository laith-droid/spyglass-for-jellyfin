"""Help-desk tickets. A guest picks a movie, show, season or episode from the library, one or more problems,
and an optional note.

The item must exist in Jellyfin (as the guest sees it); its title comes from Jellyfin, not from the
guest. The note is guest text: stored and returned as plain data, never rendered as HTML and never
read as instructions. the helper reads unresolved tickets through `GET /tickets/open` with a shared secret.
"""

import hmac
import re
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator

from app import db
from app.api.auth import get_jellyfin, jellyfin_failed
from app.auth import DB, CurrentUser
from app.config import settings
from app.integrations.jellyfin import JellyfinClient, JellyfinError

router = APIRouter()

NOTE_MAX = 500
# Unresolved tickets one guest may have at a time, so the help desk cannot be flooded.
MAX_UNRESOLVED_PER_USER = 10
# Jellyfin item ids are hex GUIDs (with or without dashes).
ITEM_ID = r"^[A-Za-z0-9-]{1,64}$"
# Control characters other than newline and tab are dropped from notes.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

Jellyfin = Annotated[JellyfinClient, Depends(get_jellyfin)]


Issue = Literal["missing_subtitles", "dubbed_edition", "wont_play", "other"]
# The words shown to people (the same ones as ISSUES in frontend/src/lib/states.ts).
ISSUE_WORDS = {
    "missing_subtitles": "Missing subtitles",
    "dubbed_edition": "Want a dubbed edition",
    "wont_play": "Won't play",
    "other": "Something else",
}
# Jellyfin item type -> ticket media_type.
MEDIA_TYPES = {"Movie": "movie", "Series": "series", "Season": "season", "Episode": "episode"}


class TicketIn(BaseModel):
    item_id: str = Field(pattern=ITEM_ID)
    issues: list[Issue] | None = Field(default=None, min_length=1, max_length=4)
    # The old single form, still sent by a page or TV left open during an update.
    issue: Issue | None = None
    note: str = Field(default="", max_length=NOTE_MAX)

    @field_validator("issues")
    @classmethod
    def no_duplicates(cls, value: list[str] | None) -> list[str] | None:
        if value and len(set(value)) != len(value):
            raise ValueError("The same problem is listed twice")
        return value

    @model_validator(mode="after")
    def at_least_one(self) -> "TicketIn":
        if self.issues is None:
            if self.issue is None:
                raise ValueError("Say what is wrong")
            self.issues = [self.issue]
        return self


class TicketOut(BaseModel):
    id: int
    media_type: str  # "movie", "series", "season" or "episode"
    jellyfin_item_id: str
    title: str
    issue: str  # the first of `issues`
    issues: list[str]
    note: str  # plain text
    status: str  # "open", "working", "needs_owner", "fixed" or "closed" (could not be fixed)
    created_at: str
    updated_at: str


class LibraryTitle(BaseModel):
    id: str
    kind: Literal["movie", "series"]
    title: str
    year: int | None


class LibraryEpisode(BaseModel):
    id: str
    season: int | None
    episode: int | None
    title: str
    season_id: str | None = None


def ticket_out(row: sqlite3.Row) -> TicketOut:
    values = {k: row[k] for k in TicketOut.model_fields}
    values["issues"] = row["issues"].split(",")
    return TicketOut(**values)


def issue_words(row: sqlite3.Row) -> str:
    """Every problem of a ticket in plain words, e.g. "Missing subtitles · Won't play"."""
    return " · ".join(ISSUE_WORDS.get(i, i) for i in row["issues"].split(","))


def clean_note(note: str) -> str:
    return _CONTROL.sub("", note).strip()


def item_title(item: dict) -> str:
    """A readable title for a Jellyfin item: "Dune (2021)", "Show · All episodes", "Show · Season 1"
    or "Show S01E02 · Pilot"."""
    name = str(item.get("Name") or "").strip()
    if item.get("Type") == "Series":
        return f"{name} · All episodes" if name else name
    if item.get("Type") == "Season":
        number = item.get("IndexNumber")
        # Season 0 (specials) and unnumbered seasons keep Jellyfin's own name.
        season = f"Season {number}" if isinstance(number, int) and number > 0 else name
        return " · ".join(p for p in (str(item.get("SeriesName") or "").strip(), season) if p)
    if item.get("Type") == "Episode":
        season, episode = item.get("ParentIndexNumber"), item.get("IndexNumber")
        code = f"S{season:02d}E{episode:02d}" if isinstance(season, int) and isinstance(episode, int) else ""
        parts = [str(item.get("SeriesName") or "").strip(), code]
        head = " ".join(p for p in parts if p)
        return f"{head} · {name}" if head and name else head or name
    year = item.get("ProductionYear")
    return f"{name} ({year})" if name and isinstance(year, int) else name


@router.get("/tickets/titles")
async def library_titles(
    user: CurrentUser, jellyfin: Jellyfin, q: Annotated[str, Query(min_length=2, max_length=100)]
) -> list[LibraryTitle]:
    """Movies and series in the library (as the guest sees it) matching `q`, to pick from."""
    try:
        items = await jellyfin.search_items(user.jellyfin_id, q.strip())
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None
    out = []
    for i in items:
        kind = {"Movie": "movie", "Series": "series"}.get(i.get("Type"))
        if kind and i.get("Id"):
            year = i.get("ProductionYear")
            out.append(
                LibraryTitle(
                    id=i["Id"],
                    kind=kind,
                    title=i.get("Name") or "",
                    year=year if isinstance(year, int) else None,
                )
            )
    return out


@router.get("/tickets/episodes")
async def library_episodes(
    user: CurrentUser, jellyfin: Jellyfin, series_id: Annotated[str, Query(pattern=ITEM_ID)]
) -> list[LibraryEpisode]:
    """Episodes of one series in the library, in season and episode order."""
    try:
        items = await jellyfin.series_episodes(user.jellyfin_id, series_id)
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None
    eps = [
        LibraryEpisode(
            id=i["Id"],
            season=i.get("ParentIndexNumber"),
            episode=i.get("IndexNumber"),
            title=i.get("Name") or "",
            season_id=i.get("SeasonId"),
        )
        for i in items
        if i.get("Id") and i.get("Type", "Episode") == "Episode"
    ]
    return sorted(eps, key=lambda e: (e.season is None, e.season or 0, e.episode or 0))


@router.post("/tickets", status_code=201)
async def open_ticket(body: TicketIn, user: CurrentUser, conn: DB, jellyfin: Jellyfin) -> TicketOut:
    if len(db.unresolved_tickets(conn, user.id)) >= MAX_UNRESOLVED_PER_USER:
        raise HTTPException(429, "You have too many open tickets. Wait for some to be fixed first.")
    try:
        item = await jellyfin.get_item(user.jellyfin_id, body.item_id)
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None
    if item is None:
        raise HTTPException(404, "That title is not in the library")
    media_type = MEDIA_TYPES.get(item.get("Type"))
    if media_type is None:
        raise HTTPException(422, "Pick a movie, a show, a season or an episode")
    row = db.add_ticket(
        conn,
        user_id=user.id,
        media_type=media_type,
        jellyfin_item_id=item["Id"],
        title=item_title(item),
        issue=body.issues[0],
        issues=body.issues,
        note=clean_note(body.note),
    )
    return ticket_out(row)


@router.get("/tickets")
def my_tickets(user: CurrentUser, conn: DB) -> list[TicketOut]:
    """Only the signed-in user's own tickets, newest first."""
    return [ticket_out(r) for r in db.tickets_of(conn, user.id, dismissed=False)]


@router.post("/tickets/{ticket_id}/dismiss", status_code=204)
def dismiss_ticket(ticket_id: int, user: CurrentUser, conn: DB) -> None:
    """Hide one of the user's answered flares from their list. Still-burning ones cannot be hidden."""
    result = db.dismiss_ticket(conn, user.id, ticket_id)
    if result == "missing":
        raise HTTPException(404, "No such flare")
    if result == "burning":
        raise HTTPException(409, "That flare is still burning")


def helpdesk(x_helpdesk_secret: Annotated[str | None, Header()] = None) -> None:
    """Allow the call only with the shared secret; closed while GL_HELPDESK_SECRET is empty."""
    secret = settings.helpdesk_secret
    if (
        not secret
        or not x_helpdesk_secret
        or not hmac.compare_digest(x_helpdesk_secret.encode(), secret.encode())
    ):
        raise HTTPException(401, "Missing or wrong the helper secret")


@router.get("/tickets/open", dependencies=[Depends(helpdesk)])
def open_tickets(conn: DB) -> list[TicketOut]:
    """Every "open" or "working" ticket, oldest first, for the helper. The note is quoted guest data."""
    return [ticket_out(r) for r in db.unresolved_tickets(conn)]
