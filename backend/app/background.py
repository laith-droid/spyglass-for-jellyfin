"""The app's periodic jobs. Started with the server, or by the setup wizard once it has finished."""

import asyncio
import contextlib

from app import arrival, calibrate, new_users, news, playlists
from app.config import settings
from app.usage import tracker

_tasks: list[asyncio.Task] = []


def start() -> None:
    """Start every job the settings allow. Does nothing while the jobs are already running."""
    if _tasks:
        return
    # Size estimates use the last adopted calibrated model straight away.
    calibrate.load_from_settings()
    # Recompute guest usage in the background (at most every 15 minutes) once the arrs are configured,
    # and recalibrate the size estimates once a day.
    if settings.radarr_url and settings.sonarr_url:
        _tasks.append(asyncio.create_task(tracker.run_periodic()))
        _tasks.append(asyncio.create_task(calibrate.run_daily()))
    # Keep each user's private "My Movies" / "My TV" playlists in step (at most every 15 minutes).
    if playlists.configured():
        _tasks.append(asyncio.create_task(playlists.run_periodic()))
    # Put new Jellyfin accounts on the Bridge with 0 GB (off unless GL_AUTO_ADD_USERS is set).
    if new_users.enabled():
        _tasks.append(asyncio.create_task(new_users.run_periodic()))
    # Announce the guest storage going offline / coming back (asks the arrs at most every 15 minutes).
    _tasks.append(asyncio.create_task(news.watch_drive()))
    # Downloaded titles still waiting for Jellyfin to list them (kept in the database across restarts).
    arrival.watcher.poke()


async def stop() -> None:
    tasks = _tasks.copy()
    _tasks.clear()
    for task in tasks:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
