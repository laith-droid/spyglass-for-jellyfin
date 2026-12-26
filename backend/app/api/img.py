"""Images served from Spyglass's own origin. The client sends an id or a path piece, never a URL; the
server builds the address itself from a fixed list of sources, so it cannot be pointed elsewhere."""

from collections import OrderedDict
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response

from app import db
from app.api.auth import device_id, get_jellyfin
from app.auth import DB, CurrentUser, is_allowed
from app.images import (
    ITEM_ID,
    JELLYFIN_WIDTH,
    TMDB_FILE,
    TMDB_HOST,
    TMDB_SIZE,
    TVDB_HOST,
    tvdb_path_ok,
)
from app.integrations.jellyfin import JellyfinClient, JellyfinError

router = APIRouter()

CACHE_CONTROL = "private, max-age=604800"
MAX_BYTES = 3_000_000
TIMEOUT = httpx.Timeout(8.0)
# A few recent images, so a reload does not go back to the source. Small on purpose: bounded by
# total bytes, and bodies above CACHE_MAX_BODY are served but not kept.
_CACHE_ENTRIES = 48
CACHE_BUDGET = 12_000_000
CACHE_MAX_BODY = 1_000_000
_cache: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
_cache_bytes = 0


def get_fetcher() -> httpx.AsyncClient | None:
    """Overridden in tests with a fake transport; None means a fresh client per request."""
    return None


Fetcher = Annotated[httpx.AsyncClient | None, Depends(get_fetcher)]


def _reply(body: bytes, media_type: str) -> Response:
    return Response(body, media_type=media_type, headers={"Cache-Control": CACHE_CONTROL})


def _remember(key: str, body: bytes, media_type: str) -> Response:
    global _cache_bytes
    if len(body) <= CACHE_MAX_BODY:
        if key in _cache:
            _cache_bytes -= len(_cache.pop(key)[0])
        _cache[key] = (body, media_type)
        _cache_bytes += len(body)
        while len(_cache) > _CACHE_ENTRIES or _cache_bytes > CACHE_BUDGET:
            _cache_bytes -= len(_cache.popitem(last=False)[1][0])
    return _reply(body, media_type)


def _cached(key: str) -> Response | None:
    hit = _cache.get(key)
    if hit is None:
        return None
    _cache.move_to_end(key)
    return _reply(*hit)


def _image_type(r: httpx.Response) -> str:
    """The image content type of a usable answer; 404 for anything else."""
    kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
    if r.status_code != 200 or not kind.startswith("image/") or not 0 < len(r.content) <= MAX_BYTES:
        raise HTTPException(404, "No image")
    return kind


async def _remote(key: str, url: str, fetcher: httpx.AsyncClient | None) -> Response:
    if (hit := _cached(key)) is not None:
        return hit
    try:
        if fetcher is not None:
            r = await fetcher.get(url)
        else:
            async with httpx.AsyncClient(timeout=TIMEOUT) as c:
                r = await c.get(url)
    except httpx.HTTPError:
        raise HTTPException(404, "No image") from None
    return _remember(key, r.content, _image_type(r))


@router.get("/img/device/{user_id}")
async def device_account_image(
    user_id: int,
    request: Request,
    conn: DB,
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
) -> Response:
    """Profile picture for "Who's watching?": no session yet, so only for an account saved on this TV."""
    device = device_id(request)
    row = db.device_account(conn, device, user_id) if device else None
    if row is None or not is_allowed(row["jellyfin_id"]):
        raise HTTPException(404, "No image")
    try:
        r = await jellyfin.user_image(row["jellyfin_id"])
    except JellyfinError:
        raise HTTPException(404, "No image") from None
    return _reply(r.content, _image_type(r))


@router.get("/img/me")
async def my_image(user: CurrentUser, jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)]) -> Response:
    """The signed-in account's profile picture (TV mode's menu). Not kept in the server's cache; the
    browser keeps it, so the page adds the account id to the address to keep accounts apart."""
    try:
        r = await jellyfin.user_image(user.jellyfin_id)
    except JellyfinError:
        raise HTTPException(404, "No image") from None
    return _reply(r.content, _image_type(r))


@router.get("/img/jf/{item_id}/{kind}")
async def jellyfin_image(
    user: CurrentUser,
    item_id: Annotated[str, Path(pattern=ITEM_ID.pattern)],
    kind: Annotated[str, Path(pattern="^(poster|thumb)$")],
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
) -> Response:
    key = f"jf/{item_id}/{kind}"
    if (hit := _cached(key)) is not None:
        return hit
    try:
        r = await jellyfin.item_image(item_id, JELLYFIN_WIDTH[kind])
    except JellyfinError:
        raise HTTPException(404, "No image") from None
    return _remember(key, r.content, _image_type(r))


@router.get("/img/tmdb/{kind}/{name}")
async def tmdb_image(
    user: CurrentUser,
    kind: Annotated[str, Path(pattern="^(poster|backdrop)$")],
    name: str,
    fetcher: Fetcher,
) -> Response:
    if not TMDB_FILE.match(name):
        raise HTTPException(404, "No image")
    url = f"https://{TMDB_HOST}/t/p/{TMDB_SIZE[kind]}/{name}"
    return await _remote(f"tmdb/{kind}/{name}", url, fetcher)


@router.get("/img/tvdb/{kind}/{path:path}")
async def tvdb_image(
    user: CurrentUser,
    kind: Annotated[str, Path(pattern="^(poster|backdrop)$")],
    path: str,
    fetcher: Fetcher,
) -> Response:
    if not tvdb_path_ok(path):
        raise HTTPException(404, "No image")
    return await _remote(f"tvdb/{kind}/{path}", f"https://{TVDB_HOST}/{path}", fetcher)
