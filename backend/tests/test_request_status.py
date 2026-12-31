"""Request status: queued → downloading → ready, or failed, from a fake Radarr/Sonarr queue."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.auth import get_jellyfin
from app.api.estimate import get_arrs
from app.api.usage import get_tracker
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app
from app.usage import UsageTracker
from tests.fake_arr import API_KEY, BASE_URL, FakeArr
from tests.fake_jellyfin import FakeJellyfin

GB = 1024**3

# Radarr: tmdb id -> movie. 1 queued, 2 downloading, 3 ready, 4 failed in the queue, 5 waiting in
# the download client. tmdb 6 is not in Radarr at all.
MOVIES = {
    1: {"id": 11, "title": "Queued", "tmdbId": 1, "hasFile": False},
    2: {"id": 12, "title": "Downloading", "tmdbId": 2, "hasFile": False},
    3: {"id": 13, "title": "Ready", "tmdbId": 3, "hasFile": True, "sizeOnDisk": 4 * GB},
    4: {"id": 14, "title": "Broken", "tmdbId": 4, "hasFile": False},
    5: {"id": 15, "title": "Waiting", "tmdbId": 5, "hasFile": False},
}
MOVIE_QUEUE = [
    {"id": 1, "movieId": 12, "status": "downloading", "size": 4 * GB, "sizeleft": 1 * GB},
    {
        "id": 2,
        "movieId": 14,
        "status": "completed",
        "trackedDownloadState": "importFailed",
        "size": 1,
        "sizeleft": 0,
    },
    {"id": 3, "movieId": 15, "status": "queued", "size": 4 * GB, "sizeleft": 4 * GB},
    {"id": 4, "movieId": 99, "status": "downloading", "size": 10, "sizeleft": 5},  # someone else's
]


def season(number: int, files: int, total: int) -> dict:
    return {
        "seasonNumber": number,
        "monitored": True,
        "statistics": {"episodeFileCount": files, "totalEpisodeCount": total},
    }


SERIES = {
    200: {
        "id": 2,
        "title": "Guest Show",
        "tvdbId": 200,
        "path": "/guest/tv/Guest Show",
        "seasons": [
            season(1, 8, 8),
            season(2, 1, 8),
            season(3, 0, 8),
            # Still airing: 5 of 10 aired, all 5 downloaded.
            {
                **season(4, 5, 10),
                "statistics": {"episodeFileCount": 5, "episodeCount": 5, "totalEpisodeCount": 10},
            },
            # Still airing: 5 aired, 3 downloaded.
            {
                **season(5, 3, 10),
                "statistics": {"episodeFileCount": 3, "episodeCount": 5, "totalEpisodeCount": 10},
            },
        ],
    }
}
TV_QUEUE = [
    {
        "id": 5,
        "seriesId": 2,
        "seasonNumber": 2,
        "episodeId": 1,
        "status": "downloading",
        "size": 100,
        "sizeleft": 100,
    },
    {
        "id": 6,
        "seriesId": 2,
        "seasonNumber": 2,
        "episodeId": 2,
        "status": "downloading",
        "size": 100,
        "sizeleft": 0,
    },
]


def by_id(table: dict, param: str):
    def handler(request: httpx.Request) -> httpx.Response:
        hit = table.get(int(request.url.params[param])) if param in request.url.params else None
        return httpx.Response(200, json=[hit] if hit else [])

    return handler


@pytest.fixture
def radarr(fake_arr: FakeArr):
    fake_arr.on_call("GET", "/movie", by_id(MOVIES, "tmdbId"))
    fake_arr.on("GET", "/queue/details", MOVIE_QUEUE)
    return fake_arr


@pytest.fixture
def sonarr():
    fake = FakeArr()
    fake.on_call("GET", "/series", by_id(SERIES, "tvdbId"))
    fake.on("GET", "/episodefile", [])
    fake.on("GET", "/queue/details", TV_QUEUE)
    return fake


PUBLIC = "https://watch.example.test"
# Jellyfin lists the ready movie and the guest show with its season 1 as its own item.
JF_LIBRARY = [
    {"Id": "movie3", "Type": "Movie", "ProviderIds": {"Tmdb": "3"}},
    {"Id": "series200", "Type": "Series", "ProviderIds": {"Tvdb": "200"}},
    {"Id": "season200s1", "Type": "Season", "SeriesId": "series200", "IndexNumber": 1},
]


@pytest.fixture
def jellyfin():
    return FakeJellyfin([dict(i) for i in JF_LIBRARY])


@pytest.fixture
def client(db, radarr, sonarr, jellyfin, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    usage = UsageTracker()

    async def arrs_override():
        async with (
            RadarrClient(BASE_URL, API_KEY, transport=radarr.transport) as r,
            SonarrClient(BASE_URL, API_KEY, transport=sonarr.transport) as s,
        ):
            yield r, s

    monkeypatch.setattr(settings, "jellyfin_public_url", PUBLIC)
    app.dependency_overrides[get_arrs] = arrs_override
    app.dependency_overrides[get_tracker] = lambda: usage
    app.dependency_overrides[get_jellyfin] = jellyfin.override()
    c = TestClient(app, base_url="https://testserver")
    c.usage = usage
    yield c
    app.dependency_overrides.clear()


def sign_in(client, db, jellyfin_id="jf-ana") -> int:
    user = dbmod.upsert_user(db, jellyfin_id, jellyfin_id, "guest")
    client.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    return user["id"]


def movie_row(db, uid: int, tmdb_id: int, state: str = "added") -> int:
    rid = dbmod.record_request(
        db,
        user_id=uid,
        media_type="movie",
        tmdb_id=tmdb_id,
        title=f"m{tmdb_id}",
        estimate_bytes=GB,
        state=state,
    )
    db.commit()
    return rid


def season_row(db, uid: int, number: int, state: str = "added") -> int:
    rid = dbmod.record_request(
        db,
        user_id=uid,
        media_type="season",
        tvdb_id=200,
        season_number=number,
        title="Guest Show",
        estimate_bytes=GB,
        state=state,
    )
    db.commit()
    return rid


def states(client) -> dict[int, tuple[str, int | None]]:
    r = client.get("/api/requests")
    assert r.status_code == 200, r.text
    return {item["id"]: (item["state"], item["progress"]) for item in r.json()}


def ledger_state(db, rid: int) -> str:
    return db.execute("SELECT state FROM requests WHERE id = ?", (rid,)).fetchone()["state"]


def test_each_movie_state_from_the_queue(client, db):
    uid = sign_in(client, db)
    ids = {tmdb: movie_row(db, uid, tmdb) for tmdb in (1, 2, 3, 4, 5)}

    got = states(client)

    assert got[ids[1]] == ("queued", None)
    assert got[ids[2]] == ("downloading", 75)
    assert got[ids[3]] == ("waiting", None)  # downloaded; ready once Jellyfin lists it
    assert got[ids[4]] == ("failed", None)
    assert got[ids[5]] == ("queued", None)


def test_each_season_state_from_the_queue(client, db):
    uid = sign_in(client, db)
    s1, s2, s3 = season_row(db, uid, 1), season_row(db, uid, 2), season_row(db, uid, 3)

    got = states(client)

    assert got[s1] == ("waiting", None)
    assert got[s2] == ("downloading", 50)  # two episodes in the queue, one done
    assert got[s3] == ("queued", None)


def test_airing_season_is_ready_once_every_aired_episode_has_its_file(client, db):
    uid = sign_in(client, db)
    airing, behind = season_row(db, uid, 4), season_row(db, uid, 5)
    assert dbmod.reserved_bytes(db, uid) == 2 * GB

    got = states(client)

    assert got[airing] == ("waiting", None)  # totalEpisodeCount 10 > episodeCount 5
    assert got[behind] == ("queued", None)  # an aired episode is still missing
    assert ledger_state(db, airing) == "ready"  # reservation ends; later episodes count on disk
    assert ledger_state(db, behind) == "added"
    assert dbmod.reserved_bytes(db, uid) == GB


def test_ready_is_written_back_and_ends_the_reservation(client, db, arrival_pokes):
    uid = sign_in(client, db)
    ready, waiting = movie_row(db, uid, 3), movie_row(db, uid, 1)
    assert dbmod.reserved_bytes(db, uid) == 2 * GB

    states(client)

    # The Jellyfin listing check is started; it announces the title once Jellyfin lists it.
    assert arrival_pokes
    assert ledger_state(db, ready) == "ready"
    assert ledger_state(db, waiting) == "added"
    assert dbmod.reserved_bytes(db, uid) == GB
    assert client.usage.ready  # usage recomputed right away, so the files count on disk


def test_downloaded_title_is_not_pushed_before_jellyfin_lists_it(client, db, fake_push):
    uid = sign_in(client, db)
    rid = movie_row(db, uid, 3)
    dbmod.save_push_subscription(db, uid, "https://fcm.googleapis.com/fcm/send/ana", "k", "a")

    assert states(client)[rid] == ("waiting", None)
    assert states(client)[rid] == ("waiting", None)  # still not listed
    assert fake_push.sent == []

    dbmod.mark_listed(db, [rid])
    db.commit()
    assert states(client)[rid] == ("ready", None)


def test_queue_failure_is_shown_but_keeps_the_reservation(client, db):
    uid = sign_in(client, db)
    rid = movie_row(db, uid, 4)

    assert states(client)[rid] == ("failed", None)
    assert ledger_state(db, rid) == "added"  # Radarr may still grab another release


def test_title_gone_from_radarr_is_failed(client, db):
    uid = sign_in(client, db)
    rid = movie_row(db, uid, 6)

    assert states(client)[rid] == ("failed", None)
    assert ledger_state(db, rid) == "failed"


def test_failed_add_is_listed_but_hidden_by_a_later_retry(client, db):
    uid = sign_in(client, db)
    old_fail = movie_row(db, uid, 1, state="failed")
    retry = movie_row(db, uid, 1)
    lone_fail = movie_row(db, uid, 2, state="failed")
    movie_row(db, uid, 5, state="refused_over_budget")

    got = states(client)

    assert set(got) == {retry, lone_fail}
    assert old_fail not in got
    assert got[lone_fail] == ("failed", None)


def test_removed_request_is_not_listed(client, db, radarr):
    uid = sign_in(client, db)
    removed = movie_row(db, uid, 1, state="removed")  # removed from the locker
    kept = movie_row(db, uid, 3, state="ready")

    got = states(client)

    assert removed not in got
    assert set(got) == {kept}
    assert radarr.requests == []  # nothing on its way, so Radarr is not asked


def test_only_my_requests_and_no_arr_calls_when_nothing_is_on_its_way(client, db, radarr, sonarr):
    other = dbmod.upsert_user(db, "jf-bo", "jf-bo", "guest")["id"]
    movie_row(db, other, 1)
    uid = sign_in(client, db)
    mine = movie_row(db, uid, 3, state="ready")
    dbmod.mark_listed(db, [mine])
    db.commit()

    assert states(client) == {mine: ("ready", None)}
    assert radarr.requests == sonarr.requests == []


def test_one_queue_call_per_service_however_many_requests(client, db, radarr, sonarr):
    uid = sign_in(client, db)
    for tmdb in (1, 2, 4, 5):
        movie_row(db, uid, tmdb)
    season_row(db, uid, 2)
    season_row(db, uid, 3)

    states(client)

    for fake in (radarr, sonarr):
        assert [r.url.path for r in fake.requests].count("/api/v3/queue/details") == 1
    assert [r.url.path for r in sonarr.requests].count("/api/v3/series") == 1  # one lookup per series


def test_signed_out_is_401(client):
    assert client.get("/api/requests").status_code == 401


def listed(db, *request_ids: int) -> None:
    dbmod.mark_listed(db, request_ids)
    db.commit()


def link_of(client) -> dict[int, tuple[str, str | None, str | None]]:
    r = client.get("/api/requests")
    assert r.status_code == 200, r.text
    return {i["id"]: (i["state"], i["play_url"], i["app_url"]) for i in r.json()}


def test_ready_requests_open_that_exact_title(client, db):
    uid = sign_in(client, db)
    movie, season = movie_row(db, uid, 3, state="ready"), season_row(db, uid, 1, state="ready")
    listed(db, movie, season)

    found = link_of(client)

    assert found[movie] == (
        "ready",
        f"{PUBLIC}/web/#/details?id=movie3",
        "swiftfin://server1/jf-ana/item/movie3",
    )
    assert found[season] == (
        "ready",
        f"{PUBLIC}/web/#/details?id=season200s1",
        "swiftfin://server1/jf-ana/item/season200s1",
    )


def test_requests_not_ready_have_no_link_and_ask_jellyfin_nothing(client, db, jellyfin):
    uid = sign_in(client, db)
    queued = movie_row(db, uid, 1)
    waiting = movie_row(db, uid, 3, state="ready")  # downloaded, Jellyfin does not list it yet

    found = link_of(client)

    assert found[queued] == ("queued", None, None)
    assert found[waiting] == ("waiting", None, None)
    assert jellyfin.requests == []


def test_ready_season_jellyfin_lists_only_as_a_series_links_to_the_series(client, db):
    uid = sign_in(client, db)
    rid = season_row(db, uid, 4, state="ready")
    listed(db, rid)

    assert link_of(client)[rid] == (
        "ready",
        f"{PUBLIC}/web/#/details?id=series200",
        "swiftfin://server1/jf-ana/item/series200",
    )


def test_jellyfin_unreachable_still_lists_requests_without_links(client, db, jellyfin):
    uid = sign_in(client, db)
    rid = movie_row(db, uid, 3, state="ready")
    listed(db, rid)
    jellyfin.down = True

    assert link_of(client)[rid] == ("ready", None, None)


def test_poster_only_for_titles_jellyfin_lists(client, db):
    uid = sign_in(client, db)
    ready = movie_row(db, uid, 3, state="ready")
    season = season_row(db, uid, 1, state="ready")
    listed(db, ready, season)
    waiting = movie_row(db, uid, 4, state="ready")  # downloaded, Jellyfin does not list it yet
    queued = movie_row(db, uid, 1)

    posters = {i["id"]: i["poster_url"] for i in client.get("/api/requests").json()}

    assert posters[ready] == "/api/img/jf/movie3/thumb"
    assert posters[season] == "/api/img/jf/season200s1/thumb"
    assert posters[waiting] is None
    assert posters[queued] is None


def test_a_request_says_what_was_set_aside_for_it(client, db):
    movie_row(db, sign_in(client, db), 2)
    assert client.get("/api/requests").json()[0]["estimate"] == GB
