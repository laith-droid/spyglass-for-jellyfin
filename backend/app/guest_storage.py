"""Is the guests' storage there? Radarr and Sonarr know: they are what writes to it.

Both report each root folder with an `accessible` flag, so Spyglass asks them about the guest root
folders and needs no mount of its own. When GL_GUEST_DRIVE_PATH is set, that folder must exist too.

The answer is True, False, or None while nobody knows (not set up yet, or never reached). A server
that does not answer is not a missing drive: its last known answer stays.
"""

import asyncio
import logging
import time
from typing import Any

import httpx

from app.config import settings
from app.integrations.arr import ArrClient, ArrError
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient

log = logging.getLogger(__name__)

# How old an answer may be: for a page that is open, and for the background check.
LIVE_SECONDS = 60
BACKGROUND_SECONDS = 15 * 60
# A slow server must not hold up the page that asks.
TIMEOUT = 5.0


def _norm(path: str) -> str:
    # Windows paths too: Radarr and Sonarr report their own system's separators.
    return path.strip().replace("\\", "/").rstrip("/")


def mount_missing() -> bool:
    """True when a guest folder of our own is configured and is not there."""
    path = settings.guest_drive_path
    return path is not None and not path.is_dir()


async def root_accessible(arr: ArrClient, root: str) -> bool | None:
    """What this server says about one of its root folders; None when it does not list that folder."""
    for folder in await arr.root_folders():
        if _norm(folder.path) == _norm(root):
            return folder.accessible
    return None


class GuestStorage:
    """The last known answers, shared by the health endpoint and the background check."""

    def __init__(self) -> None:
        self._answers: dict[str, bool | None] = {}
        self._checked_at: float | None = None
        self._lock = asyncio.Lock()

    def online(self) -> bool | None:
        """From memory, plus the local folder check. Never calls Radarr or Sonarr."""
        if mount_missing():
            return False
        known = [a for a in self._answers.values() if a is not None]
        if known:
            return all(known)
        return None if settings.guest_drive_path is None else True

    async def refresh(self, max_age: float, **client_options: Any) -> bool | None:
        """Ask both servers, unless they were asked less than `max_age` seconds ago."""
        async with self._lock:  # pages opening together share one check
            now = time.monotonic()
            if self._checked_at is None or now - self._checked_at >= max_age:
                self._checked_at = now
                await asyncio.gather(
                    self._ask(
                        RadarrClient, settings.radarr_url, settings.radarr_guest_root_folder, client_options
                    ),
                    self._ask(
                        SonarrClient, settings.sonarr_url, settings.sonarr_guest_root_folder, client_options
                    ),
                )
        return self.online()

    async def _ask(self, client: type, url: str, root: str, options: dict[str, Any]) -> None:
        service = client.service
        if not url or not root:
            self._answers.pop(service, None)
            return
        try:
            async with client.from_settings(timeout=TIMEOUT, **options) as arr:
                answer = await root_accessible(arr, root)
        except (ArrError, ValueError, httpx.InvalidURL) as exc:  # down, or an address or key that cannot work
            log.info("guest storage check: no answer from %s (%s)", service, type(exc).__name__)
            return
        if answer is None and self._answers.get(service, True) is not None:
            log.warning("%s does not list the guest root folder, so it cannot be checked", service)
        self._answers[service] = answer


storage = GuestStorage()
