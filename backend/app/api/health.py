from fastapi import APIRouter

from app import __doc__ as about
from app.config import settings

router = APIRouter()


@router.get("/health")
def health() -> dict:
    """Liveness plus the one fact the UI needs before anything else: is the guest drive there."""
    return {
        "ok": True,
        "app": about.strip(),
        "guest_drive_online": settings.guest_drive_path.is_dir(),
    }
