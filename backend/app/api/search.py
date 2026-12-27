"""Universal search over TMDB/TVDB (through Radarr/Sonarr lookup), marked with what is already here."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from app import db, deck
from app.api.auth import get_jellyfin, jellyfin_failed
from app.api.estimate import get_arrs, get_estimator
from app.auth import DB, CurrentUser
from app.config import settings
from app.discover import Env, Filters, PersonPage, ServiceRow, browse, find, person_page, service_rows
from app.estimate import Estimator
from app.integrations.arr import ArrError
from app.integrations.jellyfin import JellyfinClient, JellyfinError
from app.integrations.radarr import RadarrClient
from app.integrations.seerr import SeerrClient, SeerrError, get_seerr
from app.integrations.sonarr import SonarrClient
from app.recent import recent
from app.search import (
    LookupsDown,
    SearchHit,
    SearchResults,
    TitleDetails,
    TitleKind,
    TitleNotFound,
    search,
    title,
)
from app.semantic import more_like_this, on_the_server, picked_for_you

router = APIRouter()


@router.get("/title/{kind}/{item_id}")
async def title_details(
    user: CurrentUser,
    conn: DB,
    kind: TitleKind,
    item_id: Annotated[int, Path(gt=0, lt=2**31)],
    est: Annotated[Estimator, Depends(get_estimator)],
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
) -> TitleDetails:
    """The title page: one movie (TMDB id) or show (TVDB id) with its state, actions and facts.

    404 when the lookup does not know the id, 502 when the lookup or Jellyfin is down."""
    radarr, sonarr = arrs
    try:
        details = await title(
            kind,
            item_id,
            user_jellyfin_id=user.jellyfin_id,
            jellyfin=jellyfin,
            radarr=radarr,
            sonarr=sonarr,
            estimator=est,
            movie_profile=settings.radarr_quality_profile_id,
            series_profile=settings.sonarr_quality_profile_id,
            public_url=settings.jellyfin_public_url or settings.jellyfin_url,
            guest_series_root=settings.sonarr_guest_root_folder,
            main_series_profile=settings.sonarr_main_quality_profile_id,
            asked=frozenset((a["tvdb_id"], a["season_number"]) for a in db.waiting_asks_of(conn, user.id)),
        )
    except TitleNotFound:
        raise HTTPException(404, "This title could not be found.") from None
    except ArrError:
        raise HTTPException(502, "Details are not available right now. Try again in a few minutes.") from None
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None
    # Only what is on the server: the default adder must not be credited for a title nobody added.
    if details.anchorable:
        details.added_by = deck.added_by(conn, (kind, item_id))
    return details


@router.get("/recent")
async def recent_titles(
    user: CurrentUser, jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)]
) -> list[SearchHit]:
    """Up to 12 recently added titles from the main Movies and TV libraries, as `play` hits.
    Never guest libraries; an empty list when Jellyfin is down."""
    return await recent(user.jellyfin_id, jellyfin, settings.jellyfin_public_url or settings.jellyfin_url)


@router.get("/picked")
async def picked(
    user: CurrentUser, jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)]
) -> list[SearchHit]:
    """The "Picked for you" row: recommended titles on the server, never watched or started, as `play`
    hits. Empty (the row is hidden) for a user with no history or when Jellyfin cannot say."""
    return await picked_for_you(
        user.jellyfin_id, jellyfin, settings.jellyfin_public_url or settings.jellyfin_url
    )


@router.get("/similar/{kind}/{item_id}")
async def similar(
    user: CurrentUser,
    kind: TitleKind,
    item_id: Annotated[int, Path(gt=0, lt=2**31)],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
) -> list[SearchHit]:
    """The TV title page's "More like this" row: up to 12 similar titles on the server, as `play` hits.
    Empty (the row is hidden) for a title that is not on the server or when Jellyfin cannot say."""
    return await more_like_this(
        kind, item_id, user.jellyfin_id, jellyfin, settings.jellyfin_public_url or settings.jellyfin_url
    )


@router.get("/search/server")
async def search_on_server(
    user: CurrentUser,
    q: Annotated[str, Query(min_length=2, max_length=100)],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
) -> list[SearchHit]:
    """The "On the server" section: titles Jellyfin's own search finds for a description, as `play` hits.
    Empty when `q` names a title or Jellyfin takes longer than a second."""
    return await on_the_server(
        q.strip(), user.jellyfin_id, jellyfin, settings.jellyfin_public_url or settings.jellyfin_url
    )


def _env(user, conn, jellyfin, arrs, seerr, est) -> Env:
    radarr, sonarr = arrs
    return Env(
        user_jellyfin_id=user.jellyfin_id,
        jellyfin=jellyfin,
        radarr=radarr,
        sonarr=sonarr,
        seerr=seerr,
        estimator=est,
        movie_profile=settings.radarr_quality_profile_id,
        series_profile=settings.sonarr_quality_profile_id,
        public_url=settings.jellyfin_public_url or settings.jellyfin_url,
        guest_series_root=settings.sonarr_guest_root_folder,
        main_series_profile=settings.sonarr_main_quality_profile_id,
        asked=frozenset((a["tvdb_id"], a["season_number"]) for a in db.waiting_asks_of(conn, user.id)),
    )


SeerrDep = Annotated[SeerrClient, Depends(get_seerr)]
FilterQuery = Annotated[Filters, Query()]


@router.get("/discover")
async def discover_titles(
    user: CurrentUser,
    conn: DB,
    row: Annotated[Literal["trending", "movies", "shows", "filtered"], Query()],
    filters: FilterQuery,
    est: Annotated[Estimator, Depends(get_estimator)],
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
    seerr: SeerrDep,
) -> SearchResults:
    """Browse: one row (trending, popular movies, popular shows), or with `row=filtered` the titles that
    match the filters. 502 when Seerr cannot answer (the page then shows no row)."""
    try:
        return await browse(row, filters, _env(user, conn, jellyfin, arrs, seerr, est))
    except SeerrError:
        raise HTTPException(502, "Browsing is not available right now.") from None
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None


@router.get("/discover/services")
async def discover_services(
    user: CurrentUser,
    conn: DB,
    est: Annotated[Estimator, Depends(get_estimator)],
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
    seerr: SeerrDep,
) -> list[ServiceRow]:
    """Browse: one row per streaming service, movies and shows newest first. Rows Seerr cannot answer
    are left out, so the list may be empty."""
    try:
        return await service_rows(_env(user, conn, jellyfin, arrs, seerr, est))
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None


@router.get("/person/{person_id}")
async def person(
    user: CurrentUser,
    conn: DB,
    person_id: Annotated[int, Path(gt=0, lt=2**31)],
    est: Annotated[Estimator, Depends(get_estimator)],
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
    seerr: SeerrDep,
) -> PersonPage:
    """An actor's or director's titles, newest first, each with its usual state and action."""
    try:
        return await person_page(person_id, _env(user, conn, jellyfin, arrs, seerr, est))
    except SeerrError:
        raise HTTPException(
            502, "This page is not available right now. Try again in a few minutes."
        ) from None
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None


@router.get("/search")
async def search_titles(
    user: CurrentUser,
    conn: DB,
    q: Annotated[str, Query(min_length=2, max_length=100)],
    filters: FilterQuery,
    est: Annotated[Estimator, Depends(get_estimator)],
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
    seerr: SeerrDep,
) -> SearchResults:
    """Movies, shows and people matching `q`: `play` (Jellyfin link), `added`, or `request` (estimated).

    Seerr answers when it is set up and quick; otherwise the Radarr/Sonarr lookup does. When one of
    that lookup's halves fails, the other's hits come back with `missing` set; both failing is a 502."""
    term = q.strip()
    if len(term) < 2:
        raise HTTPException(422, "Type at least two characters")
    env = _env(user, conn, jellyfin, arrs, seerr, est)
    try:
        return await find(
            term,
            filters,
            env,
            search,
            user_jellyfin_id=env.user_jellyfin_id,
            jellyfin=jellyfin,
            radarr=env.radarr,
            sonarr=env.sonarr,
            estimator=est,
            movie_profile=env.movie_profile,
            series_profile=env.series_profile,
            public_url=env.public_url,
            guest_series_root=env.guest_series_root,
            main_series_profile=env.main_series_profile,
            asked=env.asked,
        )
    except LookupsDown:
        raise HTTPException(502, "Search is not available right now. Try again in a few minutes.") from None
    except ArrError:
        raise HTTPException(502, "Radarr or Sonarr is not reachable right now") from None
    except JellyfinError as exc:
        # Without Jellyfin we cannot tell what is already here, so offer nothing rather than wrong Requests.
        raise jellyfin_failed(exc) from None
