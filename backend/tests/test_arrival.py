"""Downloaded titles turn ready only once Jellyfin lists them, against a fake Jellyfin
and a fake clock."""

import asyncio
import logging

import httpx
import pytest

from app import db as dbmod
from app.arrival import CHECK_SECONDS, TASK_KEY, ArrivalWatcher, overdue_counts
from app.integrations.jellyfin import JellyfinClient, JellyfinError
from tests.fake_jellyfin import items_response

pytestmark = pytest.mark.anyio

ANA = "jf-ana"
PHONE = "https://fcm.googleapis.com/fcm/send/ana"


class Clock:
    """Fake time: `sleep` moves it on at once."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await asyncio.sleep(0)


class FakeJellyfin:
    """Library items that appear at a given time, episodes, and the scheduled task list."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.items: list[tuple[float, dict]] = []  # (appears at, item)
        self.episodes: dict[str, list[tuple[float, dict]]] = {}
        self.task_states: list[str] = []  # popped per task lookup; "Idle" once empty
        self.has_task = True
        self.errors = 0  # this many next /Items calls answer 500
        self.gone: set[str] = set()  # Jellyfin user ids whose /Items calls answer 404
        self.tasks_broken = False  # /ScheduledTasks answers 500
        self.starts: list[float] = []
        self.listings = 0
        self.call_times: list[float] = []

    def add(self, item: dict, at: float = 0.0) -> None:
        self.items.append((at, item))

    def assert_checks_spaced(self) -> None:
        checks = sorted(set(self.call_times))
        assert all(b - a >= CHECK_SECONDS for a, b in zip(checks, checks[1:], strict=False)), checks

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.call_times.append(self.clock.now)
        path = request.url.path
        if path == "/Items":
            if self.errors:
                self.errors -= 1
                return httpx.Response(500)
            if request.url.params.get("userId") in self.gone:
                return httpx.Response(404)
            parent = request.url.params.get("parentId")
            if not parent:
                self.listings += 1
            pool = self.episodes.get(parent, []) if parent else self.items
            return items_response([i for t, i in pool if t <= self.clock.now], request.url.params)
        if path == "/ScheduledTasks" and self.tasks_broken:
            return httpx.Response(500)
        if path == "/ScheduledTasks" and request.method == "GET":
            state = self.task_states.pop(0) if self.task_states else "Idle"
            tasks = [{"Id": "other", "Key": "RefreshLibrary", "State": "Idle"}]
            if self.has_task:
                tasks.append({"Id": "abc123", "Key": TASK_KEY, "State": state})
            return httpx.Response(200, json=tasks)
        if path == "/ScheduledTasks/Running/abc123" and request.method == "POST":
            self.starts.append(self.clock.now)
            return httpx.Response(204)
        return httpx.Response(404)

    def client(self) -> JellyfinClient:
        return JellyfinClient("http://jellyfin.test", "key", transport=httpx.MockTransport(self.handler))


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def jf(clock):
    return FakeJellyfin(clock)


@pytest.fixture
def watcher(clock, jf):
    return ArrivalWatcher(client=jf.client, clock=clock, sleep=clock.sleep)


def downloaded(conn, *titles: dict, guest: str = ANA, phone: str = PHONE) -> list[int]:
    """Requests whose files just landed (ledger "ready", not listed yet), for a guest with a phone (Ana)."""
    user = dbmod.upsert_user(conn, guest, guest, "guest")
    if not dbmod.push_subscriptions(conn, user["id"]):
        dbmod.save_push_subscription(conn, user["id"], phone, "k", "a")
    ids = [
        dbmod.record_request(conn, user_id=user["id"], title=f"t{i}", estimate_bytes=1, state="ready", **t)
        for i, t in enumerate(titles)
    ]
    conn.commit()
    return ids


def movie(tmdb_id: int) -> dict:
    return {"media_type": "movie", "tmdb_id": tmdb_id}


def season(tvdb_id: int, number: int) -> dict:
    return {"media_type": "season", "tvdb_id": tvdb_id, "season_number": number}


def listed(conn, rid: int) -> bool:
    return conn.execute("SELECT listed_at FROM requests WHERE id = ?", (rid,)).fetchone()[0] is not None


async def test_turns_ready_notifies_once_and_starts_search_once_jellyfin_lists_it(db, jf, watcher, fake_push):
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}}, at=3 * CHECK_SECONDS)
    (rid,) = downloaded(db, movie(10))

    await watcher.check()  # Jellyfin does not list it yet
    assert not listed(db, rid)
    assert fake_push.sent == []

    watcher.poke()
    await watcher.wait()

    assert listed(db, rid)
    assert fake_push.sent == [
        (PHONE, {"title": "t0 is ready", "body": "It is in your quarters now.", "url": "/#/quarters"})
    ]
    assert jf.starts == [3 * CHECK_SECONDS]
    jf.assert_checks_spaced()
    assert not dbmod.awaiting_jellyfin(db)


async def test_season_waits_for_its_own_episodes(db, jf, watcher, fake_push):
    jf.add({"Id": "s1", "Type": "Series", "ProviderIds": {"Tvdb": "100"}})
    jf.episodes["s1"] = [
        (0, {"Id": "e1", "Type": "Episode", "ParentIndexNumber": 1}),
        (2 * CHECK_SECONDS, {"Id": "e2", "Type": "Episode", "ParentIndexNumber": 2}),
    ]
    (rid,) = downloaded(db, season(100, 2))
    watcher.poke()
    await watcher.wait()
    assert listed(db, rid)
    assert jf.starts == [2 * CHECK_SECONDS]
    assert len(fake_push.sent) == 1


async def test_main_library_season_someone_asked_for_is_announced_in_the_log(db, jf, watcher, fake_push):
    # an approved ask is told under the same Jellyfin-listing rule, as a Log entry too.
    jf.add({"Id": "s1", "Type": "Series", "ProviderIds": {"Tvdb": "100"}})
    jf.episodes["s1"] = [(0, {"Id": "e1", "Type": "Episode", "ParentIndexNumber": 2})]
    (rid,) = downloaded(db, season(100, 2))
    db.execute("UPDATE requests SET main = 1 WHERE id = ?", (rid,))
    db.commit()
    await watcher.check()
    assert listed(db, rid)
    [(_, payload)] = fake_push.sent
    assert payload["body"] == "It is in the main library now."
    assert payload["url"] == "/#/spyglass/series/100"
    user_id = db.execute("SELECT user_id FROM requests WHERE id = ?", (rid,)).fetchone()[0]
    [entry] = dbmod.announcements_for(db, user_id)
    assert entry["title"] == "t0, season 2 is ready" and entry["user_id"] == user_id
    assert entry["link"] == "#/spyglass/series/100"


async def test_titles_listed_together_share_one_search_run(db, jf, watcher, fake_push):
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}})
    jf.add({"Id": "m2", "Type": "Movie", "ProviderIds": {"Tmdb": "20"}})
    downloaded(db, movie(10), movie(20))
    watcher.poke()
    watcher.poke()  # already running: no second worker
    await watcher.wait()
    assert jf.starts == [0]
    assert len(fake_push.sent) == 2


async def test_the_wait_survives_a_restart(db, jf, clock, fake_push):
    (rid,) = downloaded(db, movie(10))
    before = ArrivalWatcher(client=jf.client, clock=clock, sleep=clock.sleep)
    await before.check()  # not listed; then the app restarts
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}})

    after = ArrivalWatcher(client=jf.client, clock=clock, sleep=clock.sleep)
    after.poke()  # as on boot
    await after.wait()

    assert listed(db, rid)
    assert len(fake_push.sent) == 1
    assert jf.starts == [0]


async def test_search_refresh_still_waiting_is_started_after_a_restart(db, jf, clock, fake_push):
    jf.task_states = ["Running"]
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}})
    downloaded(db, movie(10))
    await ArrivalWatcher(client=jf.client, clock=clock, sleep=clock.sleep).check()
    assert jf.starts == []  # search was busy

    after = ArrivalWatcher(client=jf.client, clock=clock, sleep=clock.sleep)
    after.poke()
    await after.wait()
    assert jf.starts == [0]
    assert len(fake_push.sent) == 1  # not announced again


async def test_requests_ready_before_the_update_are_not_announced_again(db_path, jf, watcher, fake_push):
    conn = dbmod.connect(db_path)
    try:
        # A database from before this change (schema 8) with a request that was already ready.
        dbmod.schema_version(conn)
        for number, sql in enumerate(dbmod.MIGRATIONS[:8], start=1):
            conn.executescript(
                f"BEGIN;\n{sql}\nINSERT INTO schema_version (version) VALUES ({number});\nCOMMIT;"
            )
        downloaded(conn, movie(10))
        dbmod.migrate(conn)

        assert not dbmod.awaiting_jellyfin(conn)
        watcher.poke()
        await watcher.wait()
    finally:
        conn.close()
    assert jf.call_times == []  # Jellyfin is not even asked
    assert fake_push.sent == []


async def test_cached_listing_is_used_before_a_fresh_one(db, jf, watcher, fake_push):
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}})
    async with jf.client() as c:
        await c.library_items(ANA)  # e.g. a search a moment ago
    downloaded(db, movie(10))
    await watcher.check()
    assert jf.listings == 1


async def test_removed_request_is_not_waited_for(db, jf, watcher, fake_push):
    (rid,) = downloaded(db, movie(10))
    db.execute("UPDATE requests SET state = 'removed' WHERE id = ?", (rid,))
    db.commit()
    watcher.poke()
    await watcher.wait()
    assert jf.call_times == []


async def test_not_listed_after_a_day_is_raised_once(db, jf, watcher, caplog):
    caplog.set_level(logging.WARNING, logger="app.arrival")
    old, new = downloaded(db, movie(10), movie(20))
    db.execute("UPDATE requests SET updated_at = '2026-01-01T00:00:00+00:00' WHERE id = ?", (old,))
    db.commit()

    await watcher.check()
    await watcher.check()

    assert caplog.text.count("still does not list") == 1
    user = dbmod.user_by_jellyfin_id(db, ANA)["id"]
    assert overdue_counts(db) == {user: 1}  # shown on the Bridge
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}})
    await watcher.check()
    assert overdue_counts(db) == {}


async def test_missing_search_task_is_logged_once_and_nothing_starts(db, jf, watcher, caplog, fake_push):
    caplog.set_level(logging.INFO, logger="app.arrival")
    jf.has_task = False
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}})
    jf.add({"Id": "m2", "Type": "Movie", "ProviderIds": {"Tmdb": "20"}})
    downloaded(db, movie(10))
    watcher.poke()
    await watcher.wait()
    downloaded(db, movie(20))
    watcher.poke()
    await watcher.wait()
    assert jf.starts == []
    assert caplog.text.count("no search plugin") == 1
    assert len(fake_push.sent) == 2


async def test_jellyfin_error_is_a_warning_and_the_next_check_still_runs(db, jf, watcher, caplog, fake_push):
    caplog.set_level(logging.WARNING, logger="app.arrival")
    jf.errors = 1
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}})
    (rid,) = downloaded(db, movie(10))
    watcher.poke()
    await watcher.wait()
    assert listed(db, rid)
    assert jf.starts == [CHECK_SECONDS]
    assert "could not read the Jellyfin library" in caplog.text


async def test_one_guests_lookup_failing_does_not_hold_up_the_others(db, jf, watcher, caplog, fake_push):
    caplog.set_level(logging.WARNING, logger="app.arrival")
    ben_phone = "https://fcm.googleapis.com/fcm/send/ben"
    jf.gone.add(ANA)  # e.g. Ana's account was deleted from Jellyfin
    jf.add({"Id": "m2", "Type": "Movie", "ProviderIds": {"Tmdb": "20"}})
    (stuck,) = downloaded(db, movie(10))
    db.execute("UPDATE requests SET updated_at = '2026-01-01T00:00:00+00:00' WHERE id = ?", (stuck,))
    (ben_rid,) = downloaded(db, movie(20), guest="jf-ben", phone=ben_phone)

    await watcher.check()

    assert listed(db, ben_rid)
    assert not listed(db, stuck)
    assert [endpoint for endpoint, _ in fake_push.sent] == [ben_phone]
    assert jf.starts == [0]
    assert "could not read the Jellyfin library" in caplog.text
    assert caplog.text.count("still does not list") == 1  # the overdue log still runs


async def test_titles_found_stay_listed_when_the_fresh_lookup_fails(db, jf, watcher, fake_push):
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}})
    async with jf.client() as c:
        await c.library_items(ANA)  # cached copy with movie 10, not movie 20
    found, missing = downloaded(db, movie(10), movie(20))
    jf.errors = 1  # the fresh read for movie 20 fails

    await watcher.check()

    assert listed(db, found)
    assert not listed(db, missing)
    assert len(fake_push.sent) == 1


async def test_overdue_is_logged_when_the_search_refresh_fails(db, jf, watcher, caplog, fake_push):
    caplog.set_level(logging.WARNING, logger="app.arrival")
    jf.tasks_broken = True
    jf.add({"Id": "m1", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}})
    _, old = downloaded(db, movie(10), movie(20))
    db.execute("UPDATE requests SET updated_at = '2026-01-01T00:00:00+00:00' WHERE id = ?", (old,))
    db.commit()

    with pytest.raises(JellyfinError):
        await watcher.check()

    assert caplog.text.count("still does not list") == 1


async def test_nothing_runs_without_jellyfin_settings(db, monkeypatch):
    from app import arrival

    monkeypatch.setattr(arrival.settings, "jellyfin_url", "")
    watcher = ArrivalWatcher()
    downloaded(db, movie(10))
    watcher.poke()
    assert watcher._task is None
