import asyncio
import logging
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.usage import get_tracker
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.arr import ArrError
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app
from app.usage import MIN_INTERVAL_SECONDS, Usage, UsageTracker, compute_usage
from tests.fake_arr import API_KEY, BASE_URL, FakeArr

GB = 1024**3
MOVIE = {"id": 7, "title": "A Movie", "tmdbId": 100, "sizeOnDisk": 4 * GB}
SERIES = {"id": 9, "title": "A Show", "tvdbId": 555}
EPISODE_FILES = [
    {"id": 1, "seriesId": 9, "seasonNumber": 1, "size": 1 * GB},
    {"id": 2, "seriesId": 9, "seasonNumber": 1, "size": 1 * GB},
    {"id": 3, "seriesId": 9, "seasonNumber": 2, "size": 2 * GB},
    {"id": 4, "seriesId": 9, "seasonNumber": 2, "size": 3 * GB},
    {"id": 5, "seriesId": 9, "seasonNumber": 3, "size": 7 * GB},
]


def by_param(name: str, table: dict[str, list]):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=table.get(request.url.params[name], []))

    return handler


@pytest.fixture
def fake_sonarr():
    fake = FakeArr()
    yield fake
    assert not any("/command" in r.url.path for r in fake.requests)


@pytest.fixture
async def arrs(fake_arr, fake_sonarr):
    fake_arr.on_call("GET", "/movie", by_param("tmdbId", {"100": [MOVIE]}))
    fake_sonarr.on_call("GET", "/series", by_param("tvdbId", {"555": [SERIES]}))
    fake_sonarr.on_call("GET", "/episodefile", by_param("seriesId", {"9": EPISODE_FILES}))
    async with (
        RadarrClient(BASE_URL, API_KEY, transport=fake_arr.transport) as radarr,
        SonarrClient(BASE_URL, API_KEY, transport=fake_sonarr.transport) as sonarr,
    ):
        yield radarr, sonarr


def add_user(conn, jellyfin_id: str, budget: int = 0) -> int:
    row = dbmod.upsert_user(conn, jellyfin_id, jellyfin_id, "guest")
    conn.execute("UPDATE users SET budget_bytes = ? WHERE id = ?", (budget, row["id"]))
    conn.commit()
    return row["id"]


def own(conn, user_id: int, *, tmdb: int | None = None, tvdb: int | None = None, season: int | None = None):
    kind = "movie" if tmdb is not None else "season"
    conn.execute(
        "INSERT INTO ownership (user_id, media_type, tmdb_id, tvdb_id, season_number, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, kind, tmdb, tvdb, season, dbmod.utcnow()),
    )
    conn.commit()


@pytest.mark.anyio
async def test_movie_and_one_season_count_exactly_their_files(db, arrs):
    ana = add_user(db, "ana")
    own(db, ana, tmdb=100)
    own(db, ana, tvdb=555, season=2)
    usage = await compute_usage(db, *arrs)
    assert usage == {ana: Usage(movies=4 * GB, tv=5 * GB)}  # nothing from season 1 or 3


@pytest.mark.anyio
async def test_two_guests_with_seasons_of_one_series_are_counted_separately(db, arrs, fake_sonarr):
    ana, ben = add_user(db, "ana"), add_user(db, "ben")
    own(db, ana, tvdb=555, season=1)
    own(db, ben, tvdb=555, season=3)
    usage = await compute_usage(db, *arrs)
    assert usage == {ana: Usage(tv=2 * GB), ben: Usage(tv=7 * GB)}
    # One series lookup and one episode-file listing for both owners.
    assert [r.url.path for r in fake_sonarr.requests] == ["/api/v3/series", "/api/v3/episodefile"]


@pytest.mark.anyio
async def test_titles_missing_from_the_arrs_count_as_zero(db, arrs):
    ana = add_user(db, "ana")
    own(db, ana, tmdb=999)
    own(db, ana, tvdb=777, season=1)
    assert await compute_usage(db, *arrs) == {ana: Usage()}


@pytest.mark.anyio
async def test_background_task_waits_at_least_15_minutes(monkeypatch):
    tracker = UsageTracker()
    runs, sleeps = [], []

    async def fake_refresh():
        runs.append(1)
        if len(runs) == 2:
            raise ArrError("Radarr", "down")  # a failed run is logged and the loop goes on

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 3:
            raise RuntimeError("stop")

    monkeypatch.setattr(tracker, "refresh_from_settings", fake_refresh)
    with pytest.raises(RuntimeError):
        await tracker.run_periodic(interval=60, sleep=fake_sleep)
    assert MIN_INTERVAL_SECONDS == 900
    assert sleeps == [900, 900, 900] and len(runs) == 3


@pytest.mark.anyio
async def test_background_task_survives_unexpected_errors(monkeypatch, caplog):
    tracker = UsageTracker()
    runs, sleeps = [], []

    async def fake_refresh():
        runs.append(1)
        if len(runs) == 1:
            raise sqlite3.OperationalError("database is locked")

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(tracker, "refresh_from_settings", fake_refresh)
    with caplog.at_level(logging.ERROR, logger="app.usage"), pytest.raises(asyncio.CancelledError):
        await tracker.run_periodic(sleep=fake_sleep)
    assert sleeps == [900, 900] and len(runs) == 2  # the failed run was followed by another
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and errors[0].exc_info is not None  # logged with traceback


@pytest.mark.anyio
async def test_background_task_stops_on_cancel(monkeypatch):
    tracker = UsageTracker()

    async def cancelled_refresh():
        raise asyncio.CancelledError

    async def fake_sleep(seconds):
        raise AssertionError("must not keep running after cancellation")

    monkeypatch.setattr(tracker, "refresh_from_settings", cancelled_refresh)
    with pytest.raises(asyncio.CancelledError):
        await tracker.run_periodic(sleep=fake_sleep)


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "radarr_url", "")
    tracker = UsageTracker()
    app.dependency_overrides[get_tracker] = lambda: tracker
    c = TestClient(app, base_url="https://testserver")
    c.tracker = tracker
    yield c
    app.dependency_overrides.clear()


def sign_in(client, user_id: int) -> None:
    client.cookies.set(SESSION_COOKIE, make_session(user_id))


@pytest.mark.anyio
async def test_me_usage_returns_movies_tv_and_budget(client, db, arrs):
    ana = add_user(db, "ana", budget=100 * GB)
    own(db, ana, tmdb=100)
    own(db, ana, tvdb=555, season=2)
    await client.tracker.refresh(db, *arrs)
    sign_in(client, ana)
    r = client.get("/api/me/usage")
    assert r.status_code == 200
    assert r.json() == {"movies": 4 * GB, "tv": 5 * GB, "reserved": 0, "budget": 100 * GB}


def test_me_usage_for_guest_without_titles_is_zero(client, db, monkeypatch):
    ana = add_user(db, "ana", budget=GB)

    async def empty_refresh():
        client.tracker._snapshot = {}

    monkeypatch.setattr(client.tracker, "refresh_from_settings", empty_refresh)
    sign_in(client, ana)
    assert client.get("/api/me/usage").json() == {"movies": 0, "tv": 0, "reserved": 0, "budget": GB}


def test_me_usage_reports_requests_on_their_way_as_reserved(client, db, monkeypatch):
    # Budget 8 GB, nothing on disk, one 5 GB movie still downloading.
    ana = add_user(db, "ana", budget=8 * GB)
    for title, size, state in (("Downloading", 5, "added"), ("Gone", 3, "removed")):
        dbmod.record_request(
            db,
            user_id=ana,
            media_type="movie",
            title=title,
            estimate_bytes=size * GB,
            state=state,
            tmdb_id=size,
        )
    db.commit()

    async def empty_refresh():
        client.tracker._snapshot = {}

    monkeypatch.setattr(client.tracker, "refresh_from_settings", empty_refresh)
    sign_in(client, ana)
    assert client.get("/api/me/usage").json() == {"movies": 0, "tv": 0, "reserved": 5 * GB, "budget": 8 * GB}


def test_me_usage_when_arrs_unreachable_before_first_run(client, db, monkeypatch):
    async def failing_refresh():
        raise ArrError("Sonarr", "down")

    monkeypatch.setattr(client.tracker, "refresh_from_settings", failing_refresh)
    sign_in(client, add_user(db, "ana"))
    assert client.get("/api/me/usage").status_code == 502


def test_me_usage_needs_sign_in(client):
    assert client.get("/api/me/usage").status_code == 401


# a season request stops being reserved once every episode has its file.
def season_request(conn, user_id: int, season: int, estimate: int) -> int:
    rid = dbmod.record_request(
        conn,
        user_id=user_id,
        media_type="season",
        tvdb_id=555,
        season_number=season,
        title="A Show",
        estimate_bytes=estimate,
        state="added",
    )
    dbmod.add_season_owner(conn, user_id, 555, season, rid)
    conn.commit()
    return rid


@pytest.mark.anyio
async def test_refresh_marks_complete_season_ready_and_keeps_partial_reserved(
    db, fake_sonarr, arrs, arrival_pokes
):
    series = {
        **SERIES,
        "seasons": [
            {"seasonNumber": 1, "statistics": {"totalEpisodeCount": 2, "episodeFileCount": 2}},
            {"seasonNumber": 2, "statistics": {"totalEpisodeCount": 3, "episodeFileCount": 2}},
        ],
    }
    fake_sonarr.on_call("GET", "/series", by_param("tvdbId", {"555": [series]}))
    ana = add_user(db, "ana")
    done = season_request(db, ana, 1, 10 * GB)
    partial = season_request(db, ana, 2, 9 * GB)
    tracker = UsageTracker()

    await tracker.refresh(db, *arrs)

    states = {r["id"]: r["state"] for r in db.execute("SELECT id, state FROM requests")}
    assert states == {done: "ready", partial: "added"}
    assert len(arrival_pokes) == 1  # announced once Jellyfin lists it (app.arrival)
    # Season 1 counts its files only (2 GB); season 2, still downloading, stays reserved.
    assert tracker.get(ana).tv == 2 * GB + 5 * GB
    assert dbmod.reserved_bytes(db, ana) == 9 * GB


# once a season's download is in Sonarr's queue, the larger of estimate and real size is held.
def queued(entry_id: int, season: int, size: int, download_id: str, series_id: int = 9) -> dict:
    return {
        "id": entry_id,
        "seriesId": series_id,
        "seasonNumber": season,
        "size": size,
        "sizeleft": size,
        "downloadId": download_id,
    }


@pytest.mark.anyio
async def test_queued_download_larger_than_the_estimate_is_reserved_once(db, fake_sonarr, arrs):
    series = {
        **SERIES,
        "seasons": [
            {"seasonNumber": 2, "statistics": {"totalEpisodeCount": 6, "episodeFileCount": 0}},
            {"seasonNumber": 3, "statistics": {"totalEpisodeCount": 6, "episodeFileCount": 0}},
        ],
    }
    fake_sonarr.on_call("GET", "/series", by_param("tvdbId", {"555": [series]}))
    fake_sonarr.on_call("GET", "/episodefile", by_param("seriesId", {}))
    queue = [
        # A 14 GB season pack for season 2, listed once per episode.
        *(queued(i, 2, 14 * GB, "PACK") for i in range(1, 7)),
        # Season 3 downloads two smaller files: 2 GB in all, under its 9 GB estimate.
        queued(7, 3, 1 * GB, "E1"),
        queued(8, 3, 1 * GB, "E2"),
        # Another series.
        queued(9, 2, 50 * GB, "OTHER", series_id=77),
    ]
    fake_sonarr.on("GET", "/queue/details", queue)
    ana = add_user(db, "ana")
    big = season_request(db, ana, 2, 8 * GB)
    small = season_request(db, ana, 3, 9 * GB)

    await UsageTracker().refresh(db, *arrs)

    sizes = {r["id"]: r["download_bytes"] for r in db.execute("SELECT id, download_bytes FROM requests")}
    assert sizes == {big: 14 * GB, small: 2 * GB}
    assert dbmod.reserved_bytes(db, ana) == 14 * GB + 9 * GB
    assert [r.url.path for r in fake_sonarr.requests].count("/api/v3/queue/details") == 1


@pytest.mark.anyio
async def test_queue_is_not_read_when_no_season_is_on_its_way(db, fake_sonarr, arrs):
    own(db, add_user(db, "ana"), tvdb=555, season=2)

    await UsageTracker().refresh(db, *arrs)

    assert all("/queue" not in r.url.path for r in fake_sonarr.requests)


@pytest.mark.anyio
async def test_unreadable_queue_keeps_the_estimate(db, fake_sonarr, arrs, caplog):
    fake_sonarr.on("GET", "/queue/details", {"message": "boom"}, status=500)
    ana = add_user(db, "ana")
    season_request(db, ana, 2, 8 * GB)

    await UsageTracker().refresh(db, *arrs)

    assert dbmod.reserved_bytes(db, ana) == 8 * GB
    assert "could not read the Sonarr queue" in caplog.text
