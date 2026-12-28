import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.admin import MainConfig
from app.api.admin import get_main_config
from app.api.estimate import get_arrs
from app.api.usage import get_tracker
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app
from app.usage import Usage, UsageTracker
from tests.fake_arr import API_KEY, BASE_URL, FakeArr

GB = 1024**3
ADMIN_JF = "jf-admin"
MAIN = MainConfig(
    radarr_root_folder="/media/movies",
    radarr_quality_profile_id=7,
    sonarr_root_folder="/media/tv",
    sonarr_quality_profile_id=8,
)
DUNE = {"title": "Dune", "tmdbId": 841, "year": 1984, "titleSlug": "dune-841"}
EXPANSE = {
    "title": "The Expanse",
    "tvdbId": 280619,
    "year": 2015,
    "titleSlug": "the-expanse",
    "seasons": [{"seasonNumber": 0}, {"seasonNumber": 1}, {"seasonNumber": 2}],
}


@pytest.fixture
def arr(fake_arr: FakeArr):
    fake = fake_arr  # one fake serves the Radarr and Sonarr paths
    fake.on("GET", "/movie", [])
    fake.on("GET", "/movie/lookup/tmdb", DUNE)
    fake.on_call("POST", "/movie", lambda r: httpx.Response(201, json={"id": 9, **json.loads(r.content)}))
    fake.on("GET", "/series", [])
    fake.on("GET", "/series/lookup", [EXPANSE])
    fake.on_call("POST", "/series", lambda r: httpx.Response(201, json={"id": 3, **json.loads(r.content)}))
    return fake


@pytest.fixture
def usage():
    return UsageTracker()


@pytest.fixture
def client(db, arr, usage, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "admin_user_ids", ADMIN_JF)

    async def arrs_override():
        async with (
            RadarrClient(BASE_URL, API_KEY, transport=arr.transport) as r,
            SonarrClient(BASE_URL, API_KEY, transport=arr.transport) as s,
        ):
            yield r, s

    app.dependency_overrides[get_arrs] = arrs_override
    app.dependency_overrides[get_tracker] = lambda: usage
    app.dependency_overrides[get_main_config] = lambda: MAIN
    c = TestClient(app, base_url="https://testserver")
    yield c
    app.dependency_overrides.clear()


def sign_in(client, db, jellyfin_id: str) -> int:
    role = "admin" if jellyfin_id == ADMIN_JF else "guest"
    uid = dbmod.upsert_user(db, jellyfin_id, jellyfin_id, role)["id"]
    client.cookies.set(SESSION_COOKIE, make_session(uid))
    return uid


def recommend(db, user_id: int, **kw) -> int:
    return dbmod.add_recommendation(db, user_id=user_id, **kw)["id"]


def posts(fake: FakeArr, path: str) -> list[dict]:
    return [json.loads(r.content) for r in fake.requests if r.method == "POST" and r.url.path.endswith(path)]


# Every admin endpoint, read from the OpenAPI schema so a new one is covered without editing this list.
ADMIN_ROUTES = [
    (method.upper(), path.replace("{user_id}", "1").replace("{rec_id}", "1"))
    for path, ops in app.openapi()["paths"].items()
    if path.startswith("/api/admin")
    for method in ops
]


def test_admin_routes_are_found():
    assert len(ADMIN_ROUTES) >= 5


@pytest.mark.parametrize(("method", "path"), ADMIN_ROUTES)
def test_every_admin_endpoint_is_403_for_guests_and_401_signed_out(client, db, arr, method, path):
    guest = sign_in(client, db, "jf-ana")
    recommend(db, guest, media_type="movie", title="Dune", tmdb_id=841)
    body = {"budget": 999 * GB}

    assert client.request(method, path, json=body).status_code == 403
    client.cookies.clear()
    assert client.request(method, path, json=body).status_code == 401

    assert arr.requests == []
    assert dbmod.get_user(db, guest)["budget_bytes"] == 0
    assert dbmod.get_recommendation(db, 1)["state"] == "pending"


def test_admin_sees_users_with_budget_and_usage(client, db, usage):
    guest = dbmod.upsert_user(db, "jf-ana", "Ana", "guest")["id"]
    dbmod.set_budget(db, guest, 20 * GB)
    db.commit()
    admin = sign_in(client, db, ADMIN_JF)
    usage._snapshot = {guest: Usage(movies=3 * GB, tv=GB)}

    r = client.get("/api/admin/users")

    assert r.status_code == 200, r.text
    got = {u["id"]: u for u in r.json()}
    assert got[guest] == {
        "id": guest,
        "name": "Ana",
        "role": "guest",
        "budget": 20 * GB,
        "movies": 3 * GB,
        "tv": GB,
        "reserved": 0,
        "open_flares": 0,
        "last_request_at": None,
        "space_request": None,
        "not_in_jellyfin": 0,
    }
    assert got[admin]["role"] == "admin"


def test_admin_sets_a_budget(client, db):
    guest = dbmod.upsert_user(db, "jf-ana", "Ana", "guest")["id"]
    sign_in(client, db, ADMIN_JF)

    assert client.put(f"/api/admin/users/{guest}/budget", json={"budget": 50 * GB}).status_code == 200
    assert dbmod.get_user(db, guest)["budget_bytes"] == 50 * GB
    assert client.put("/api/admin/users/999/budget", json={"budget": GB}).status_code == 404
    assert client.put(f"/api/admin/users/{guest}/budget", json={"budget": -1}).status_code == 422


def test_queue_lists_pending_recommendations_with_names(client, db):
    guest = dbmod.upsert_user(db, "jf-ana", "Ana", "guest")["id"]
    recommend(db, guest, media_type="movie", title="Dune", tmdb_id=841, note="big screen")
    done = recommend(db, guest, media_type="movie", title="Alien")
    dbmod.decide_recommendation(db, done, "declined")
    db.commit()
    sign_in(client, db, ADMIN_JF)

    pending = client.get("/api/admin/recommendations").json()
    everything = client.get("/api/admin/recommendations?state=all").json()

    assert [(r["title"], r["user_name"], r["note"]) for r in pending] == [("Dune", "Ana", "big screen")]
    assert [r["title"] for r in everything] == ["Dune", "Alien"]


def test_approving_a_movie_adds_it_to_the_main_root_folder_without_a_guest_tag(client, db, arr):
    guest = dbmod.upsert_user(db, "jf-ana", "Ana", "guest")["id"]
    rid = recommend(db, guest, media_type="movie", title="Dune", tmdb_id=841)
    sign_in(client, db, ADMIN_JF)

    r = client.post(f"/api/admin/recommendations/{rid}/approve")

    assert r.status_code == 200, r.text
    assert r.json()["state"] == "approved" and r.json()["decided_at"]
    [added] = posts(arr, "/movie")
    assert added["rootFolderPath"] == "/media/movies"
    assert added["qualityProfileId"] == 7
    assert added["tags"] == []
    assert added["addOptions"] == {"searchForMovie": True}
    assert posts(arr, "/tag") == []
    # A main-library title: no ownership, no ledger row, nothing against any budget.
    assert db.execute("SELECT COUNT(*) FROM ownership").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 0
    # A second tap does not add it again.
    assert client.post(f"/api/admin/recommendations/{rid}/approve").status_code == 409
    assert len(posts(arr, "/movie")) == 1


def test_approving_a_series_adds_it_to_the_main_root_folder_without_a_guest_tag(client, db, arr):
    guest = dbmod.upsert_user(db, "jf-ana", "Ana", "guest")["id"]
    rid = recommend(db, guest, media_type="series", title="The Expanse", tvdb_id=280619)
    sign_in(client, db, ADMIN_JF)

    r = client.post(f"/api/admin/recommendations/{rid}/approve")

    assert r.status_code == 200, r.text
    [added] = posts(arr, "/series")
    assert added["rootFolderPath"] == "/media/tv"
    assert added["qualityProfileId"] == 8
    assert added["tags"] == []
    assert added["seasons"] == [
        {"seasonNumber": 0, "monitored": False},
        {"seasonNumber": 1, "monitored": True},
        {"seasonNumber": 2, "monitored": True},
    ]
    assert posts(arr, "/tag") == []


def test_approving_a_title_already_on_the_server_adds_nothing(client, db, arr):
    arr.on("GET", "/movie", [{"id": 1, "title": "Dune", "tmdbId": 841, "path": "/guest/movies/Dune"}])
    guest = dbmod.upsert_user(db, "jf-ana", "Ana", "guest")["id"]
    rid = recommend(db, guest, media_type="movie", title="Dune", tmdb_id=841)
    sign_in(client, db, ADMIN_JF)

    r = client.post(f"/api/admin/recommendations/{rid}/approve")

    assert r.status_code == 409
    assert posts(arr, "/movie") == []
    assert dbmod.get_recommendation(db, rid)["state"] == "pending"


def test_approving_without_main_settings_is_refused(client, db, arr):
    app.dependency_overrides[get_main_config] = lambda: MainConfig("", 0, "", 0)
    guest = dbmod.upsert_user(db, "jf-ana", "Ana", "guest")["id"]
    rid = recommend(db, guest, media_type="movie", title="Dune", tmdb_id=841)
    sign_in(client, db, ADMIN_JF)

    assert client.post(f"/api/admin/recommendations/{rid}/approve").status_code == 503
    assert arr.requests == []


def test_approving_without_an_id_is_refused(client, db, arr):
    guest = dbmod.upsert_user(db, "jf-ana", "Ana", "guest")["id"]
    rid = recommend(db, guest, media_type="movie", title="Something")
    sign_in(client, db, ADMIN_JF)

    assert client.post(f"/api/admin/recommendations/{rid}/approve").status_code == 422
    assert arr.requests == []


def test_declining_calls_no_arr(client, db, arr):
    guest = dbmod.upsert_user(db, "jf-ana", "Ana", "guest")["id"]
    rid = recommend(db, guest, media_type="movie", title="Dune", tmdb_id=841)
    sign_in(client, db, ADMIN_JF)

    r = client.post(f"/api/admin/recommendations/{rid}/decline")

    assert r.status_code == 200 and r.json()["state"] == "declined"
    assert arr.requests == []
    assert client.post(f"/api/admin/recommendations/{rid}/approve").status_code == 409
    assert client.post("/api/admin/recommendations/999/decline").status_code == 404


# Flares on the Bridge: counts per user, one user's flares, and resolving one into their Log.


def _flare(db, user_id: int, title: str = "Dune (2021)", status: str = "open") -> int:
    row = dbmod.add_ticket(
        db,
        user_id=user_id,
        media_type="movie",
        jellyfin_item_id="abc",
        title=title,
        issue="missing_subtitles",
    )
    if status != "open":
        dbmod.set_ticket_status(db, row["id"], status)
        db.commit()
    return row["id"]


def test_users_list_counts_burning_flares_and_last_request(client, db):
    guest = sign_in(client, db, "jf-guest")
    _flare(db, guest)
    _flare(db, guest, status="needs_owner")
    _flare(db, guest, status="fixed")
    sign_in(client, db, ADMIN_JF)
    rows = {u["name"]: u for u in client.get("/api/admin/users").json()}
    assert rows["jf-guest"]["open_flares"] == 2
    assert rows["jf-guest"]["last_request_at"] is None
    assert rows[ADMIN_JF]["open_flares"] == 0


def test_users_list_counts_titles_jellyfin_has_not_listed_for_a_day(client, db):
    guest = sign_in(client, db, "jf-guest")
    old, fresh, listed = (
        dbmod.record_request(
            db, user_id=guest, media_type="movie", title="x", estimate_bytes=1, state="ready", tmdb_id=t
        )
        for t in (1, 2, 3)
    )
    db.execute(
        "UPDATE requests SET updated_at = '2026-01-01T00:00:00+00:00' WHERE id IN (?, ?)", (old, listed)
    )
    dbmod.mark_listed(db, [listed])
    db.commit()
    sign_in(client, db, ADMIN_JF)
    rows = {u["name"]: u for u in client.get("/api/admin/users").json()}
    assert rows["jf-guest"]["not_in_jellyfin"] == 1  # only `old`: `fresh` is under a day, `listed` is listed
    assert rows[ADMIN_JF]["not_in_jellyfin"] == 0


def test_admin_sees_one_users_flares_guests_get_403(client, db):
    guest = sign_in(client, db, "jf-guest")
    _flare(db, guest)
    assert client.get(f"/api/admin/users/{guest}/tickets").status_code == 403
    sign_in(client, db, ADMIN_JF)
    assert [t["title"] for t in client.get(f"/api/admin/users/{guest}/tickets").json()] == ["Dune (2021)"]
    assert client.get("/api/admin/users/999/tickets").status_code == 404


@pytest.mark.parametrize(
    ("verdict", "status", "title"),
    [("rescued", "fixed", "Fixed: Dune (2021)"), ("lost", "closed", "Could not be fixed: Dune (2021)")],
)
def test_resolving_a_flare_posts_the_verdict_to_the_users_log(client, db, fake_push, verdict, status, title):
    guest = sign_in(client, db, "jf-guest")
    tid = _flare(db, guest)
    sign_in(client, db, ADMIN_JF)
    r = client.post(
        f"/api/admin/tickets/{tid}/resolve", json={"verdict": verdict, "message": " Added English. "}
    )
    assert r.status_code == 200
    assert r.json()["status"] == status
    # Only the guest sees it, with the verdict as its kind.
    client.cookies.clear()
    sign_in(client, db, "jf-guest")
    log = client.get("/api/announcements").json()
    assert [(a["title"], a["body"], a["kind"], a["personal"]) for a in log] == [
        (title, "Missing subtitles\nAdded English.", verdict, True)
    ]
    # A resolved flare cannot be resolved twice.
    sign_in(client, db, ADMIN_JF)
    assert client.post(f"/api/admin/tickets/{tid}/resolve", json={"verdict": "rescued"}).status_code == 409


def test_resolve_needs_an_admin_and_a_real_ticket(client, db):
    guest = sign_in(client, db, "jf-guest")
    tid = _flare(db, guest)
    assert client.post(f"/api/admin/tickets/{tid}/resolve", json={"verdict": "rescued"}).status_code == 403
    sign_in(client, db, ADMIN_JF)
    assert client.post("/api/admin/tickets/999/resolve", json={"verdict": "rescued"}).status_code == 404
    assert client.post(f"/api/admin/tickets/{tid}/resolve", json={"verdict": "maybe"}).status_code == 422
