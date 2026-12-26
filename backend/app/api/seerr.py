"""Seerr webhook: when an admin requests a guest title in Seerr, promote it to the main library.

Seerr itself never moves a guest title: if the title is already available it marks the request
completed and sends MEDIA_AVAILABLE instead of an approval; if Radarr already has the movie with a
file, Seerr skips the add. So without this hook an admin request for a guest title does nothing.

Seerr posts its notification JSON here (`POST /api/seerr/webhook`) with the shared secret
(`GL_SEERR_SECRET`) as the Authorization header. Only requests by a Jellyfin user listed in
GL_ADMIN_USER_IDS run the promote; everything else is acknowledged and ignored, so Seerr does not
retry or log errors for the many notifications that are none of our business. The payload is data:
it only selects a title by id, and the promote itself checks that a guest owns it.
"""

import hmac
import logging
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel

from app import db, promote
from app.api.admin import get_promote_config, get_qbit
from app.api.estimate import get_arrs
from app.api.usage import get_tracker
from app.auth import DB
from app.config import settings
from app.integrations.arr import ArrError
from app.integrations.qbittorrent import QbitClient
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.playlists import sync_user_from_settings
from app.usage import UsageTracker

log = logging.getLogger(__name__)
router = APIRouter(prefix="/seerr")

# Notifications that mean "this user wants the title": an approval, or (when the title was already
# available, e.g. on guest storage) the availability notice Seerr sends instead of the approval.
ACTING_TYPES = {"MEDIA_AUTO_APPROVED", "MEDIA_APPROVED", "MEDIA_AVAILABLE"}


def seerr_secret(authorization: Annotated[str | None, Header()] = None) -> None:
    """Allow the call only with the shared secret; closed while GL_SEERR_SECRET is empty.
    Seerr sends its "Authorization Header" setting verbatim; a "Bearer " prefix is accepted too."""
    secret = settings.seerr_secret
    given = (authorization or "").strip()
    if given.lower().startswith("bearer "):
        given = given[7:].strip()
    if not secret or not given or not hmac.compare_digest(given.encode(), secret.encode()):
        raise HTTPException(401, "Missing or wrong Seerr secret")


class WebhookOut(BaseModel):
    promoted: bool
    detail: str


def _norm_id(value: str) -> str:
    """Jellyfin ids are GUIDs; Seerr and config may write them with or without dashes."""
    return value.strip().lower().replace("-", "")


def _int(value: Any) -> int | None:
    """Seerr's template fills ids in as strings ("841"), empty when unknown."""
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _ignored(detail: str) -> WebhookOut:
    return WebhookOut(promoted=False, detail=detail)


@router.post("/webhook", dependencies=[Depends(seerr_secret)])
async def webhook(
    payload: dict[str, Any],
    conn: DB,
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    qbit: Annotated[QbitClient | None, Depends(get_qbit)],
    usage: Annotated[UsageTracker, Depends(get_tracker)],
    cfg: Annotated[promote.PromoteConfig, Depends(get_promote_config)],
    background: BackgroundTasks,
) -> WebhookOut:
    kind = str(payload.get("notification_type") or "")
    if kind == "TEST_NOTIFICATION":
        return _ignored("Test received")
    if kind not in ACTING_TYPES:
        return _ignored(f"Not a request approval ({kind or 'no type'})")
    media = payload.get("media") if isinstance(payload.get("media"), dict) else {}
    request = payload.get("request") if isinstance(payload.get("request"), dict) else {}
    if not request:
        return _ignored("No request in the notification")

    raw_id = str(request.get("requestedBy_jellyfinUserId") or "").strip()
    jellyfin_id = _norm_id(raw_id)
    admins = {_norm_id(a) for a in settings.admin_ids()}
    if not jellyfin_id or jellyfin_id not in admins:
        return _ignored("Not requested by an admin")

    media_type = str(media.get("media_type") or "")
    tmdb_id = tvdb_id = None
    if media_type == "movie":
        tmdb_id = _int(media.get("tmdbId"))
    elif media_type == "tv":
        tvdb_id = _int(media.get("tvdbId"))
    if tmdb_id is None and tvdb_id is None:
        return _ignored("No TMDB id (movie) or TVDB id (series) in the notification")
    if not db.owners_of_title(conn, tmdb_id=tmdb_id, tvdb_id=tvdb_id):
        return _ignored("Not a guest title")

    admin_row = next((row for row in db.all_users(conn) if _norm_id(row["jellyfin_id"]) == jellyfin_id), None)
    if admin_row is None:  # the admin never signed in to Spyglass; Seerr's name is all we have
        name = str(request.get("requestedBy_username") or "").strip()[:100] or "An admin"
        admin_row = db.upsert_user(conn, raw_id, name, "admin")

    radarr, sonarr = arrs
    try:
        done = await promote.promote(
            conn,
            admin_id=admin_row["id"],
            admin_name=admin_row["name"],
            tmdb_id=tmdb_id,
            tvdb_id=tvdb_id,
            cfg=cfg,
            radarr=radarr,
            sonarr=sonarr,
            qbit=qbit,
            usage=usage,
        )
    except promote.NotPromoted as exc:
        log.warning("Seerr request by an admin hit a guest title but was not promoted: %s", exc.reason)
        raise HTTPException(exc.status_code, exc.reason) from None
    except ArrError:
        raise HTTPException(502, "Radarr or Sonarr is not reachable right now; nothing was moved") from None
    for user_id in done.freed:
        background.add_task(sync_user_from_settings, user_id)
    detail = f"Moved {done.title} to the Main Library"
    if done.warning:
        detail += f". {done.warning}"
    return WebhookOut(promoted=True, detail=detail)
