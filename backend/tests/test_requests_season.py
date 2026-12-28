import copy
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import requests as requests_mod
from app.api.estimate import get_arrs, get_estimator
from app.api.usage import get_tracker
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.estimate import Estimator
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app
from app.requests import is_under
from app.usage import Usage, UsageTracker
from tests.fake_arr import API_KEY, BASE_URL, FakeArr

GB = 1024**3
PROFILE = 6
ROOT = "/guest/tv"
MAIN_TVDB = 100
GUEST_TVDB = 200
NEW_TVDB = 300
GUEST_SERIES_ID = 2


def season(number: int, *, monitored: bool, files: int, total: int) -> dict:
    return {
        "seasonNumber": number,
        "monitored": monitored,
        "statistics": {"episodeFileCount": files, "totalEpisodeCount": total},
    }


# Sonarr's library. The median episode in the guest profile is 1 GB.
SERIES = [
    {
        "id": 1,
        "title": "Main Show",
        "tvdbId": MAIN_TVDB,
        "path": "/tv/Main Show",
        "rootFolderPath": "/tv",
        "qualityProfileId": PROFILE,
        "monitored": True,
        "tags": [],
        "seasons": [
            season(1, monitored=True, files=8, total=8),
            season(2, monitored=False, files=0, total=8),
        ],
        "statistics": {"episodeFileCount": 8, "sizeOnDisk": 8 * GB},
    },
    {
        "id": GUEST_SERIES_ID,
        "title": "Guest Show",
        "tvdbId": GUEST_TVDB,
        "path": "/guest/tv/Guest Show",
        "rootFolderPath": "/guest/tv/",
        "qualityProfileId": PROFILE,
        "monitored": True,
        "tags": [7],
        "seasons": [
            season(1, monitored=True, files=2, total=2),
            season(2, monitored=False, files=0, total=6),
            season(3, monitored=False, files=0, total=6),
        ],
        "statistics": {"episodeFileCount": 2, "sizeOnDisk": 2 * GB},
    },
]
LOOKUP = {
    "title": "New Show",
    "tvdbId": NEW_TVDB,
    "year": 2020,
    "titleSlug": "new-show",
    "seasons": [
        season(0, monitored=False, files=0, total=3),
        season(1, monitored=False, files=0, total=10),
        season(2, monitored=False, files=0, total=8),
    ],
}
# A show whose lookup, like Sonarr's real one, has no season statistics: its episode count is a
# guess (10) until it is added and Sonarr has refreshed it (22 episodes).
UNCOUNTED_TVDB = 310
UNCOUNTED_LOOKUP = {
    "title": "Long Show",
    "tvdbId": UNCOUNTED_TVDB,
    "year": 2021,
    "titleSlug": "long-show",
    "seasons": [{"seasonNumber": 1, "monitored": False}],
}
NEW_IDS = {NEW_TVDB: 50, UNCOUNTED_TVDB: 60}
REAL_COUNTS = {NEW_TVDB: {0: 3, 1: 10, 2: 8}, UNCOUNTED_TVDB: {1: 22}}


@pytest.fixture
def sonarr(fake_arr: FakeArr):
    fake = fake_arr
    library = copy.deepcopy(SERIES)
    tags = [{"id": 7, "label": "guest-99"}]

    def all_series(request: httpx.Request) -> httpx.Response:
        tvdb = request.url.params.get("tvdbId")
        hits = library if tvdb is None else [s for s in library if str(s["tvdbId"]) == tvdb]
        return httpx.Response(200, json=hits)

    def lookup(request: httpx.Request) -> httpx.Response:
        hits = {f"tvdb:{NEW_TVDB}": [LOOKUP], f"tvdb:{UNCOUNTED_TVDB}": [UNCOUNTED_LOOKUP]}
        return httpx.Response(200, json=hits.get(request.url.params["term"], []))

    def create_tag(request: httpx.Request) -> httpx.Response:
        tag = {"id": len(tags) + 10, "label": json.loads(request.content)["label"]}
        tags.append(tag)
        return httpx.Response(201, json=tag)

    def add(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        added = {**body, "id": NEW_IDS[body["tvdbId"]], "path": f"{ROOT}/{body['title']}"}
        fake.added[added["id"]] = added
        return httpx.Response(201, json=added)

    def added_series(request: httpx.Request) -> httpx.Response:
        # After its refresh Sonarr knows each season's real episode count (fake.counts_known).
        series = copy.deepcopy(fake.added[int(request.url.path.rsplit("/", 1)[1])])
        if fake.counts_known:
            for s in series["seasons"]:
                s["statistics"] = {"totalEpisodeCount": REAL_COUNTS[series["tvdbId"]][s["seasonNumber"]]}
        return httpx.Response(200, json=series)

    fake.added = {}
    fake.counts_known = True
    for series_id in NEW_IDS.values():
        fake.on_call("GET", f"/series/{series_id}", added_series)
        fake.on_call("DELETE", f"/series/{series_id}", lambda _r: httpx.Response(200))
    fake.on_call("GET", "/series", all_series)
    fake.on_call("GET", "/series/lookup", lookup)
    fake.on_call("GET", f"/series/{GUEST_SERIES_ID}", lambda _r: httpx.Response(200, json=library[1]))
    fake.on_call(
        "PUT", f"/series/{GUEST_SERIES_ID}", lambda r: httpx.Response(202, json=json.loads(r.content))
    )
    fake.on_call("POST", "/series", add)
    fake.on_call("POST", "/command", lambda r: httpx.Response(201, json={"id": 1, **json.loads(r.content)}))
    fake.on_call("GET", "/tag", lambda _r: httpx.Response(200, json=tags))
    fake.on_call("POST", "/tag", create_tag)
    fake.on("GET", "/movie", [])
    fake.on("GET", "/rootfolder", [{"id": 1, "path": ROOT + "/", "accessible": True}])
    fake.tags = tags
    return fake


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """Waits between episode-count reads, without the wait."""
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(requests_mod, "_sleep", sleep)
    return waits


@pytest.fixture
def usage():
    return UsageTracker()


@pytest.fixture
def client(db, sonarr, usage, tmp_path, monkeypatch):
    drive = tmp_path / "guest"
    drive.mkdir()
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "guest_drive_path", drive)
    monkeypatch.setattr(settings, "sonarr_guest_root_folder", ROOT)
    monkeypatch.setattr(settings, "sonarr_quality_profile_id", PROFILE)

    async def arrs_override():
        async with (
            RadarrClient(BASE_URL, API_KEY, transport=sonarr.transport) as r,
            SonarrClient(BASE_URL, API_KEY, transport=sonarr.transport) as s,
        ):
            yield r, s

    est = Estimator()
    app.dependency_overrides[get_estimator] = lambda: est
    app.dependency_overrides[get_arrs] = arrs_override
    app.dependency_overrides[get_tracker] = lambda: usage
    c = TestClient(app, base_url="https://testserver")
    yield c
    app.dependency_overrides.clear()


def sign_in(client, db, usage, jellyfin_id="jf-ana", budget=20 * GB, used=0) -> int:
    user = dbmod.upsert_user(db, jellyfin_id, jellyfin_id, "guest")
    db.execute("UPDATE users SET budget_bytes = ? WHERE id = ?", (budget, user["id"]))
    db.commit()
    client.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    usage._snapshot = {user["id"]: Usage(tv=used)}
    return user["id"]


def give_season(db, user_id: int, tvdb_id: int, number: int) -> None:
    rid = dbmod.record_request(
        db,
        user_id=user_id,
        media_type="season",
        tvdb_id=tvdb_id,
        season_number=number,
        title="x",
        estimate_bytes=0,
        state="added",
    )
    dbmod.add_season_owner(db, user_id, tvdb_id, number, rid)
    db.commit()


def other_guest(db) -> int:
    return dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]


def writes(fake: FakeArr) -> list[httpx.Request]:
    """Every request that changes Sonarr (tags aside) or starts a search."""
    return [
        r for r in fake.requests if r.method in ("POST", "PUT", "DELETE") and not r.url.path.endswith("/tag")
    ]


def ledger(db) -> list[dict]:
    return [dict(r) for r in db.execute("SELECT * FROM requests ORDER BY id")]


def post(client, tvdb_id: int, number: int):
    return client.post("/api/requests/season", json={"tvdb_id": tvdb_id, "season_number": number})


def test_new_series_is_added_with_only_that_season_monitored_and_searched(client, db, sonarr, usage):
    uid = sign_in(client, db, usage)

    r = post(client, NEW_TVDB, 2)

    assert r.status_code == 200, r.text
    assert r.json() == {"id": 1, "state": "added", "title": "New Show", "estimate": 8 * GB}
    [add, search] = writes(sonarr)
    assert (add.method, add.url.path) == ("POST", "/api/v3/series")
    body = json.loads(add.content)
    assert body["rootFolderPath"] == ROOT
    assert body["qualityProfileId"] == PROFILE
    assert {s["seasonNumber"]: s["monitored"] for s in body["seasons"]} == {0: False, 1: False, 2: True}
    assert body["addOptions"]["monitor"] == "unknown"
    # No search on add; the one search comes once the real estimate is known to fit.
    assert body["addOptions"]["searchForMissingEpisodes"] is False
    assert json.loads(search.content) == {"name": "SeasonSearch", "seriesId": 50, "seasonNumber": 2}
    tags = {t["id"]: t["label"] for t in sonarr.tags}
    assert [tags[t] for t in body["tags"]] == [f"guest-{uid}"]
    assert dbmod.season_owner(db, NEW_TVDB, 2) == uid
    assert dbmod.season_owner(db, NEW_TVDB, 1) is None
    [row] = ledger(db)
    assert (row["user_id"], row["media_type"], row["tvdb_id"], row["season_number"]) == (
        uid,
        "season",
        NEW_TVDB,
        2,
    )
    assert (row["title"], row["estimate_bytes"], row["state"]) == ("New Show", 8 * GB, "added")


def test_existing_guest_series_monitors_and_searches_just_that_season(client, db, sonarr, usage):
    ben = other_guest(db)
    give_season(db, ben, GUEST_TVDB, 1)
    uid = sign_in(client, db, usage)

    r = post(client, GUEST_TVDB, 2)

    assert r.status_code == 200, r.text
    assert r.json()["estimate"] == 6 * GB
    put, command = writes(sonarr)
    assert (put.method, put.url.path) == ("PUT", f"/api/v3/series/{GUEST_SERIES_ID}")
    assert "moveFiles" not in put.url.params
    sent = json.loads(put.content)
    # Ben's season 1 stays as it was; only season 2 is switched on, season 3 stays off.
    assert {s["seasonNumber"]: s["monitored"] for s in sent["seasons"]} == {1: True, 2: True, 3: False}
    assert sent["path"] == "/guest/tv/Guest Show"
    tags = {t["id"]: t["label"] for t in sonarr.tags}
    assert sorted(tags[t] for t in sent["tags"]) == sorted(["guest-99", f"guest-{uid}"])
    assert (command.method, command.url.path) == ("POST", "/api/v3/command")
    assert json.loads(command.content) == {
        "name": "SeasonSearch",
        "seriesId": GUEST_SERIES_ID,
        "seasonNumber": 2,
    }
    assert dbmod.season_owner(db, GUEST_TVDB, 2) == uid
    assert dbmod.season_owner(db, GUEST_TVDB, 1) == ben


def test_another_guests_season_is_refused(client, db, sonarr, usage):
    ben = other_guest(db)
    give_season(db, ben, GUEST_TVDB, 1)
    sign_in(client, db, usage)

    r = post(client, GUEST_TVDB, 1)

    assert r.status_code == 409
    assert "Another guest" in r.json()["detail"]
    assert writes(sonarr) == []
    assert dbmod.season_owner(db, GUEST_TVDB, 1) == ben


def test_unowned_season_with_files_in_guest_series_is_refused(client, db, sonarr, usage):
    sign_in(client, db, usage)  # season 1 has files but no owner in the app database

    r = post(client, GUEST_TVDB, 1)

    assert r.status_code == 409
    assert writes(sonarr) == []


@pytest.mark.parametrize("number", [1, 2])
def test_main_library_series_is_never_requestable(client, db, sonarr, usage, number):
    sign_in(client, db, usage)

    r = post(client, MAIN_TVDB, number)  # season 1 is on disk, season 2 is not

    assert r.status_code == 409
    assert "main library" in r.json()["detail"]
    assert writes(sonarr) == []
    assert not any(r.url.path.endswith("/tag") for r in sonarr.requests)
    assert dbmod.season_owner(db, MAIN_TVDB, number) is None
    [row] = ledger(db)
    assert (row["state"], row["title"]) == ("refused_exists", "Main Show")


def test_second_request_for_my_season_is_refused(client, db, sonarr, usage):
    sign_in(client, db, usage, budget=100 * GB)

    assert post(client, NEW_TVDB, 2).status_code == 200
    r = post(client, NEW_TVDB, 2)

    assert r.status_code == 409
    assert "your quarters" in r.json()["detail"]
    assert len(writes(sonarr)) == 2  # the first request's add and its search


def test_over_budget_is_refused_and_nothing_added(client, db, sonarr, usage):
    uid = sign_in(client, db, usage, budget=20 * GB, used=13 * GB)  # 13 + 8 > 20

    r = post(client, NEW_TVDB, 2)

    assert r.status_code == 409
    assert "space" in r.json()["detail"]
    assert writes(sonarr) == []
    [row] = ledger(db)
    assert (row["user_id"], row["state"], row["estimate_bytes"]) == (uid, "refused_over_budget", 8 * GB)


def test_season_reservation_counts_against_the_budget_until_imported(client, db, sonarr, usage):
    uid = sign_in(client, db, usage, budget=13 * GB)

    assert post(client, NEW_TVDB, 2).status_code == 200  # 8 GB reserved, nothing on disk yet
    r = post(client, GUEST_TVDB, 2)  # 8 + 6 > 13

    assert r.status_code == 409
    assert "space" in r.json()["detail"]
    assert len(writes(sonarr)) == 2  # the first request's add and its search
    assert dbmod.reserved_bytes(db, uid) == 8 * GB

    # Imported: its files count on disk now (here still 0), so the reservation ends. (A second
    # approved request is not sent here: each one sends its own search, and the fake allows one.)
    dbmod.mark_ready(db, seasons=[(NEW_TVDB, 2)])
    db.commit()

    assert dbmod.reserved_bytes(db, uid) == 0


def test_new_show_reserves_its_real_episode_count(client, db, sonarr, usage):
    uid = sign_in(client, db, usage, budget=30 * GB)  # the guess was 10 episodes; it has 22

    r = post(client, UNCOUNTED_TVDB, 1)

    assert r.status_code == 200, r.text
    assert r.json()["estimate"] == 22 * GB
    [row] = ledger(db)
    assert (row["estimate_bytes"], row["state"]) == (22 * GB, "added")
    assert dbmod.reserved_bytes(db, uid) == 22 * GB
    [add, search] = writes(sonarr)
    assert json.loads(add.content)["addOptions"]["searchForMissingEpisodes"] is False
    assert json.loads(search.content) == {"name": "SeasonSearch", "seriesId": 60, "seasonNumber": 1}


def test_new_show_whose_real_count_does_not_fit_is_refused_and_taken_back(client, db, sonarr, usage):
    uid = sign_in(client, db, usage, budget=20 * GB)  # the guessed 10 GB fit, the real 22 GB do not

    r = post(client, UNCOUNTED_TVDB, 1)

    assert r.status_code == 409
    assert "space" in r.json()["detail"]
    add, delete = writes(sonarr)  # nothing searched
    assert (add.method, delete.method, delete.url.path) == ("POST", "DELETE", "/api/v3/series/60")
    assert delete.url.params["deleteFiles"] == "false"
    assert dbmod.season_owner(db, UNCOUNTED_TVDB, 1) is None
    [row] = ledger(db)
    assert (row["user_id"], row["state"], row["estimate_bytes"]) == (uid, "refused_over_budget", 22 * GB)
    assert dbmod.reserved_bytes(db, uid) == 0


def test_new_show_with_no_room_for_one_episode_is_refused_before_adding(client, db, sonarr, usage):
    sign_in(client, db, usage, budget=20 * GB, used=19 * GB + 1)

    assert post(client, UNCOUNTED_TVDB, 1).status_code == 409
    assert writes(sonarr) == []


def test_count_sonarr_does_not_learn_in_time_is_taken_back(client, db, sonarr, usage, no_waiting):
    uid = sign_in(client, db, usage, budget=30 * GB)
    sonarr.counts_known = False

    r = post(client, UNCOUNTED_TVDB, 1)

    assert r.status_code == 503, r.text
    assert "try again" in r.json()["detail"]
    reads = [x for x in sonarr.requests if x.method == "GET" and x.url.path == "/api/v3/series/60"]
    assert len(reads) == requests_mod.EPISODE_COUNT_TRIES
    assert no_waiting == [requests_mod.EPISODE_COUNT_WAIT_SECONDS] * (requests_mod.EPISODE_COUNT_TRIES - 1)
    assert [(w.method, w.url.path) for w in writes(sonarr)] == [  # nothing searched
        ("POST", "/api/v3/series"),
        ("DELETE", "/api/v3/series/60"),
    ]
    assert dbmod.season_owner(db, UNCOUNTED_TVDB, 1) is None
    [row] = ledger(db)
    assert row["state"] == "failed"
    assert dbmod.reserved_bytes(db, uid) == 0


def test_guess_that_does_not_fit_is_taken_back_when_the_count_stays_unknown(client, db, sonarr, usage):
    sign_in(client, db, usage, budget=9 * GB)  # one episode fits, the guessed 10 do not
    sonarr.counts_known = False

    assert post(client, UNCOUNTED_TVDB, 1).status_code == 503
    assert [(w.method, w.url.path) for w in writes(sonarr)] == [
        ("POST", "/api/v3/series"),
        ("DELETE", "/api/v3/series/60"),
    ]
    assert ledger(db)[0]["state"] == "failed"


def test_one_failed_count_read_is_tried_again(client, db, sonarr, usage, no_waiting):
    uid = sign_in(client, db, usage, budget=30 * GB)
    good = sonarr.routes[("GET", "/api/v3/series/60")]
    calls = []

    def blip_then_good(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500, json={"message": "busy"}) if len(calls) == 1 else good(request)

    sonarr.on_call("GET", "/series/60", blip_then_good)

    r = post(client, UNCOUNTED_TVDB, 1)

    assert r.status_code == 200, r.text
    assert r.json()["estimate"] == 22 * GB
    assert len(calls) == 2
    assert [w.url.path for w in writes(sonarr)] == ["/api/v3/series", "/api/v3/command"]
    assert dbmod.reserved_bytes(db, uid) == 22 * GB


def test_exactly_on_budget_is_allowed(client, db, sonarr, usage):
    sign_in(client, db, usage, budget=20 * GB, used=12 * GB)

    assert post(client, NEW_TVDB, 2).status_code == 200


def test_drive_offline_is_refused_without_calling_sonarr(client, db, sonarr, usage, tmp_path, monkeypatch):
    sign_in(client, db, usage)
    monkeypatch.setattr(settings, "guest_drive_path", tmp_path / "unplugged")

    r = post(client, NEW_TVDB, 2)

    assert r.status_code == 503
    assert sonarr.requests == []
    assert ledger(db)[0]["state"] == "refused_offline"


@pytest.mark.parametrize(("tvdb_id", "number"), [(NEW_TVDB, 9), (999, 1), (GUEST_TVDB, 9)])
def test_unknown_series_or_season_is_404(client, db, sonarr, usage, tvdb_id, number):
    sign_in(client, db, usage)

    assert post(client, tvdb_id, number).status_code == 404
    assert writes(sonarr) == []


def test_specials_are_not_requestable(client, db, sonarr, usage):
    sign_in(client, db, usage)

    assert post(client, NEW_TVDB, 0).status_code == 422


def test_sonarr_failure_on_add_is_502_and_recorded(client, db, sonarr, usage):
    sign_in(client, db, usage)
    sonarr.on("POST", "/series", {"message": "boom"}, status=500)

    r = post(client, NEW_TVDB, 2)

    assert r.status_code == 502
    assert dbmod.season_owner(db, NEW_TVDB, 2) is None
    assert ledger(db)[0]["state"] == "failed"


def test_search_failure_after_monitor_keeps_the_season_owned(client, db, sonarr, usage):
    uid = sign_in(client, db, usage, budget=100 * GB)
    sonarr.on("POST", "/command", {"message": "boom"}, status=500)

    r = post(client, GUEST_TVDB, 2)

    # The monitor call went through, so the season is the guest's even though the search failed.
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "added"
    assert dbmod.season_owner(db, GUEST_TVDB, 2) == uid
    [row] = ledger(db)
    assert row["state"] == "added"

    # A retry is told the season is already theirs (not "already on the server") and sends nothing.
    r = post(client, GUEST_TVDB, 2)

    assert r.status_code == 409
    assert "your quarters" in r.json()["detail"]
    assert len([w for w in writes(sonarr) if w.url.path.endswith("/command")]) == 1


def test_not_configured_is_503(client, db, sonarr, usage, monkeypatch):
    sign_in(client, db, usage)
    monkeypatch.setattr(settings, "sonarr_guest_root_folder", "")

    assert post(client, NEW_TVDB, 2).status_code == 503
    assert sonarr.requests == []


def test_needs_sign_in(client):
    assert post(client, NEW_TVDB, 2).status_code == 401


def test_is_under_compares_whole_folder_names():
    assert is_under("/guest/tv/Show", "/guest/tv")
    assert is_under("/guest/tv/", "/guest/tv")
    assert not is_under("/guest/tvx/Show", "/guest/tv")
    assert not is_under("/tv/Show", "/guest/tv")
    assert not is_under("/tv/Show", "/")
    assert not is_under(None, "/guest/tv")


def test_is_under_normalises_dot_dot():
    assert not is_under("/guest/../movies/x", "/guest")
    assert not is_under("/guest/tv/../../tv/Show", "/guest/tv")
    assert is_under("/guest/tv/./Show", "/guest/tv/")
    assert is_under("/guest/tv/x/../Show", "/guest/tv")


def test_guest_folder_sonarr_cannot_open_is_refused(client, db, sonarr, usage, monkeypatch):
    sign_in(client, db, usage)
    monkeypatch.setattr(settings, "guest_drive_path", None)
    sonarr.on("GET", "/rootfolder", [{"id": 1, "path": ROOT, "accessible": False}])

    r = client.post("/api/requests/season", json={"tvdb_id": NEW_TVDB, "season_number": 1})

    assert r.status_code == 503 and "offline" in r.json()["detail"]
    assert all(req.method == "GET" for req in sonarr.requests)
    assert db.execute("SELECT state FROM requests").fetchone()["state"] == "refused_offline"
