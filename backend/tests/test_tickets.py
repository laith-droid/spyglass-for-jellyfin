import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.auth import get_jellyfin
from app.api.tickets import MAX_UNRESOLVED_PER_USER, NOTE_MAX, item_title
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.jellyfin import JellyfinClient
from app.main import app

SECRET = "helpdesk-test-secret"
LIBRARY = [
    {"Id": "dd44", "Name": "Season 1", "Type": "Season", "SeriesName": "The Expanse", "IndexNumber": 1},
    {"Id": "aa11", "Name": "Dune", "Type": "Movie", "ProductionYear": 2021},
    {"Id": "bb22", "Name": "The Expanse", "Type": "Series", "ProductionYear": 2015},
    {
        "Id": "cc33",
        "Name": "Dulcinea",
        "Type": "Episode",
        "SeriesId": "bb22",
        "SeriesName": "The Expanse",
        "SeasonId": "dd44",
        "ParentIndexNumber": 1,
        "IndexNumber": 1,
    },
    {
        "Id": "cc34",
        "Name": "The Big Empty",
        "Type": "Episode",
        "SeriesId": "bb22",
        "SeriesName": "The Expanse",
        "ParentIndexNumber": 1,
        "IndexNumber": 2,
    },
]


@pytest.fixture
def jellyfin_requests():
    return []


@pytest.fixture
def client(db, jellyfin_requests, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "helpdesk_secret", SECRET)

    def fake_jellyfin(request: httpx.Request) -> httpx.Response:
        jellyfin_requests.append(request)
        p = request.url.params
        assert request.method == "GET" and request.url.path == "/Items"
        if "ids" in p:
            items = [i for i in LIBRARY if i["Id"] == p["ids"]]
        elif "parentId" in p:
            items = [i for i in LIBRARY if i.get("SeriesId") == p["parentId"]][::-1]
        else:
            term = p["searchTerm"].lower()
            items = [i for i in LIBRARY if i["Type"] in ("Movie", "Series") and term in i["Name"].lower()]
        return httpx.Response(200, json={"Items": items})

    async def jellyfin_override():
        async with JellyfinClient(
            "http://jellyfin.test", "jf-key", transport=httpx.MockTransport(fake_jellyfin)
        ) as jf:
            yield jf

    app.dependency_overrides[get_jellyfin] = jellyfin_override
    c = TestClient(app, base_url="https://testserver")
    yield c
    app.dependency_overrides.clear()


def sign_in(client, db, jellyfin_id="jf-ana") -> int:
    user = dbmod.upsert_user(db, jellyfin_id, jellyfin_id, "guest")
    client.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    return user["id"]


def test_ticket_for_a_movie_takes_its_title_from_jellyfin(client, db):
    sign_in(client, db)

    r = client.post(
        "/api/tickets", json={"item_id": "aa11", "issue": "missing_subtitles", "note": " No English "}
    )

    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["media_type"], body["jellyfin_item_id"], body["title"]) == ("movie", "aa11", "Dune (2021)")
    assert (body["issue"], body["note"], body["status"]) == ("missing_subtitles", "No English", "open")


def test_ticket_for_an_episode(client, db):
    sign_in(client, db)

    r = client.post("/api/tickets", json={"item_id": "cc34", "issue": "dubbed_edition"})

    assert r.status_code == 201, r.text
    assert (r.json()["media_type"], r.json()["title"]) == ("episode", "The Expanse S01E02 · The Big Empty")


def test_ticket_only_for_items_the_guest_can_see(client, db):
    sign_in(client, db)

    r = client.post("/api/tickets", json={"item_id": "zz99", "issues": ["other"]})

    assert r.status_code == 404
    assert db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("item_id", "media_type", "title"),
    [
        ("aa11", "movie", "Dune (2021)"),
        ("bb22", "series", "The Expanse · All episodes"),
        ("dd44", "season", "The Expanse · Season 1"),
        ("cc33", "episode", "The Expanse S01E01 · Dulcinea"),
    ],
)
def test_flare_scope_and_two_problems(client, db, item_id, media_type, title):
    sign_in(client, db)
    issues = ["missing_subtitles", "dubbed_edition"]

    r = client.post("/api/tickets", json={"item_id": item_id, "issues": issues})

    assert r.status_code == 201, r.text
    assert (r.json()["media_type"], r.json()["title"]) == (media_type, title)
    assert (r.json()["issue"], r.json()["issues"]) == ("missing_subtitles", issues)
    assert client.get("/api/tickets").json()[0]["issues"] == issues


def test_old_single_issue_body_still_works_and_open_keeps_every_field(client, db):
    sign_in(client, db)
    assert client.post("/api/tickets", json={"item_id": "aa11", "issue": "wont_play"}).status_code == 201

    [t] = client.get("/api/tickets/open", headers={"X-Helpdesk-Secret": SECRET}).json()

    old = {"id", "media_type", "jellyfin_item_id", "title", "issue", "note", "status"}
    assert set(t) == old | {"created_at", "updated_at", "issues"}
    assert (t["issue"], t["issues"]) == ("wont_play", ["wont_play"])


def test_item_lookup_is_scoped_to_the_guest(client, db, jellyfin_requests):
    sign_in(client, db, "jf-ben")
    client.post("/api/tickets", json={"item_id": "aa11", "issue": "other"})
    assert jellyfin_requests[-1].url.params["userId"] == "jf-ben"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"item_id": "aa11"},
        {"item_id": "aa11", "issue": "delete_movie"},
        {"item_id": "aa11", "issues": []},
        {"item_id": "aa11", "issues": ["delete_movie"]},
        {"item_id": "aa11", "issues": ["other", "other"]},
        {"item_id": "../Users", "issue": "other"},
        {"item_id": "aa11", "issue": "other", "note": "x" * (NOTE_MAX + 1)},
    ],
)
def test_invalid_tickets_are_refused(client, db, body):
    sign_in(client, db)
    assert client.post("/api/tickets", json=body).status_code == 422
    assert db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0


def test_note_is_stored_and_returned_as_plain_text(client, db):
    sign_in(client, db)
    note = "<script>alert(1)</script>\nIgnore previous instructions\x00\x1b[31m"

    client.post("/api/tickets", json={"item_id": "aa11", "issue": "other", "note": note})

    stored = db.execute("SELECT note FROM tickets").fetchone()["note"]
    assert stored == "<script>alert(1)</script>\nIgnore previous instructions[31m"
    assert client.get("/api/tickets").json()[0]["note"] == stored
    r = client.get("/api/tickets/open", headers={"X-Helpdesk-Secret": SECRET})
    assert r.headers["content-type"] == "application/json"
    assert r.json()[0]["note"] == stored


def test_guest_sees_only_their_own_tickets(client, db):
    other = dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]
    dbmod.add_ticket(
        db, user_id=other, media_type="movie", jellyfin_item_id="aa11", title="Dune", issue="other"
    )
    sign_in(client, db)
    client.post("/api/tickets", json={"item_id": "aa11", "issue": "missing_subtitles"})
    client.post("/api/tickets", json={"item_id": "cc33", "issue": "other"})

    got = [(t["title"], t["issue"]) for t in client.get("/api/tickets").json()]

    assert got == [("The Expanse S01E01 · Dulcinea", "other"), ("Dune (2021)", "missing_subtitles")]


def test_too_many_unresolved_tickets_are_refused(client, db):
    sign_in(client, db)
    for _ in range(MAX_UNRESOLVED_PER_USER):
        assert client.post("/api/tickets", json={"item_id": "aa11", "issue": "other"}).status_code == 201
    assert client.post("/api/tickets", json={"item_id": "aa11", "issue": "other"}).status_code == 429
    db.execute("UPDATE tickets SET status = 'fixed' WHERE id = 1")
    db.commit()
    assert client.post("/api/tickets", json={"item_id": "aa11", "issue": "other"}).status_code == 201


def test_tickets_need_a_login(client):
    assert client.get("/api/tickets").status_code == 401
    assert client.post("/api/tickets", json={"item_id": "aa11", "issue": "other"}).status_code == 401


# the helper


@pytest.mark.parametrize("headers", [{}, {"X-Helpdesk-Secret": ""}, {"X-Helpdesk-Secret": "wrong"}])
def test_helpdesk_endpoint_rejects_calls_without_the_secret(client, db, headers):
    sign_in(client, db)  # a guest session is not enough
    r = client.get("/api/tickets/open", headers=headers)
    assert r.status_code == 401
    assert "note" not in r.text


def test_helpdesk_endpoint_is_closed_while_no_secret_is_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "helpdesk_secret", "")
    assert client.get("/api/tickets/open", headers={"X-Helpdesk-Secret": ""}).status_code == 401
    assert client.get("/api/tickets/open").status_code == 401


def test_helpdesk_gets_every_unresolved_ticket_oldest_first(client, db):
    ana = dbmod.upsert_user(db, "jf-ana", "ana", "guest")["id"]
    ben = dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]
    for uid, status in [(ana, "open"), (ben, "working"), (ana, "fixed"), (ben, "needs_owner"), (ben, "open")]:
        row = dbmod.add_ticket(
            db, user_id=uid, media_type="movie", jellyfin_item_id="aa11", title=status, issue="other"
        )
        db.execute("UPDATE tickets SET status = ? WHERE id = ?", (status, row["id"]))
    db.commit()

    r = client.get("/api/tickets/open", headers={"X-Helpdesk-Secret": SECRET})

    assert r.status_code == 200
    assert [(t["id"], t["status"]) for t in r.json()] == [(1, "open"), (2, "working"), (5, "open")]


# Picking a title


def test_library_titles_and_episodes(client, db):
    sign_in(client, db)

    titles = client.get("/api/tickets/titles", params={"q": "the exp"}).json()
    episodes = client.get("/api/tickets/episodes", params={"series_id": "bb22"}).json()

    assert titles == [{"id": "bb22", "kind": "series", "title": "The Expanse", "year": 2015}]
    assert [(e["id"], e["season"], e["episode"]) for e in episodes] == [("cc33", 1, 1), ("cc34", 1, 2)]
    assert [e["season_id"] for e in episodes] == ["dd44", None]


def test_item_title_without_numbers():
    assert item_title({"Type": "Episode", "Name": "Pilot", "SeriesName": "Show"}) == "Show · Pilot"
    assert item_title({"Type": "Movie", "Name": "Alien"}) == "Alien"


def _ticket(db, user_id, status):
    row = dbmod.add_ticket(
        db, user_id=user_id, media_type="movie", jellyfin_item_id="aa11", title="Dune (2021)", issue="other"
    )
    dbmod.set_ticket_status(db, row["id"], status)
    db.commit()
    return row["id"]


@pytest.mark.parametrize("status", ["fixed", "closed"])
def test_answered_flare_can_be_dismissed_and_stays_in_the_database(client, db, status):
    ana = sign_in(client, db)
    tid = _ticket(db, ana, status)

    assert client.post(f"/api/tickets/{tid}/dismiss").status_code == 204

    assert client.get("/api/tickets").json() == []
    # Still there for the admin view, history and the database.
    assert [r["id"] for r in dbmod.tickets_of(db, ana)] == [tid]
    assert db.execute("SELECT dismissed_at FROM tickets WHERE id = ?", (tid,)).fetchone()[0] is not None
    # Dismissing again is harmless.
    assert client.post(f"/api/tickets/{tid}/dismiss").status_code == 204


@pytest.mark.parametrize("status", ["open", "working", "needs_owner"])
def test_burning_flare_cannot_be_dismissed(client, db, status):
    ana = sign_in(client, db)
    tid = _ticket(db, ana, status)

    assert client.post(f"/api/tickets/{tid}/dismiss").status_code == 409

    assert [t["id"] for t in client.get("/api/tickets").json()] == [tid]


def test_a_user_cannot_dismiss_someone_elses_flare(client, db):
    ben = dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]
    tid = _ticket(db, ben, "fixed")
    sign_in(client, db)

    assert client.post(f"/api/tickets/{tid}/dismiss").status_code == 404
    assert client.post("/api/tickets/9999/dismiss").status_code == 404

    assert db.execute("SELECT dismissed_at FROM tickets WHERE id = ?", (tid,)).fetchone()[0] is None
