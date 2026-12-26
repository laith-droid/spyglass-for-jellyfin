"""Guest requests within the guest's budget: `POST /api/requests/movie`, `POST /api/requests/season`
and their status, `GET /api/requests`."""

import logging
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field

from app import arrival
from app.api.auth import get_jellyfin
from app.api.estimate import get_arrs, get_estimator
from app.api.usage import get_tracker
from app.auth import DB, CurrentUser
from app.config import settings
from app.estimate import Estimator
from app.integrations.arr import ArrError
from app.integrations.jellyfin import JellyfinClient
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.playlists import sync_user_from_settings
from app.requests import NoSuchSeason, Refused, RequestConfig, request_movie, request_season
from app.status import RequestStatus, request_statuses
from app.usage import UsageTracker
from app.watch_links import Want, watch_links

log = logging.getLogger(__name__)
router = APIRouter()


class MovieRequestIn(BaseModel):
    tmdb_id: int = Field(gt=0)


class SeasonRequestIn(BaseModel):
    tvdb_id: int = Field(gt=0)
    season_number: int = Field(ge=1)  # specials (season 0) are not requestable


class RequestOut(BaseModel):
    id: int
    state: str
    title: str
    estimate: int


class RequestStatusOut(BaseModel):
    id: int
    media_type: str
    title: str
    tmdb_id: int | None
    tvdb_id: int | None
    season_number: int | None
    state: str  # "queued", "downloading", "waiting" (for Jellyfin), "ready" or "failed"
    progress: int | None  # percent while downloading
    created_at: str
    # Only for "ready" requests Jellyfin lists for the user; None otherwise or while it is unreachable.
    play_url: str | None = None
    app_url: str | None = None
    poster_url: str | None = None  # small Jellyfin poster, same condition as play_url


def _want(s: RequestStatus) -> Want:
    if s.media_type == "movie":
        return Want(tmdb_id=s.tmdb_id)
    return Want(tvdb_id=s.tvdb_id, season_number=s.season_number)


@router.get("/requests")
async def my_requests(
    user: CurrentUser,
    conn: DB,
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    usage: Annotated[UsageTracker, Depends(get_tracker)],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
    background: BackgroundTasks,
) -> list[RequestStatusOut]:
    """The signed-in guest's requests and their state, newest first. My Locker polls this."""
    radarr, sonarr = arrs
    try:
        statuses, became_ready = await request_statuses(conn, user.id, radarr, sonarr)
    except ArrError:
        raise HTTPException(502, "Radarr or Sonarr is not reachable right now") from None
    if became_ready:
        # The reservation just ended, so count the imported files now rather than at the next run.
        try:
            await usage.refresh(conn, radarr, sonarr)
        except ArrError:
            log.warning("usage refresh after an import failed")
        # The title is in Jellyfin now: put it in the guest's "My Movies" / "My TV".
        background.add_task(sync_user_from_settings, user.id)
        # Announced as ready, and made findable in Jellyfin search, once Jellyfin lists it.
        arrival.watcher.poke()
    links = await watch_links(
        [_want(s) for s in statuses if s.state == "ready"],
        jellyfin=jellyfin,
        user_jellyfin_id=user.jellyfin_id,
        public_url=settings.jellyfin_public_url or settings.jellyfin_url,
    )
    out = []
    for s in statuses:
        link = links.get(_want(s)) if s.state == "ready" else None
        out.append(
            RequestStatusOut(
                **asdict(s),
                play_url=link.play_url if link else None,
                app_url=link.app_url if link else None,
                poster_url=link.poster_url if link else None,
            )
        )
    return out


@router.post("/requests/movie")
async def post_movie_request(
    body: MovieRequestIn,
    user: CurrentUser,
    conn: DB,
    est: Annotated[Estimator, Depends(get_estimator)],
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    usage: Annotated[UsageTracker, Depends(get_tracker)],
    background: BackgroundTasks,
) -> RequestOut:
    """Added → 200. Refused → 409 (exists, over budget) or 503 (guest drive offline), reason in `detail`."""
    if not settings.radarr_guest_root_folder or settings.radarr_quality_profile_id <= 0:
        raise HTTPException(503, "Requests are not set up yet")
    cfg = RequestConfig(
        guest_drive=settings.guest_drive_path,
        root_folder=settings.radarr_guest_root_folder,
        quality_profile_id=settings.radarr_quality_profile_id,
    )
    radarr, sonarr = arrs
    try:
        out = await request_movie(
            conn,
            user_id=user.id,
            tmdb_id=body.tmdb_id,
            cfg=cfg,
            radarr=radarr,
            sonarr=sonarr,
            estimator=est,
            usage=usage,
        )
    except Refused as refused:
        raise HTTPException(refused.status_code, refused.outcome.reason) from None
    except ArrError as exc:
        if exc.status_code == 404:
            raise HTTPException(404, "No such movie") from None
        raise HTTPException(502, "Radarr is not reachable right now") from None
    background.add_task(sync_user_from_settings, user.id)
    return RequestOut(id=out.request_id, state=out.state, title=out.title, estimate=out.estimate)


@router.post("/requests/season")
async def post_season_request(
    body: SeasonRequestIn,
    user: CurrentUser,
    conn: DB,
    est: Annotated[Estimator, Depends(get_estimator)],
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    usage: Annotated[UsageTracker, Depends(get_tracker)],
    background: BackgroundTasks,
) -> RequestOut:
    """Added → 200. Refused → 409 (exists, main library, over budget) or 503 (guest drive offline)."""
    if not settings.sonarr_guest_root_folder or settings.sonarr_quality_profile_id <= 0:
        raise HTTPException(503, "Requests are not set up yet")
    cfg = RequestConfig(
        guest_drive=settings.guest_drive_path,
        root_folder=settings.sonarr_guest_root_folder,
        quality_profile_id=settings.sonarr_quality_profile_id,
    )
    radarr, sonarr = arrs
    try:
        out = await request_season(
            conn,
            user_id=user.id,
            tvdb_id=body.tvdb_id,
            season_number=body.season_number,
            cfg=cfg,
            radarr=radarr,
            sonarr=sonarr,
            estimator=est,
            usage=usage,
        )
    except Refused as refused:
        raise HTTPException(refused.status_code, refused.outcome.reason) from None
    except NoSuchSeason:
        raise HTTPException(404, "No such series or season") from None
    except ArrError:
        raise HTTPException(502, "Sonarr is not reachable right now") from None
    background.add_task(sync_user_from_settings, user.id)
    return RequestOut(id=out.request_id, state=out.state, title=out.title, estimate=out.estimate)
