"""Asking for more space: the guest asks, an admin grants it with a larger budget or declines it."""

import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.main import app

GB = 10**9
ADMIN_JF = "jf-admin"
SECRET = "helpdesk-test-secret"


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "admin_user_ids", ADMIN_JF)
    monkeypatch.setattr(settings, "helpdesk_secret", SECRET)
    yield TestClient(app, base_url="https://testserver")
    app.dependency_overrides.clear()


def user(db, jellyfin_id: str, budget: int = 0) -> int:
    role = "admin" if jellyfin_id == ADMIN_JF else "guest"
    uid = dbmod.upsert_user(db, jellyfin_id, jellyfin_id, role)["id"]
    dbmod.set_budget(db, uid, budget)
    db.commit()
    return uid


def as_(client, uid: int) -> None:
    client.cookies.set(SESSION_COOKIE, make_session(uid))


def log_titles(db, uid: int) -> list[str]:
    return [r["title"] for r in dbmod.announcements_for(db, uid)]


def test_guest_asks_sees_it_waiting_and_cannot_ask_twice(client, db):
    ana = user(db, "jf-ana", 100 * GB)
    as_(client, ana)
    assert client.get("/api/me/space-request").json() is None

    r = client.post("/api/me/space-request", json={"gb": 50, "note": "  more\x07 please  "})
    assert r.status_code == 201
    assert r.json()["bytes"] == 50 * GB and r.json()["note"] == "more please"
    assert client.get("/api/me/space-request").json()["status"] == "waiting"

    again = client.post("/api/me/space-request", json={})
    assert again.status_code == 409
    # Asking never changes the budget.
    assert dbmod.get_user(db, ana)["budget_bytes"] == 100 * GB


def test_amount_and_note_are_optional_and_checked(client, db):
    as_(client, user(db, "jf-ana"))
    assert client.post("/api/me/space-request", json={"gb": 0}).status_code == 422
    assert client.post("/api/me/space-request", json={"note": "x" * 501}).status_code == 422
    r = client.post("/api/me/space-request", json={"gb": 12.5})
    assert r.status_code == 201 and r.json()["bytes"] == int(12.5 * GB) and r.json()["note"] == ""


def test_space_requests_are_not_tickets_and_helpdesk_never_sees_them(client, db):
    as_(client, user(db, "jf-ana"))
    client.post("/api/me/space-request", json={"gb": 50, "note": "I need another 50 gigs"})
    assert client.get("/api/tickets").json() == []
    client.cookies.clear()
    assert client.get("/api/tickets/open", headers={"X-Helpdesk-Secret": SECRET}).json() == []


def test_a_larger_budget_grants_it_with_one_log_entry_for_that_guest_only(client, db):
    admin = user(db, ADMIN_JF)
    ana = user(db, "jf-ana", 100 * GB)
    bo = user(db, "jf-bo", 100 * GB)
    as_(client, ana)
    client.post("/api/me/space-request", json={"gb": 50})

    as_(client, admin)
    ask = next(u for u in client.get("/api/admin/users").json() if u["id"] == ana)["space_request"]
    assert ask["bytes"] == 50 * GB and ask["status"] == "waiting"

    r = client.put(f"/api/admin/users/{ana}/budget", json={"budget": 150 * GB, "message": "Enjoy"})
    assert r.status_code == 200
    assert dbmod.waiting_space_request(db, ana) is None
    assert next(u for u in client.get("/api/admin/users").json() if u["id"] == ana)["space_request"] is None
    entries = dbmod.announcements_for(db, ana)
    assert [(e["title"], e["body"]) for e in entries] == [("You have 150 GB now", "Enjoy")]
    assert log_titles(db, bo) == []
    assert log_titles(db, admin) == []

    # The next budget change, with nothing waiting, writes nothing to the Log.
    client.put(f"/api/admin/users/{ana}/budget", json={"budget": 200 * GB})
    assert len(log_titles(db, ana)) == 1

    # Answered: the guest may ask again.
    as_(client, ana)
    assert client.get("/api/me/space-request").json() is None
    assert client.post("/api/me/space-request", json={}).status_code == 201


@pytest.mark.parametrize("budget", [100 * GB, 80 * GB])
def test_a_smaller_or_equal_budget_leaves_it_waiting(client, db, budget):
    admin = user(db, ADMIN_JF)
    ana = user(db, "jf-ana", 100 * GB)
    as_(client, ana)
    client.post("/api/me/space-request", json={"gb": 50})

    as_(client, admin)
    assert client.put(f"/api/admin/users/{ana}/budget", json={"budget": budget}).status_code == 200
    assert dbmod.waiting_space_request(db, ana)["status"] == "waiting"
    assert log_titles(db, ana) == []


def test_decline_closes_it_with_one_log_entry(client, db):
    admin = user(db, ADMIN_JF)
    ana = user(db, "jf-ana", 100 * GB)
    bo = user(db, "jf-bo")
    as_(client, ana)
    client.post("/api/me/space-request", json={"gb": 50})

    as_(client, admin)
    r = client.post(f"/api/admin/users/{ana}/space-request/decline", json={"message": "Disk is full"})
    assert r.status_code == 200 and r.json()["status"] == "declined"
    assert dbmod.get_user(db, ana)["budget_bytes"] == 100 * GB
    entries = dbmod.announcements_for(db, ana)
    assert [(e["title"], e["body"]) for e in entries] == [("No extra space right now", "Disk is full")]
    assert log_titles(db, bo) == []

    # Nothing left to decline.
    again = client.post(f"/api/admin/users/{ana}/space-request/decline", json={})
    assert again.status_code == 409
    assert len(log_titles(db, ana)) == 1


def test_guests_cannot_see_or_answer_anyone_elses_request(client, db):
    ana = user(db, "jf-ana", 100 * GB)
    bo = user(db, "jf-bo", 100 * GB)
    as_(client, ana)
    client.post("/api/me/space-request", json={"gb": 50, "note": "ana's note"})

    as_(client, bo)
    assert client.get("/api/me/space-request").json() is None
    assert client.get("/api/admin/users").status_code == 403
    assert client.post(f"/api/admin/users/{ana}/space-request/decline", json={}).status_code == 403
    assert client.put(f"/api/admin/users/{ana}/budget", json={"budget": 999 * GB}).status_code == 403
    # Bo asking does not touch Ana's request.
    assert client.post("/api/me/space-request", json={"gb": 1}).status_code == 201

    assert dbmod.waiting_space_request(db, ana)["note"] == "ana's note"
    assert dbmod.get_user(db, ana)["budget_bytes"] == 100 * GB
    assert log_titles(db, ana) == []


def test_signed_out_callers_get_401(client):
    assert client.get("/api/me/space-request").status_code == 401
    assert client.post("/api/me/space-request", json={}).status_code == 401
