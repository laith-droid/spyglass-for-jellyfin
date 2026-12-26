"""Recommendations for the main library. A guest suggests a title; the owner or an admin decides.

Storing one never calls Radarr/Sonarr and never counts against the guest's budget. Title and note
are guest text: stored and shown as data only.
"""

import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import db
from app.auth import DB, CurrentUser

router = APIRouter()


class RecommendationIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=1000)
    media_type: Literal["movie", "series"] = "movie"
    tmdb_id: int | None = Field(default=None, gt=0)
    tvdb_id: int | None = Field(default=None, gt=0)


class RecommendationOut(BaseModel):
    id: int
    media_type: str
    title: str
    note: str
    tmdb_id: int | None
    tvdb_id: int | None
    state: str  # "pending", "approved" or "declined"
    created_at: str
    decided_at: str | None


def _out(row: sqlite3.Row) -> RecommendationOut:
    return RecommendationOut(**{k: row[k] for k in RecommendationOut.model_fields})


@router.post("/recommendations", status_code=201)
def post_recommendation(body: RecommendationIn, user: CurrentUser, conn: DB) -> RecommendationOut:
    title = body.title.strip()
    if not title:
        raise HTTPException(422, "A title is needed")
    row = db.add_recommendation(
        conn,
        user_id=user.id,
        media_type=body.media_type,
        title=title,
        note=body.note.strip(),
        tmdb_id=body.tmdb_id,
        tvdb_id=body.tvdb_id,
    )
    return _out(row)


@router.get("/recommendations")
def my_recommendations(user: CurrentUser, conn: DB) -> list[RecommendationOut]:
    """Only the signed-in user's own recommendations, newest first."""
    return [_out(r) for r in db.recommendations_of(conn, user.id)]
