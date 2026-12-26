import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import news
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.main import app


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    return TestClient(app, base_url="https://testserver")


def sign_in(client, db, jellyfin_id="jf-ana", *, admin=False) -> int:
    if admin:
        # Restored after each test by the `no_admins` fixture.
        settings.admin_user_ids = jellyfin_id
    user = dbmod.upsert_user(db, jellyfin_id, jellyfin_id, "admin" if admin else "guest")
    client.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    return user["id"]


@pytest.fixture(autouse=True)
def no_admins(monkeypatch):
    monkeypatch.setattr(settings, "admin_user_ids", "")


def titles(client):
    return [a["title"] for a in client.get("/api/announcements").json()]


def test_per_account_message_is_visible_only_to_that_user(client, db):
    ana = dbmod.upsert_user(db, "jf-ana", "ana", "guest")["id"]
    ben = dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]
    dbmod.add_announcement(db, "Maintenance tonight", "Back by 22:00")
    dbmod.add_announcement(db, "Dune moved to the main library", user_id=ana)

    client.cookies.set(SESSION_COOKIE, make_session(ana))
    got = client.get("/api/announcements").json()
    assert [(a["title"], a["personal"]) for a in got] == [
        ("Dune moved to the main library", True),
        ("Maintenance tonight", False),
    ]
    assert client.get("/api/announcements/unread").json() == {"unread": 2}

    client.cookies.set(SESSION_COOKIE, make_session(ben))
    assert titles(client) == ["Maintenance tonight"]
    assert client.get("/api/announcements/unread").json() == {"unread": 1}
    # Marking read cannot reach another user's message either.
    client.post("/api/announcements/read", json={})
    assert db.execute("SELECT COUNT(*) FROM announcement_reads WHERE user_id = ?", (ben,)).fetchone()[0] == 1


def test_unread_badge_counts_and_clears_when_opened(client, db):
    uid = sign_in(client, db)
    assert client.get("/api/announcements/unread").json() == {"unread": 0}
    dbmod.add_announcement(db, "One")
    dbmod.add_announcement(db, "Two", user_id=uid)
    assert client.get("/api/announcements/unread").json() == {"unread": 2}

    listed = client.get("/api/announcements").json()
    assert [a["read"] for a in listed] == [False, False]
    # Opening the News page marks what it showed as read.
    r = client.post("/api/announcements/read", json={"up_to_id": listed[0]["id"]})
    assert r.json() == {"unread": 0}
    assert [a["read"] for a in client.get("/api/announcements").json()] == [True, True]

    # Something new is unread again; opening twice does not double-count.
    dbmod.add_announcement(db, "Three")
    assert client.get("/api/announcements/unread").json() == {"unread": 1}
    client.post("/api/announcements/read", json={})
    client.post("/api/announcements/read", json={})
    assert client.get("/api/announcements/unread").json() == {"unread": 0}


def test_posted_while_page_open_stays_unread(client, db):
    sign_in(client, db)
    shown = dbmod.add_announcement(db, "Shown")
    dbmod.add_announcement(db, "Arrived later")
    assert client.post("/api/announcements/read", json={"up_to_id": shown}).json() == {"unread": 1}


def test_guest_cannot_post(client, db):
    sign_in(client, db)
    r = client.post("/api/announcements", json={"title": "Hi all"})
    assert r.status_code == 403
    assert db.execute("SELECT COUNT(*) FROM announcements").fetchone()[0] == 0


def test_admin_posts_server_wide_and_per_account(client, db):
    ben = dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]
    sign_in(client, db, "jf-admin", admin=True)

    assert client.post("/api/announcements", json={"title": "  Hi all  ", "body": "x"}).status_code == 201
    assert client.post("/api/announcements", json={"title": "For Ben", "user_id": ben}).status_code == 201
    assert client.post("/api/announcements", json={"title": "Nobody", "user_id": 999}).status_code == 404
    assert client.post("/api/announcements", json={"title": "   "}).status_code == 422

    assert titles(client) == ["Hi all"]
    client.cookies.set(SESSION_COOKIE, make_session(ben))
    assert titles(client) == ["For Ben", "Hi all"]


def test_needs_sign_in(client):
    assert client.get("/api/announcements").status_code == 401
    assert client.get("/api/announcements/unread").status_code == 401


def test_drive_changes_are_announced_once(db):
    assert news.announce_drive_change(db, None, True) is False
    assert news.announce_drive_change(db, True, True) is False
    assert news.announce_drive_change(db, True, False) is True
    assert news.announce_drive_change(db, False, False) is False
    assert news.announce_drive_change(db, False, True) is True
    assert news.announce_drive_change(db, None, False) is True
    rows = db.execute("SELECT title, user_id FROM announcements ORDER BY id").fetchall()
    assert [(r["title"], r["user_id"]) for r in rows] == [
        (news.OFFLINE_TITLE, None),
        (news.BACK_TITLE, None),
        (news.OFFLINE_TITLE, None),
    ]


def test_dismissed_notice_leaves_only_that_users_log(client, db):
    ana = sign_in(client, db)
    ben = dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]
    shared = dbmod.add_announcement(db, "Maintenance tonight")
    mine = dbmod.add_announcement(db, "Fixed: Dune", user_id=ana, kind="rescued")

    assert client.post(f"/api/announcements/{mine}/dismiss").status_code == 204
    assert client.post(f"/api/announcements/{shared}/dismiss").status_code == 204

    assert titles(client) == []
    assert client.get("/api/announcements/unread").json() == {"unread": 0}
    # Nothing was deleted, and another user still sees the server-wide notice.
    assert db.execute("SELECT COUNT(*) FROM announcements").fetchone()[0] == 2
    client.cookies.set(SESSION_COOKIE, make_session(ben))
    assert titles(client) == ["Maintenance tonight"]


def test_a_user_cannot_dismiss_someone_elses_notice(client, db):
    ben = dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]
    theirs = dbmod.add_announcement(db, "For Ben only", user_id=ben)
    sign_in(client, db)

    assert client.post(f"/api/announcements/{theirs}/dismiss").status_code == 404
    assert client.post("/api/announcements/9999/dismiss").status_code == 404

    client.cookies.set(SESSION_COOKIE, make_session(ben))
    assert titles(client) == ["For Ben only"]
