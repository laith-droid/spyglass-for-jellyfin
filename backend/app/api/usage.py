"""The signed-in user's storage use: bytes on disk plus requests still on their way."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import db
from app.auth import DB, CurrentUser
from app.integrations.arr import ArrError
from app.usage import UsageTracker, tracker

router = APIRouter()


class UsageOut(BaseModel):
    movies: int
    tv: int
    # Estimates of requests still on their way: the same figure the budget check adds.
    reserved: int
    budget: int


def get_tracker() -> UsageTracker:
    return tracker


@router.get("/me/usage")
async def my_usage(
    user: CurrentUser, conn: DB, usage: Annotated[UsageTracker, Depends(get_tracker)]
) -> UsageOut:
    if not usage.ready:
        # Only before the first background run finished; afterwards the snapshot is served.
        try:
            await usage.refresh_from_settings()
        except ArrError:
            raise HTTPException(502, "Radarr or Sonarr is not reachable right now") from None
    mine = usage.get(user.id)
    row = db.get_user(conn, user.id)
    return UsageOut(
        movies=mine.movies,
        tv=mine.tv,
        reserved=db.reserved_bytes(conn, user.id),
        budget=row["budget_bytes"] if row else 0,
    )
