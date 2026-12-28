"""Announcements the app posts by itself: the guest drive going offline and coming back.

The state is read from memory once a minute; Radarr and Sonarr are asked at most every 15 minutes
here (an open page asks more often and shares its answer, see app.guest_storage). Only a change of
state is announced. The last known state lives in memory, so a restart while the drive is fine posts
nothing. (Per-account messages such as "title promoted" are posted with
`db.add_announcement(..., user_id=...)` by the code that does the promoting.)
"""

import asyncio
import logging
import sqlite3

from app import db, push
from app.config import settings
from app.guest_storage import BACKGROUND_SECONDS, storage

log = logging.getLogger(__name__)

DRIVE_CHECK_SECONDS = 60
OFFLINE_TITLE = "Guest storage is offline"
OFFLINE_BODY = "New requests are paused until it is back."
BACK_TITLE = "Guest storage is back"
BACK_BODY = "Requests are open again."


def announce_drive_change(conn: sqlite3.Connection, was_online: bool | None, online: bool) -> bool:
    """Post a server-wide announcement if the drive changed state. On the first check
    (`was_online` None) only an offline drive is announced. Returns True if something was posted."""
    if was_online is online or (was_online is None and online):
        return False
    if online:
        db.add_announcement(conn, BACK_TITLE, BACK_BODY)
    else:
        db.add_announcement(conn, OFFLINE_TITLE, OFFLINE_BODY)
    return True


async def watch_drive() -> None:
    """Check the guest drive once a minute and announce changes."""
    was_online: bool | None = None
    while True:
        online = await storage.refresh(BACKGROUND_SECONDS)
        if online is None:  # not known yet: nothing to say
            await asyncio.sleep(DRIVE_CHECK_SECONDS)
            continue
        try:
            conn = db.connect(settings.database_path)
            try:
                if announce_drive_change(conn, was_online, online):
                    title, body = (BACK_TITLE, BACK_BODY) if online else (OFFLINE_TITLE, OFFLINE_BODY)
                    await push.announced(conn, title, body, None)
            finally:
                conn.close()
            was_online = online
        except sqlite3.Error:
            log.exception("could not post the guest drive announcement")
        await asyncio.sleep(DRIVE_CHECK_SECONDS)
