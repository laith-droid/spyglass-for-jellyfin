from fastapi import APIRouter

from app import __doc__ as about
from app.guest_storage import LIVE_SECONDS, storage

router = APIRouter()


@router.get("/health")
async def health(live: bool = False) -> dict:
    """Liveness plus the one fact the UI needs before anything else: is the guest storage there.

    An open page asks with `?live=true`, which checks with Radarr and Sonarr at most once a minute.
    Without it the last known answer is given at once, so a container health check never waits for
    them or adds calls to them. `guest_drive_online` is null while the answer is not known.
    """
    return {
        "ok": True,
        "app": about.strip(),
        "guest_drive_online": await storage.refresh(LIVE_SECONDS) if live else storage.online(),
    }
