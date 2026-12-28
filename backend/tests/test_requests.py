import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.estimate import get_arrs, get_estimator
from app.api.usage import get_tracker
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.estimate import Estimator
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app
from app.usage import Usage, UsageTracker
from tests.fake_arr import API_KEY, BASE_URL, FakeArr

GB = 1024**3
PROFILE = 4
ROOT = "/guest/movies"
NEW_TMDB = 841
EXISTING_TMDB = 438631
# The library the estimator learns from: the median movie in the guest profile is 5 GB.
LIBRARY = [
    {"id": 1, "title": "a", "tmdbId": EXISTING_TMDB, "qualityProfileId": PROFILE, "sizeOnDisk": 5 * GB},
    {"id": 2, "title": "b", "tmdbId": 2, "qualityProfileId": PROFILE, "sizeOnDisk": 5 * GB},
]
LOOKUP = {NEW_TMDB: {"title": "Dune", "tmdbId": NEW_TMDB, "year": 1984, "titleSlug": "dune-841"}}


@pytest.fixture
def radarr(fake_arr: FakeArr):
    fake = fake_arr  # one fake serves the Radarr and Sonarr paths
    tags = [{"id": 1, "label": "keep"}]

    def movies(request: httpx.Request) -> httpx.Response:
        tmdb = request.url.params.get("tmdbId")
        hits = LIBRARY if tmdb is None else [m for m in LIBRARY if str(m["tmdbId"]) == tmdb]
        return httpx.Response(200, json=hits)

    def lookup(request: httpx.Request) -> httpx.Response:
        hit = LOOKUP.get(int(request.url.params["tmdbId"]))
        return httpx.Response(200, json=hit) if hit else httpx.Response(404)

    def create_tag(request: httpx.Request) -> httpx.Response:
        tag = {"id": len(tags) + 1, "label": json.loads(request.content)["label"]}
        tags.append(tag)
        return httpx.Response(201, json=tag)

    def add(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(201, json={"id": 50, "title": body["title"], "tmdbId": body["tmdbId"]})

    fake.on_call("GET", "/movie", movies)
    fake.on_call("GET", "/movie/lookup/tmdb", lookup)
    fake.on_call("GET", "/tag", lambda _r: httpx.Response(200, json=tags))
    fake.on_call("POST", "/tag", create_tag)
    fake.on_call("POST", "/movie", add)
    fake.on("GET", "/series", [])
    fake.on("GET", "/rootfolder", [{"id": 1, "path": ROOT, "accessible": True}])
    fake.tags = tags
    return fake


@pytest.fixture
def usage():
    return UsageTracker()


@pytest.fixture
def client(db, radarr, usage, tmp_path, monkeypatch):
    drive = tmp_path / "guest"
    drive.mkdir()
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "guest_drive_path", drive)
    monkeypatch.setattr(settings, "radarr_guest_root_folder", ROOT)
    monkeypatch.setattr(settings, "radarr_quality_profile_id", PROFILE)

    async def arrs_override():
        async with (
            RadarrClient(BASE_URL, API_KEY, transport=radarr.transport) as r,
            SonarrClient(BASE_URL, API_KEY, transport=radarr.transport) as s,
        ):
            yield r, s

    est = Estimator()
    app.dependency_overrides[get_estimator] = lambda: est
    app.dependency_overrides[get_arrs] = arrs_override
    app.dependency_overrides[get_tracker] = lambda: usage
    c = TestClient(app, base_url="https://testserver")
    yield c
    app.dependency_overrides.clear()


def sign_in(client, db, jellyfin_id="jf-ana", budget=20 * GB) -> int:
    user = dbmod.upsert_user(db, jellyfin_id, jellyfin_id, "guest")
    db.execute("UPDATE users SET budget_bytes = ? WHERE id = ?", (budget, user["id"]))
    db.commit()
    client.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    return user["id"]


def set_usage(usage: UsageTracker, user_id: int, movies: int) -> None:
    usage._snapshot = {user_id: Usage(movies=movies)}


def adds(fake: FakeArr) -> list[dict]:
    return [
        json.loads(r.content) for r in fake.requests if r.method == "POST" and r.url.path.endswith("/movie")
    ]


def ledger(db) -> list[dict]:
    return [dict(r) for r in db.execute("SELECT * FROM requests ORDER BY id")]


def test_under_budget_adds_once_to_guest_root_with_guest_tag(client, db, radarr, usage):
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=10 * GB)

    r = client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB})

    assert r.status_code == 200, r.text
    assert r.json() == {"id": 1, "state": "added", "title": "Dune", "estimate": 5 * GB}
    [body] = adds(radarr)
    assert body["rootFolderPath"] == ROOT
    assert body["qualityProfileId"] == PROFILE
    assert body["addOptions"] == {"searchForMovie": True}
    tags = {t["id"]: t["label"] for t in radarr.tags}
    assert [tags[t] for t in body["tags"]] == [f"guest-{uid}"]
    assert dbmod.movie_owner(db, NEW_TMDB) == uid
    [row] = ledger(db)
    assert (row["user_id"], row["media_type"], row["tmdb_id"], row["title"]) == (
        uid,
        "movie",
        NEW_TMDB,
        "Dune",
    )
    assert (row["estimate_bytes"], row["state"]) == (5 * GB, "added")


def test_existing_guest_tag_is_reused(client, db, radarr, usage):
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=0)
    radarr.on("GET", "/tag", [{"id": 9, "label": f"guest-{uid}"}])

    assert client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB}).status_code == 200

    assert adds(radarr)[0]["tags"] == [9]
    assert not any(r.method == "POST" and r.url.path.endswith("/tag") for r in radarr.requests)


def test_over_budget_is_refused_and_nothing_added(client, db, radarr, usage):
    uid = sign_in(client, db, budget=20 * GB)
    set_usage(usage, uid, movies=16 * GB)  # 16 + 5 > 20

    r = client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB})

    assert r.status_code == 409
    assert "space" in r.json()["detail"]
    assert adds(radarr) == []
    assert dbmod.movie_owner(db, NEW_TMDB) is None
    [row] = ledger(db)
    assert (row["user_id"], row["tmdb_id"], row["state"]) == (uid, NEW_TMDB, "refused_over_budget")
    assert (row["title"], row["estimate_bytes"]) == ("Dune", 5 * GB)


def test_exactly_on_budget_is_allowed(client, db, radarr, usage):
    uid = sign_in(client, db, budget=20 * GB)
    set_usage(usage, uid, movies=15 * GB)

    assert client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB}).status_code == 200


def test_requests_on_their_way_count_against_the_budget(client, db, radarr, usage):
    uid = sign_in(client, db, budget=8 * GB)
    set_usage(usage, uid, movies=0)
    # A 5 GB request still downloading: nothing on disk yet, but 5 + 5 > 8.
    dbmod.record_request(
        db, user_id=uid, media_type="movie", tmdb_id=2, title="b", estimate_bytes=5 * GB, state="added"
    )
    db.commit()

    r = client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB})

    assert r.status_code == 409
    assert adds(radarr) == []


def test_drive_offline_is_refused_without_calling_radarr(client, db, radarr, usage, tmp_path, monkeypatch):
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=0)
    monkeypatch.setattr(settings, "guest_drive_path", tmp_path / "unplugged")

    r = client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB})

    assert r.status_code == 503
    assert "offline" in r.json()["detail"]
    assert radarr.requests == []
    [row] = ledger(db)
    assert (row["user_id"], row["tmdb_id"], row["state"]) == (uid, NEW_TMDB, "refused_offline")


def test_guest_folder_radarr_cannot_open_is_refused(client, db, radarr, usage, monkeypatch):
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=0)
    monkeypatch.setattr(settings, "guest_drive_path", None)  # no mount of our own
    radarr.on("GET", "/rootfolder", [{"id": 1, "path": ROOT, "accessible": False}])

    r = client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB})

    assert r.status_code == 503 and "offline" in r.json()["detail"]
    assert adds(radarr) == []
    assert ledger(db)[0]["state"] == "refused_offline"

    # Back again: the very next request works.
    radarr.on("GET", "/rootfolder", [{"id": 1, "path": ROOT, "accessible": True}])
    assert client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB}).status_code == 200


def test_another_folder_being_away_does_not_matter(client, db, radarr, usage):
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=0)
    radarr.on(
        "GET",
        "/rootfolder",
        [{"id": 1, "path": "/movies", "accessible": False}, {"id": 2, "path": ROOT, "accessible": True}],
    )
    assert client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB}).status_code == 200


def test_title_already_in_radarr_is_refused(client, db, radarr, usage):
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=0)

    r = client.post("/api/requests/movie", json={"tmdb_id": EXISTING_TMDB})

    assert r.status_code == 409
    assert "already" in r.json()["detail"]
    assert adds(radarr) == []
    assert ledger(db)[0]["state"] == "refused_exists"


def test_title_owned_by_another_guest_is_refused(client, db, radarr, usage):
    other = dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]
    rid = dbmod.record_request(
        db, user_id=other, media_type="movie", tmdb_id=NEW_TMDB, title="Dune", estimate_bytes=0, state="added"
    )
    dbmod.add_movie_owner(db, other, NEW_TMDB, rid)
    db.commit()
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=0)

    r = client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB})

    assert r.status_code == 409
    assert adds(radarr) == []
    assert dbmod.movie_owner(db, NEW_TMDB) == other


def test_second_request_for_same_movie_is_refused(client, db, radarr, usage):
    uid = sign_in(client, db, budget=100 * GB)
    set_usage(usage, uid, movies=0)

    assert client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB}).status_code == 200
    r = client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB})

    assert r.status_code == 409
    assert "your quarters" in r.json()["detail"]
    assert len(adds(radarr)) == 1


def test_radarr_failure_on_add_is_502_and_recorded(client, db, radarr, usage):
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=0)
    radarr.on("POST", "/movie", {"message": "boom"}, status=500)

    r = client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB})

    assert r.status_code == 502
    assert dbmod.movie_owner(db, NEW_TMDB) is None
    assert ledger(db)[0]["state"] == "failed"


def test_unknown_movie_is_404(client, db, usage):
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=0)

    assert client.post("/api/requests/movie", json={"tmdb_id": 999}).status_code == 404


def test_not_configured_is_503(client, db, radarr, monkeypatch):
    sign_in(client, db)
    monkeypatch.setattr(settings, "radarr_guest_root_folder", "")

    assert client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB}).status_code == 503
    assert radarr.requests == []


def test_needs_sign_in(client):
    assert client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB}).status_code == 401


# a request is reserved until its file is on disk, then counted from the file only.
OTHER_TMDB = 999


def refresh(usage: UsageTracker, db, fake: FakeArr) -> None:
    async def run():
        async with (
            RadarrClient(BASE_URL, API_KEY, transport=fake.transport) as r,
            SonarrClient(BASE_URL, API_KEY, transport=fake.transport) as s,
        ):
            await usage.refresh(db, r, s)

    asyncio.run(run())


def radarr_has(fake: FakeArr, movie: dict) -> None:
    """From now on the fake Radarr also lists `movie` (on top of LIBRARY)."""

    def movies(request: httpx.Request) -> httpx.Response:
        library = [*LIBRARY, movie]
        tmdb = request.url.params.get("tmdbId")
        return httpx.Response(200, json=[m for m in library if tmdb is None or str(m["tmdbId"]) == tmdb])

    fake.on_call("GET", "/movie", movies)


def used(usage: UsageTracker, db, user_id: int) -> int:
    on_disk = usage.get(user_id)
    return on_disk.movies + on_disk.tv + dbmod.reserved_bytes(db, user_id)


def test_imported_movie_counts_its_file_once(client, db, radarr, usage):
    uid = sign_in(client, db)
    set_usage(usage, uid, movies=0)
    assert client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB}).status_code == 200
    assert used(usage, db, uid) == 5 * GB  # the estimate, reserved

    imported = {"id": 50, "title": "Dune", "tmdbId": NEW_TMDB, "hasFile": True, "sizeOnDisk": 3 * GB}
    radarr_has(radarr, imported)
    refresh(usage, db, radarr)

    assert used(usage, db, uid) == 3 * GB  # the file only, not file + estimate
    assert ledger(db)[0]["state"] == "ready"


def test_movie_without_file_stays_reserved(client, db, radarr, usage, monkeypatch):
    other = {"title": "Other", "tmdbId": OTHER_TMDB, "titleSlug": "other"}
    monkeypatch.setitem(LOOKUP, OTHER_TMDB, other)
    uid = sign_in(client, db, budget=8 * GB)
    set_usage(usage, uid, movies=0)
    assert client.post("/api/requests/movie", json={"tmdb_id": NEW_TMDB}).status_code == 200

    # In Radarr and downloading: no file yet.
    radarr_has(radarr, {"id": 50, "title": "Dune", "tmdbId": NEW_TMDB, "hasFile": False, "sizeOnDisk": 0})
    refresh(usage, db, radarr)
    assert used(usage, db, uid) == 5 * GB
    assert ledger(db)[0]["state"] == "added"

    # 5 GB reserved + 5 GB estimate > 8 GB: the second request cannot squeeze in.
    r = client.post("/api/requests/movie", json={"tmdb_id": OTHER_TMDB})
    assert r.status_code == 409
    assert ledger(db)[-1]["state"] == "refused_over_budget"
