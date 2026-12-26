"""Usage events: fixed kinds and details only, a visit at most once per half hour."""

import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api import events
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.main import app


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    events._last_visit.clear()
    uid = dbmod.upsert_user(db, "jf-1", "guest", "guest")["id"]
    db.commit()
    c = TestClient(app, base_url="https://testserver")
    c.cookies.set(SESSION_COOKIE, make_session(uid))
    c.uid = uid
    yield c
    events._last_visit.clear()


def rows(db):
    return [(r["user_id"], r["kind"], r["detail"]) for r in db.execute("SELECT * FROM events ORDER BY id")]


def post(client, kind, detail=""):
    return client.post("/api/me/events", json={"kind": kind, "detail": detail})


def test_each_kind_is_stored(client, db):
    sent = [
        ("visit", "/spyglass app"),
        ("search", "12"),
        ("request_open", "movie"),
        ("request_open", "season"),
        ("deck_view", ""),
        ("log_view", ""),
        ("install_view", "ios"),
        ("play_tap", "app"),
    ]
    for kind, detail in sent:
        assert post(client, kind, detail).status_code == 204
    assert rows(db) == [(client.uid, k, d) for k, d in sent]


def test_visit_is_throttled(client, db):
    for _ in range(5):
        assert post(client, "visit", "/").status_code == 204
    assert rows(db) == [(client.uid, "visit", "/")]


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("search", "batman"),
        ("visit", "/?q=secret"),
        ("visit", "/ Mozilla/5.0"),
        ("request_open", "show"),
        ("install_view", "an-address"),
        ("play_tap", "x" * 40),
        ("deck_view", "text"),
        ("whatever", ""),
    ],
)
def test_free_text_is_refused(client, db, kind, detail):
    assert post(client, kind, detail).status_code == 422
    assert rows(db) == []


def test_needs_sign_in(db):
    assert (
        TestClient(app, base_url="https://testserver")
        .post("/api/me/events", json={"kind": "deck_view"})
        .status_code
        == 401
    )
