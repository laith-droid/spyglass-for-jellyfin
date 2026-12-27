"""The Deck: `GET /api/deck` (cards), `GET /api/deck/leaderboard`, gold anchors, and the opt-out."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app import deck
from app.api.auth import JELLYFIN_DOWN, get_jellyfin
from app.auth import DB, CurrentUser
from app.config import settings
from app.integrations.jellyfin import JellyfinClient, JellyfinError
from app.integrations.seerr import SeerrClient, get_seerr

router = APIRouter()

MAX_ANCHOR_IDS = 500  # more than the longest list of posters (a person's 200 credits)
ANCHOR_IDS = r"^(movie|series):[1-9][0-9]{0,9}(,(movie|series):[1-9][0-9]{0,9})*$"


class CardOut(BaseModel):
    kind: Literal["movie", "series"]
    id: int  # TMDB id for a movie, TVDB id for a show
    title: str
    year: int
    poster: str | None
    added_at: str
    added_by: str | None  # None: "New on the server" (no adder, no default)
    own: bool
    anchors: int
    anchored: bool
    play_url: str | None
    app_url: str | None


class AnchorOut(BaseModel):
    anchors: int
    anchored: bool
    own: bool  # you added it


class AnchorChangeOut(AnchorOut):
    total: int  # all-time, as the leaderboard counts them
    recent: int  # of those, given in the last 7 days


class RankOut(BaseModel):
    kind: Literal["movie", "series"]
    id: int  # TMDB id for a movie, TVDB id for a show
    title: str
    year: int
    poster: str | None
    anchors: int  # all-time
    recent: int  # of those, given in the last 7 days
    anchored: bool  # you gave yours, whenever
    added_by: str | None  # as on the cards
    play_url: str | None
    app_url: str | None


class DeckSetting(BaseModel):
    show_name: bool


@router.get("/deck")
async def get_deck(
    user: CurrentUser,
    conn: DB,
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
    seerr: Annotated[SeerrClient, Depends(get_seerr)],
) -> list[CardOut]:
    return await deck.feed(conn, user, jellyfin, seerr, settings.jellyfin_public_url or settings.jellyfin_url)


@router.get("/deck/leaderboard")
async def get_leaderboard(
    user: CurrentUser,
    conn: DB,
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
    seerr: Annotated[SeerrClient, Depends(get_seerr)],
) -> list[RankOut]:
    public_url = settings.jellyfin_public_url or settings.jellyfin_url
    try:
        return await deck.leaderboard(conn, user, jellyfin, seerr, public_url)
    except (JellyfinError, ValueError, TypeError, AttributeError):
        # An error, not an empty board: "no anchors yet" would be wrong.
        raise HTTPException(502, JELLYFIN_DOWN) from None


@router.get("/deck/anchors")
def get_anchors(
    user: CurrentUser,
    conn: DB,
    ids: Annotated[str, Query(max_length=10_000, pattern=ANCHOR_IDS)],
) -> dict[str, AnchorOut]:
    """The anchor state of a whole list of posters at once: `ids=movie:1,series:2`."""
    parts = ids.split(",")
    if len(parts) > MAX_ANCHOR_IDS:
        raise HTTPException(422, "Too many titles")
    keys = [(kind, int(ext)) for kind, _, ext in (p.partition(":") for p in parts)]
    states = deck.anchor_states(conn, user.id, keys)
    return {f"{kind}:{ext}": AnchorOut(**state) for (kind, ext), state in states.items()}


@router.get("/deck/anchor/{kind}/{ext_id}")
def get_anchor(kind: Literal["movie", "series"], ext_id: int, user: CurrentUser, conn: DB) -> AnchorOut:
    return AnchorOut(**deck.anchor_state(conn, user.id, (kind, ext_id)))


def _changed(conn: DB, user_id: int, key: deck.Key) -> AnchorChangeOut:
    return AnchorChangeOut(**deck.anchor_state(conn, user_id, key), **deck.title_counts(conn, key))


@router.put("/deck/anchor/{kind}/{ext_id}")
def put_anchor(kind: Literal["movie", "series"], ext_id: int, user: CurrentUser, conn: DB) -> AnchorChangeOut:
    """Give your one gold anchor to a title (your own too)."""
    if ext_id <= 0:
        raise HTTPException(404, "No such title")
    deck.set_anchor(conn, user.id, (kind, ext_id), True)
    return _changed(conn, user.id, (kind, ext_id))


@router.delete("/deck/anchor/{kind}/{ext_id}")
def delete_anchor(
    kind: Literal["movie", "series"], ext_id: int, user: CurrentUser, conn: DB
) -> AnchorChangeOut:
    deck.set_anchor(conn, user.id, (kind, ext_id), False)
    return _changed(conn, user.id, (kind, ext_id))


@router.get("/me/deck")
def get_setting(user: CurrentUser, conn: DB) -> DeckSetting:
    return DeckSetting(show_name=deck.show_name(conn, user.id))


@router.put("/me/deck")
def put_setting(body: DeckSetting, user: CurrentUser, conn: DB) -> DeckSetting:
    deck.set_show_name(conn, user.id, body.show_name)
    return DeckSetting(show_name=body.show_name)
