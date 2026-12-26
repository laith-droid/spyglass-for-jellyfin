"""Downloaded titles wait here until Jellyfin lists them for their guest.

A request turns "ready" in the ledger once its files are on disk (that ends its budget reservation,
see app.usage). Jellyfin may still not list the title for hours (it skips an empty library folder
until a full scan), so the guest is only told it is ready once Jellyfin lists it. The wait lives in
the database (`requests.listed_at` and `searchable_at`), so it survives a restart.

One background worker, started on boot and whenever requests turn ready, checks while anything waits:

- each waiting request is looked up in its guest's library listing (the cached copy first, a fresh
  one only when the cached copy does not have it; for a season, its episodes). Listed requests get
  `listed_at` and their push notification, once;
- once at least one listed title waits for search and the scheduled task `TASK_KEY` is Idle, it is
  started and every listed title shares that run. A title Jellyfin's search could not be refreshed
  for within `GIVE_UP_SECONDS` of being listed waits for the nightly run instead;
- a request Jellyfin still does not list `OVERDUE_SECONDS` after turning ready is logged once and
  counted on the Bridge (`not_in_jellyfin`) until Jellyfin lists it or the guest removes it.

Checks are at least `CHECK_SECONDS` apart, also across worker restarts, so this worker reaches
Jellyfin no more often than every 15 minutes (the rule for background jobs). The first check after
a quiet spell runs at once. Errors are logged as warnings and the next check still runs; a guest
whose library cannot be read is skipped for that check, so the other guests are not held up.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from app import db, push
from app.config import settings
from app.integrations.jellyfin import JellyfinClient

log = logging.getLogger(__name__)

TASK_KEY = "task-meilisearch-reindex-full"
CHECK_SECONDS = 15 * 60.0
GIVE_UP_SECONDS = 60 * 60.0
OVERDUE_SECONDS = 24 * 60 * 60.0


def _provider_id(item: dict, name: str) -> str | None:
    for key, value in (item.get("ProviderIds") or {}).items():
        if str(key).lower() == name:
            return str(value)
    return None


def _iso_ago(seconds: float) -> str:
    return (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat(timespec="seconds")


def overdue_counts(conn) -> dict[int, int]:
    """Per user: requests Jellyfin has not listed `OVERDUE_SECONDS` after they turned ready."""
    return db.unlisted_since(conn, _iso_ago(OVERDUE_SECONDS))


class ArrivalWatcher:
    def __init__(
        self,
        client: Callable[[], JellyfinClient] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep=asyncio.sleep,
    ) -> None:
        self._client = client
        self._clock = clock
        self._sleep = sleep
        self._last_check: float | None = None
        self._missing_logged = False
        self._overdue_logged: set[int] = set()
        self._task: asyncio.Task | None = None

    def configured(self) -> bool:
        return self._client is not None or bool(settings.jellyfin_url and settings.jellyfin_api_key)

    def poke(self) -> None:
        """Make sure the worker runs (after requests turned ready, and on boot). Never raises."""
        try:
            if self.configured() and (self._task is None or self._task.done()):
                self._task = asyncio.get_running_loop().create_task(self._run())
        except Exception:
            log.warning("could not start the Jellyfin listing check", exc_info=True)

    async def wait(self) -> None:
        """Until nothing waits any more (for tests)."""
        if self._task is not None:
            await self._task

    def _open(self) -> JellyfinClient:
        if self._client is not None:
            return self._client()
        return JellyfinClient(settings.jellyfin_url, settings.jellyfin_api_key)

    async def _run(self) -> None:
        while True:
            try:
                conn = db.connect(settings.database_path)
                try:
                    waiting = db.awaiting_jellyfin(conn)
                finally:
                    conn.close()
            except Exception:
                log.warning("could not read the requests waiting for Jellyfin", exc_info=True)
                return
            if not waiting:
                return
            if self._last_check is not None:
                wait = self._last_check + CHECK_SECONDS - self._clock()
                if wait > 0:
                    await self._sleep(wait)
                    continue
            self._last_check = self._clock()
            try:
                await self.check()
            except Exception as exc:
                log.warning("Jellyfin listing check failed: %s", exc)

    async def check(self) -> None:
        """One check: mark and announce what Jellyfin lists now, refresh its search, log what is overdue."""
        conn = db.connect(settings.database_path)
        try:
            async with self._open() as jf:
                listed = await self._listed(jf, db.unlisted_requests(conn))
                if listed:
                    # Recorded before the push: a crash in between skips a notification, never repeats one.
                    db.mark_listed(conn, [r["id"] for r in listed])
                    # A main-library season someone asked for also gets a Log entry: it is not in
                    # their quarters, so the Log is where they find out.
                    for row in listed:
                        if row["main"]:
                            db.add_announcement(
                                conn,
                                push.ready_title(row),
                                push.MAIN_READY_BODY,
                                row["user_id"],
                                link=push.ready_link(row),
                            )
                    conn.commit()
                    await push.requests_ready(conn, listed)
                await self._refresh_search(jf, conn)
        finally:
            try:
                # Also when Jellyfin or the search refresh failed: that is when overdue titles matter.
                self._log_overdue(conn)
            finally:
                conn.close()

    async def _listed(self, jf: JellyfinClient, rows: list) -> list:
        by_user: dict[str, list] = {}
        for row in rows:
            by_user.setdefault(row["jellyfin_id"], []).append(row)
        listed = []
        for user, mine in by_user.items():
            # One guest's lookup failing (e.g. an account deleted from Jellyfin) must not hold up the
            # others. Titles found before the failure stay listed; the rest wait for the next check.
            try:
                missing = []
                items = await jf.library_items(user)
                for row in mine:
                    if await self._is_listed(jf, user, row, items):
                        listed.append(row)
                    else:
                        missing.append(row)
                if missing:
                    # The cached copy may be from before the import: read it fresh once.
                    items = await jf.library_items(user, max_age=0)
                    for row in missing:
                        if await self._is_listed(jf, user, row, items):
                            listed.append(row)
            except Exception as exc:
                log.warning("could not read the Jellyfin library of a guest (%d waiting): %s", len(mine), exc)
        return listed

    async def _is_listed(self, jf: JellyfinClient, user: str, row, items: list[dict]) -> bool:
        if row["media_type"] == "movie":
            return any(
                i.get("Type") == "Movie" and _provider_id(i, "tmdb") == str(row["tmdb_id"]) for i in items
            )
        for series in items:
            if series.get("Type") == "Series" and _provider_id(series, "tvdb") == str(row["tvdb_id"]):
                episodes = await jf.series_episodes(user, series["Id"])
                if any(e.get("ParentIndexNumber") == row["season_number"] for e in episodes):
                    return True
        return False

    async def _refresh_search(self, jf: JellyfinClient, conn) -> None:
        rows = db.unsearchable_requests(conn)
        if not rows:
            return
        task = await jf.scheduled_task(TASK_KEY)
        if task is None:
            if not self._missing_logged:
                self._missing_logged = True
                log.info("Jellyfin has no %s task (no search plugin); search is not refreshed", TASK_KEY)
            done = rows
        elif task.get("State") == "Idle":
            await jf.start_scheduled_task(task["Id"])
            done = rows
        else:
            cutoff = _iso_ago(GIVE_UP_SECONDS)
            done = [r for r in rows if r["listed_at"] < cutoff]
            for row in done:
                log.warning(
                    "Jellyfin search was busy for request %s; it waits for the nightly run", row["id"]
                )
        db.mark_searchable(conn, [r["id"] for r in done])
        conn.commit()

    def _log_overdue(self, conn) -> None:
        cutoff = _iso_ago(OVERDUE_SECONDS)
        for row in db.unlisted_requests(conn):
            if row["updated_at"] < cutoff and row["id"] not in self._overdue_logged:
                self._overdue_logged.add(row["id"])
                log.warning(
                    "Jellyfin still does not list request %s (tmdb=%s tvdb=%s season=%s) a day later",
                    row["id"],
                    row["tmdb_id"],
                    row["tvdb_id"],
                    row["season_number"],
                )


watcher = ArrivalWatcher()
