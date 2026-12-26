"""Size estimate for a movie or one TV season before it is requested."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth import CurrentUser
from app.config import settings
from app.estimate import Estimator, estimator
from app.integrations.arr import ArrError
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient

router = APIRouter()


class EstimateOut(BaseModel):
    bytes: int


def get_estimator() -> Estimator:
    return estimator


async def get_arrs() -> AsyncIterator[tuple[RadarrClient, SonarrClient]]:
    async with RadarrClient.from_settings() as radarr, SonarrClient.from_settings() as sonarr:
        yield radarr, sonarr


@router.get("/estimate")
async def estimate(
    _user: CurrentUser,
    est: Annotated[Estimator, Depends(get_estimator)],
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    tmdb: int | None = None,
    tvdb: int | None = None,
    season: int | None = None,
) -> EstimateOut:
    """`?tmdb=<id>` for a movie, `?tvdb=<id>&season=<n>` for one season. Answers in bytes."""
    radarr, sonarr = arrs
    is_movie = tmdb is not None and tvdb is None and season is None
    is_season = tmdb is None and tvdb is not None and season is not None
    if not (is_movie or is_season):
        raise HTTPException(422, "Give either tmdb, or tvdb and season")
    try:
        if is_movie:
            size = await est.movie(radarr, sonarr, settings.radarr_quality_profile_id)
        else:
            size = await est.season(radarr, sonarr, settings.sonarr_quality_profile_id, tvdb, season)
    except ArrError:
        raise HTTPException(502, "Radarr or Sonarr is not reachable right now") from None
    if size is None:
        raise HTTPException(404, "No such series or season")
    return EstimateOut(bytes=size)
