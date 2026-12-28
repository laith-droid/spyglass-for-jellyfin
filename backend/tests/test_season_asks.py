"""Missing seasons of main-library shows: admins add them, guests ask, admins decide."""

import copy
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
from app.season_asks import MAX_WAITING_PER_USER
from app.usage import Usage, UsageTracker
from tests.fake_arr import API_KEY, BASE_URL, FakeArr

GB = 1024**3
PROFILE = 6
MAIN_PROFILE = 4
ROOT = "/guest/tv"
MAIN_TVDB = 100
GUEST_TVDB = 200
ADMIN_JF = "jf-admin"


def season(number: int, *, monitored: bool, files: int, total: int) -> dict:
    return {
        "seasonNumber": number,
        "monitored": monitored,
        "statistics": {"episodeFileCount": files, "totalEpisodeCount": total, "episodeCount": total},
    }


SERIES = [
    {
        "id": 1,
        "title": "Main Show",
        "tvdbId": MAIN_TVDB,
        "path": "/tv/Main Show",
        "rootFolderPath": "/tv",
        "qualityProfileId": MAIN_PROFILE,
        "monitored": True,
        "tags": [3],
        "seasons": [
            season(1, monitored=True, files=8, total=8),
            season(2, monitored=False, files=0, total=8),
            season(3, monitored=False, files=0, total=6),
        ],
        "statistics": {"episodeFileCount": 8, "sizeOnDisk": 8 * GB},
    },
    {
        "id": 2,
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
        ],
        "statistics": {"episodeFileCount": 2, "sizeOnDisk": 2 * GB},
    },
]


@pytest.fixture
def sonarr(fake_arr: FakeArr):
    fake = fake_arr
    library = copy.deepcopy(SERIES)
    fake.library = library
    fake.put_status = 202

    def all_series(request: httpx.Request) -> httpx.Response:
        tvdb = request.url.params.get("tvdbId")
        hits = library if tvdb is None else [s for s in library if str(s["tvdbId"]) == tvdb]
        return httpx.Response(200, json=hits)

    def put(request: httpx.Request) -> httpx.Response:
        if fake.put_status >= 400:
            return httpx.Response(fake.put_status, json={"message": "nope"})
        body = json.loads(request.content)
        library[0] = body
        return httpx.Response(202, json=body)

    fake.on_call("GET", "/series", all_series)
    fake.on_call("GET", "/series/1", lambda _r: httpx.Response(200, json=library[0]))
    fake.on_call("PUT", "/series/1", put)
    fake.on_call("POST", "/command", lambda r: httpx.Response(201, json={"id": 1, **json.loads(r.content)}))
    fake.on_call("GET", "/episodefile", lambda _r: httpx.Response(200, json=[]))
    fake.on("GET", "/movie", [])
    fake.on("GET", "/tag", [])
    fake.on("GET", "/rootfolder", [{"id": 1, "path": ROOT, "accessible": True}])
    return fake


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
    monkeypatch.setattr(settings, "radarr_guest_root_folder", "/guest/movies")
    monkeypatch.setattr(settings, "admin_user_ids", ADMIN_JF)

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


def user(db, jellyfin_id: str, budget: int = 20 * GB) -> int:
    row = dbmod.upsert_user(db, jellyfin_id, jellyfin_id, "guest")
    db.execute("UPDATE users SET budget_bytes = ? WHERE id = ?", (budget, row["id"]))
    db.commit()
    return row["id"]


def as_user(client, user_id: int) -> None:
    client.cookies.set(SESSION_COOKIE, make_session(user_id))


def writes(sonarr) -> list[str]:
    return [f"{r.method} {r.url.path}" for r in sonarr.requests if r.method != "GET"]


def searches(sonarr) -> list[dict]:
    return [json.loads(r.content) for r in sonarr.requests if r.url.path.endswith("/command")]


def ask(client, number: int = 2, note: str = "", tvdb_id: int = MAIN_TVDB):
    return client.post("/api/season-asks", json={"tvdb_id": tvdb_id, "season_number": number, "note": note})


def untouched_budgets(db) -> None:
    """Nothing owned, nothing reserved: no guest's budget or usage moves."""
    assert db.execute("SELECT COUNT(*) FROM ownership").fetchone()[0] == 0
    for row in dbmod.all_users(db):
        assert dbmod.reserved_bytes(db, row["id"]) == 0


def test_admin_adds_a_missing_season_with_one_update_and_one_search(client, db, sonarr):
    admin = user(db, ADMIN_JF)
    as_user(client, admin)
    res = client.post("/api/admin/main-seasons", json={"tvdb_id": MAIN_TVDB, "season_number": 2})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "approved" and res.json()["title"] == "Main Show"
    assert writes(sonarr) == ["PUT /api/v3/series/1", "POST /api/v3/command"]
    put = json.loads(next(r for r in sonarr.requests if r.method == "PUT").content)
    # Only that season turns monitored; folder, profile and tags stay, no guest tag.
    assert [s["monitored"] for s in put["seasons"]] == [True, True, False]
    assert put["path"] == "/tv/Main Show" and put["qualityProfileId"] == MAIN_PROFILE and put["tags"] == [3]
    assert searches(sonarr) == [{"name": "SeasonSearch", "seriesId": 1, "seasonNumber": 2}]
    untouched_budgets(db)
    # The admin is told when it is ready, like anyone who asked; never a reservation.
    [row] = db.execute("SELECT * FROM requests").fetchall()
    assert (row["state"], row["main"], row["user_id"]) == ("main_added", 1, admin)


def test_admin_add_works_while_the_guest_drive_is_offline(client, db, sonarr, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "guest_drive_path", tmp_path / "unplugged")
    as_user(client, user(db, ADMIN_JF))
    res = client.post("/api/admin/main-seasons", json={"tvdb_id": MAIN_TVDB, "season_number": 2})
    assert res.status_code == 200, res.text
    assert len(searches(sonarr)) == 1


def test_admin_add_refuses_guest_library_and_present_seasons(client, db, sonarr):
    as_user(client, user(db, ADMIN_JF))
    for tvdb, number in [(GUEST_TVDB, 2), (MAIN_TVDB, 1), (999, 1)]:
        res = client.post("/api/admin/main-seasons", json={"tvdb_id": tvdb, "season_number": number})
        assert res.status_code == 409, (tvdb, number)
    res = client.post("/api/admin/main-seasons", json={"tvdb_id": MAIN_TVDB, "season_number": 9})
    assert res.status_code == 404
    assert writes(sonarr) == []


def test_guest_ask_sends_nothing_and_shows_as_asked(client, db, sonarr, fake_push):
    admin = user(db, ADMIN_JF)
    dbmod.save_push_subscription(db, admin, "https://push.example/admin", "k", "a")
    ana = user(db, "jf-ana", budget=0)  # an ask does not need any space
    as_user(client, ana)
    res = ask(client, note="  Please, the finale is in this one  ")
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "waiting" and body["estimate"] > 0
    assert writes(sonarr) == []
    untouched_budgets(db)
    assert db.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 0
    # Asking again is the same ask, and admins hear about a new one once.
    assert ask(client).json()["id"] == body["id"]
    [entry] = dbmod.announcements_for(db, admin)
    assert "Main Show, season 2" in entry["title"]
    assert fake_push.endpoints() == ["https://push.example/admin"]
    # The note is stored as given (trimmed), plain data.
    [asker] = dbmod.askers(db, body["id"])
    assert asker["note"] == "Please, the finale is in this one"


def test_a_second_guest_joins_the_waiting_ask(client, db, sonarr):
    admin = user(db, ADMIN_JF)
    ana, ben = user(db, "jf-ana"), user(db, "jf-ben")
    as_user(client, ana)
    first = ask(client).json()
    as_user(client, ben)
    second = ask(client, note="me too").json()
    assert second["id"] == first["id"]
    assert [a["user_id"] for a in dbmod.askers(db, first["id"])] == [ana, ben]
    assert len(dbmod.waiting_asks(db)) == 1
    # Admins were told once, for the new ask only.
    assert len(dbmod.announcements_for(db, admin)) == 1
    # The Bridge lists it with both people and their notes.
    as_user(client, admin)
    [listed] = client.get("/api/admin/season-asks").json()
    assert [(p["name"], p["note"]) for p in listed["askers"]] == [("jf-ana", ""), ("jf-ben", "me too")]
    assert listed["title"] == "Main Show" and listed["season_number"] == 2 and listed["estimate"] > 0


def test_search_shows_the_season_as_asked_for_the_asker_only(client, db, sonarr, monkeypatch):
    from app.api import search as search_api

    seen = {}

    async def fake_search(term, **kwargs):
        seen.update(kwargs)
        from app.search import SearchResults

        return SearchResults(hits=[])

    monkeypatch.setattr(search_api, "search", fake_search)
    app.dependency_overrides[search_api.get_jellyfin] = lambda: None
    ana, ben = user(db, "jf-ana"), user(db, "jf-ben")
    as_user(client, ana)
    ask(client)
    client.get("/api/search", params={"q": "main"})
    assert seen["asked"] == frozenset({(MAIN_TVDB, 2)})
    as_user(client, ben)
    client.get("/api/search", params={"q": "main"})
    assert seen["asked"] == frozenset()


def test_guests_cannot_add_approve_decline_or_list(client, db, sonarr):
    as_user(client, user(db, "jf-ana"))
    ask_id = ask(client).json()["id"]
    assert (
        client.post("/api/admin/main-seasons", json={"tvdb_id": MAIN_TVDB, "season_number": 2}).status_code
        == 403
    )
    assert client.post(f"/api/admin/season-asks/{ask_id}/approve").status_code == 403
    assert client.post(f"/api/admin/season-asks/{ask_id}/decline", json={}).status_code == 403
    assert client.get("/api/admin/season-asks").status_code == 403
    assert writes(sonarr) == []
    assert dbmod.get_ask(db, ask_id)["status"] == "waiting"


def test_approve_twice_searches_once_and_tells_everyone(client, db, sonarr, fake_push):
    admin = user(db, ADMIN_JF)
    ana, ben = user(db, "jf-ana"), user(db, "jf-ben")
    for uid in (ana, ben):
        dbmod.save_push_subscription(db, uid, f"https://push.example/{uid}", "k", "a")
        as_user(client, uid)
        ask_id = ask(client).json()["id"]
    as_user(client, admin)
    first = client.post(f"/api/admin/season-asks/{ask_id}/approve")
    again = client.post(f"/api/admin/season-asks/{ask_id}/approve")
    assert first.status_code == again.status_code == 200, first.text
    assert first.json()["status"] == "approved"
    assert writes(sonarr) == ["PUT /api/v3/series/1", "POST /api/v3/command"]
    for uid in (ana, ben):
        [entry] = dbmod.announcements_for(db, uid)
        assert entry["title"] == "Main Show, season 2 is on its way"
    assert sorted(fake_push.endpoints()) == [f"https://push.example/{u}" for u in sorted((ana, ben))]
    untouched_budgets(db)
    rows = db.execute("SELECT user_id, state, main FROM requests ORDER BY user_id").fetchall()
    assert [tuple(r) for r in rows] == [(ana, "main_added", 1), (ben, "main_added", 1)]
    # No longer waiting, and the guest sees nothing new in their quarters or request list.
    assert client.get("/api/admin/season-asks").json() == []
    as_user(client, ana)
    assert client.get("/api/requests").json() == []
    assert client.get("/api/locker").json() == []


def test_decline_twice_tells_everyone_once_and_sends_nothing(client, db, sonarr):
    admin = user(db, ADMIN_JF)
    ana = user(db, "jf-ana")
    as_user(client, ana)
    ask_id = ask(client).json()["id"]
    as_user(client, admin)
    for _ in range(2):
        res = client.post(f"/api/admin/season-asks/{ask_id}/decline", json={"message": " Not this year. "})
        assert res.status_code == 200 and res.json()["status"] == "declined"
    [entry] = dbmod.announcements_for(db, ana)
    assert entry["title"] == "No to Main Show, season 2 for now" and entry["body"] == "Not this year."
    assert writes(sonarr) == []
    # Declined cannot be approved afterwards; the season can be asked for again.
    assert client.post(f"/api/admin/season-asks/{ask_id}/approve").status_code == 409
    as_user(client, ana)
    assert ask(client).json()["id"] != ask_id


def test_sonarr_failure_keeps_the_ask_waiting_with_the_reason(client, db, sonarr):
    admin = user(db, ADMIN_JF)
    as_user(client, user(db, "jf-ana"))
    ask_id = ask(client).json()["id"]
    as_user(client, admin)
    sonarr.put_status = 500
    res = client.post(f"/api/admin/season-asks/{ask_id}/approve")
    assert res.status_code == 502
    assert searches(sonarr) == []
    [listed] = client.get("/api/admin/season-asks").json()
    assert listed["status"] == "waiting" and "Sonarr" in listed["error"]
    # Once Sonarr is back the same ask goes through and the error is cleared.
    sonarr.put_status = 202
    res = client.post(f"/api/admin/season-asks/{ask_id}/approve")
    assert res.status_code == 200 and res.json()["error"] == ""
    assert len(searches(sonarr)) == 1


def test_approve_checks_again_that_the_season_is_still_missing(client, db, sonarr):
    admin = user(db, ADMIN_JF)
    as_user(client, user(db, "jf-ana"))
    ask_id = ask(client).json()["id"]
    sonarr.library[0]["seasons"][1]["monitored"] = True  # someone added it in Sonarr meanwhile
    as_user(client, admin)
    res = client.post(f"/api/admin/season-asks/{ask_id}/approve")
    assert res.status_code == 409
    assert writes(sonarr) == []
    assert dbmod.get_ask(db, ask_id)["status"] == "waiting"
    assert dbmod.get_ask(db, ask_id)["error"] == "This season is already on the server."


def test_approve_checks_again_that_the_show_is_still_in_the_main_library(client, db, sonarr):
    admin = user(db, ADMIN_JF)
    as_user(client, user(db, "jf-ana"))
    ask_id = ask(client).json()["id"]
    sonarr.library[0]["path"] = "/guest/tv/Main Show"
    as_user(client, admin)
    assert client.post(f"/api/admin/season-asks/{ask_id}/approve").status_code == 409
    assert writes(sonarr) == []


def test_admin_add_answers_the_guests_who_asked(client, db, sonarr):
    admin = user(db, ADMIN_JF)
    ana = user(db, "jf-ana")
    as_user(client, ana)
    ask_id = ask(client).json()["id"]
    as_user(client, admin)
    res = client.post("/api/admin/main-seasons", json={"tvdb_id": MAIN_TVDB, "season_number": 2})
    assert res.json()["id"] == ask_id and res.json()["status"] == "approved"
    assert [e["title"] for e in dbmod.announcements_for(db, ana)] == ["Main Show, season 2 is on its way"]


def test_guests_can_only_ask_for_missing_main_library_seasons(client, db, sonarr):
    as_user(client, user(db, "jf-ana"))
    assert ask(client, tvdb_id=GUEST_TVDB).status_code == 409  # guest library: request it instead
    assert ask(client, 1).status_code == 409  # already on the server
    assert ask(client, 9).status_code == 404
    assert ask(client, 0).status_code == 422  # specials
    assert writes(sonarr) == []


def test_waiting_asks_per_guest_are_capped(client, db, sonarr):
    as_user(client, user(db, "jf-ana"))
    seasons = [season(n, monitored=False, files=0, total=6) for n in range(2, MAX_WAITING_PER_USER + 3)]
    sonarr.library[0]["seasons"] = [sonarr.library[0]["seasons"][0], *seasons]
    for n in range(2, MAX_WAITING_PER_USER + 2):
        assert ask(client, n).status_code == 201
    res = ask(client, MAX_WAITING_PER_USER + 2)
    assert res.status_code == 429
    # Asking again for one already waiting is still fine.
    assert ask(client, 2).status_code == 201


def test_guest_season_requests_behave_as_before(client, db, sonarr, usage):
    ana = user(db, "jf-ana")
    as_user(client, ana)
    usage._snapshot = {ana: Usage()}
    res = client.post("/api/requests/season", json={"tvdb_id": MAIN_TVDB, "season_number": 2})
    assert res.status_code == 409 and "main library" in res.json()["detail"]
    assert writes(sonarr) == []


def test_a_guest_cannot_remove_an_approved_main_season(client, db, sonarr):
    admin = user(db, ADMIN_JF)
    ana = user(db, "jf-ana")
    as_user(client, ana)
    ask_id = ask(client).json()["id"]
    as_user(client, admin)
    client.post(f"/api/admin/season-asks/{ask_id}/approve")
    as_user(client, ana)
    # It has no owner, so there is no locker item to point at; every id is refused.
    request_id = db.execute("SELECT id FROM requests").fetchone()[0]
    for item in (request_id, ask_id, 1):
        assert client.delete(f"/api/locker/{item}").status_code == 404
    assert [w for w in writes(sonarr) if w.startswith("DELETE")] == []


@pytest.mark.anyio
async def test_ready_is_tracked_without_counting_as_anyones_usage(db, sonarr, usage):
    ana = user(db, "jf-ana")
    ask_id = dbmod.add_ask(db, tvdb_id=MAIN_TVDB, season_number=2, title="Main Show", estimate_bytes=GB)
    dbmod.join_ask(db, ask_id, ana)
    dbmod.record_request(
        db,
        user_id=ana,
        media_type="season",
        tvdb_id=MAIN_TVDB,
        season_number=2,
        title="Main Show",
        estimate_bytes=GB,
        state="main_added",
        main=True,
    )
    db.commit()
    async with (
        RadarrClient(BASE_URL, API_KEY, transport=sonarr.transport) as r,
        SonarrClient(BASE_URL, API_KEY, transport=sonarr.transport) as s,
    ):
        await usage.refresh(db, r, s)
        assert db.execute("SELECT state FROM requests").fetchone()[0] == "main_added"
        sonarr.library[0]["seasons"][1] = season(2, monitored=True, files=8, total=8)
        await usage.refresh(db, r, s)
    assert db.execute("SELECT state FROM requests").fetchone()[0] == "ready"
    assert usage.get(ana).tv == 0
    assert dbmod.reserved_bytes(db, ana) == 0
    # Ready, waiting for Jellyfin to list it (app.arrival then tells Ana).
    assert [r["id"] for r in dbmod.unlisted_requests(db)] == [1]


def test_upgrade_keeps_existing_data(tmp_path):
    path = tmp_path / "old.sqlite3"
    conn = dbmod.connect(path)
    dbmod.schema_version(conn)
    for number, sql in enumerate(dbmod.MIGRATIONS[:9], start=1):
        conn.executescript(f"BEGIN;\n{sql}\nINSERT INTO schema_version (version) VALUES ({number});\nCOMMIT;")
    uid = dbmod.upsert_user(conn, "jf-ana", "Ana", "guest")["id"]
    conn.execute(
        "INSERT INTO requests (user_id, media_type, tvdb_id, season_number, title, state, created_at,"
        " updated_at) VALUES (?, 'season', 5, 1, 'Old', 'added', 'x', 'x')",
        (uid,),
    )
    conn.commit()
    assert dbmod.migrate(conn) == len(dbmod.MIGRATIONS)
    row = conn.execute("SELECT * FROM requests").fetchone()
    assert (row["title"], row["state"], row["main"]) == ("Old", "added", 0)
    assert dbmod.waiting_asks(conn) == []
    conn.close()


LINK = f"#/spyglass/series/{MAIN_TVDB}"


@pytest.mark.parametrize("decision", ["approve", "decline", "admin add"])
def test_every_season_ask_notice_links_to_the_title_page(client, db, sonarr, fake_push, decision):
    admin, ana = user(db, ADMIN_JF), user(db, "jf-ana")
    for uid in (admin, ana):
        dbmod.save_push_subscription(db, uid, f"https://push.example/{uid}", "k", "a")
    as_user(client, ana)
    ask_id = ask(client).json()["id"]
    as_user(client, admin)
    if decision == "admin add":
        body = {"tvdb_id": MAIN_TVDB, "season_number": 2}
        res = client.post("/api/admin/main-seasons", json=body)
    else:
        res = client.post(f"/api/admin/season-asks/{ask_id}/{decision}", json={})
    assert res.is_success, res.text
    # The admin heard about the ask, Ana about the answer.
    for uid in (admin, ana):
        as_user(client, uid)
        [entry] = client.get("/api/announcements").json()
        assert entry["link"] == LINK
    assert [payload["url"] for _, payload in fake_push.sent] == [f"/{LINK}"] * 2


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "https://example.com/",
        "#/log",
        "#/spyglass",
        "#/spyglass/book/1",
        "#/spyglass/series/0",
        "#/spyglass/series/99999999999",
        "#/spyglass/series/1\n",
        "#/spyglass/series/1/x",
    ],
)
def test_a_bad_link_is_stored_as_null(db, bad):
    ana = user(db, "jf-ana")
    dbmod.add_announcement(db, "Hello", user_id=ana, link=bad)
    [entry] = dbmod.announcements_for(db, ana)
    assert entry["link"] is None


def test_old_announcements_survive_the_upgrade_without_a_link(tmp_path):
    conn = dbmod.connect(tmp_path / "old.sqlite3")
    dbmod.schema_version(conn)
    old = next(i for i, sql in enumerate(dbmod.MIGRATIONS) if "ADD COLUMN link" in sql)
    for number, sql in enumerate(dbmod.MIGRATIONS[:old], start=1):
        conn.executescript(f"BEGIN;\n{sql}\nINSERT INTO schema_version (version) VALUES ({number});\nCOMMIT;")
    uid = dbmod.upsert_user(conn, "jf-ana", "Ana", "guest")["id"]
    conn.execute("INSERT INTO announcements (title, body, created_at) VALUES ('Old', '', 'x')")
    conn.commit()
    assert dbmod.migrate(conn) == len(dbmod.MIGRATIONS)
    [entry] = dbmod.announcements_for(conn, uid)
    assert (entry["title"], entry["link"]) == ("Old", None)
    conn.close()
