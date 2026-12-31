"""My Locker: `GET /api/locker` lists the guest's own items, `DELETE /api/locker/{item}` removes one."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel

from app.api.auth import get_jellyfin
from app.api.estimate import get_arrs
from app.api.usage import get_tracker
from app.auth import DB, CurrentUser
from app.config import settings
from app.integrations.arr import ArrError
from app.integrations.jellyfin import JellyfinClient
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.locker import Item, LockerRoots, NotFound, NotGuestTitle, NotOwned, list_items, remove_item
from app.playlists import sync_user_from_settings
from app.usage import UsageTracker
from app.watch_links import Want, watch_links

router = APIRouter()


class ItemOut(BaseModel):
    id: int
    kind: str
    title: str
    season_number: int | None
    size: int
    # The title in Jellyfin (website, and Swiftfin when its link parts are usable); None while
    # Jellyfin does not list it yet or cannot be reached.
    play_url: str | None = None
    app_url: str | None = None
    poster_url: str | None = None  # small Jellyfin poster, same condition as play_url
    tmdb_id: int | None = None  # movie; with tvdb_id, the title a gold anchor goes on
    tvdb_id: int | None = None  # season's series
    # Full-size poster from Radarr/Sonarr: there while the title is still on its way, unlike poster_url.
    poster: str | None = None


class RemovedOut(BaseModel):
    freed: int


def _want(item: Item) -> Want:
    if item.kind == "movie":
        return Want(tmdb_id=item.tmdb_id)
    return Want(tvdb_id=item.tvdb_id, season_number=item.season_number)


@router.get("/locker")
async def get_locker(
    user: CurrentUser,
    conn: DB,
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
) -> list[ItemOut]:
    radarr, sonarr = arrs
    try:
        items = await list_items(conn, user.id, radarr, sonarr)
    except ArrError:
        raise HTTPException(502, "Radarr or Sonarr is not reachable right now") from None
    # Nothing on disk yet means nothing in Jellyfin either: only those with files are looked up.
    links = await watch_links(
        [_want(i) for i in items if i.size > 0],
        jellyfin=jellyfin,
        user_jellyfin_id=user.jellyfin_id,
        public_url=settings.jellyfin_public_url or settings.jellyfin_url,
    )
    out = []
    for item in items:
        link = links.get(_want(item)) if item.size > 0 else None
        out.append(
            ItemOut(
                id=item.id,
                kind=item.kind,
                title=item.title,
                season_number=item.season_number,
                size=item.size,
                play_url=link.play_url if link else None,
                app_url=link.app_url if link else None,
                poster_url=link.poster_url if link else None,
                tmdb_id=item.tmdb_id,
                tvdb_id=item.tvdb_id,
                poster=item.poster,
            )
        )
    return out


@router.delete("/locker/{item}")
async def delete_locker_item(
    item: int,
    user: CurrentUser,
    conn: DB,
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    usage: Annotated[UsageTracker, Depends(get_tracker)],
    background: BackgroundTasks,
) -> RemovedOut:
    """Removed → 200 with the bytes freed. Someone else's → 403. Unknown → 404."""
    if not settings.radarr_guest_root_folder or not settings.sonarr_guest_root_folder:
        raise HTTPException(503, "Removing is not set up yet")
    roots = LockerRoots(radarr=settings.radarr_guest_root_folder, sonarr=settings.sonarr_guest_root_folder)
    radarr, sonarr = arrs
    try:
        freed = await remove_item(
            conn, user_id=user.id, item_id=item, roots=roots, radarr=radarr, sonarr=sonarr, usage=usage
        )
    except NotFound:
        raise HTTPException(404, "No such item in your quarters") from None
    except NotOwned:
        raise HTTPException(403, "That is not in your quarters") from None
    except NotGuestTitle:
        raise HTTPException(409, "This title is in the main library, so it cannot be removed here") from None
    except ArrError:
        raise HTTPException(502, "Radarr or Sonarr is not reachable right now; try again later") from None
    background.add_task(sync_user_from_settings, user.id)
    return RemovedOut(freed=freed)
