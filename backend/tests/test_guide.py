"""The guest guide: who may make it, what it says, and that nothing runs off a page."""

import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import guide
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.main import app

ADMIN_JF = "ad000000000000000000000000000001"

TS = guide.Details("tailscale", "media-server", "https://media-server.example.net", "http://192.0.2.4:8096")
WEB = guide.Details("web", "", "https://spyglass.example.com", "https://jellyfin.example.com")
LONG = guide.Details(
    "tailscale",
    "a--b__" + "x" * 57,
    "https://" + "long-name." * 17 + "example.net",
    "http://" + "y" * 150 + ".test",
)
QUERY = {
    "connection": "tailscale",
    "device": "media-server",
    "spyglass": "https://media-server.example.net",
    "jellyfin": "http://192.0.2.4:8096",
}


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "admin_user_ids", ADMIN_JF)
    monkeypatch.setattr(settings, "allowed_user_ids", "")
    return TestClient(app, base_url="https://testserver")


def sign_in_as(client, db, jellyfin_id: str) -> None:
    row = dbmod.upsert_user(db, jellyfin_id, "Someone", "guest")
    db.commit()
    client.cookies.set(SESSION_COOKIE, make_session(row["id"]))


def words(details: guide.Details) -> str:
    found = []
    for page in guide.pages(details):
        found += [page.title, page.label]
        for b in page.blocks:
            found += [b.title, b.text, *b.items]
    return " ".join(found)


@pytest.mark.parametrize("details", [TS, WEB, LONG], ids=["tailscale", "web", "long names"])
def test_every_page_fits(details):
    draw = guide._Draw()
    for page in guide.pages(details):
        draw.page(page)
        limit = guide.HEIGHT - 90 if page.cover else guide.HEIGHT
        assert draw.y <= limit, f"{page.title} is {draw.y:.0f} high"


def test_the_steps_match_the_connection():
    assert [p.label for p in guide.pages(TS) if p.label.startswith("Step")][-1] == "Step 5 of 5"
    assert [p.label for p in guide.pages(WEB) if p.label.startswith("Step")] == ["Step 1 of 2", "Step 2 of 2"]
    assert "Tailscale" not in words(WEB)
    assert "**media-server**" in words(TS)


def test_it_names_a_role_never_a_person():
    for details in (TS, WEB):
        assert "your Jellyfin Admin" in words(details)


def test_an_admin_gets_the_pages_and_the_file(client, db):
    sign_in_as(client, db, ADMIN_JF)
    pages = client.get("/api/admin/guide", params=QUERY)
    assert pages.status_code == 200 and pages.json()[0]["title"] == "Welcome aboard"
    pdf = client.get("/api/admin/guide.pdf", params=QUERY)
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF-")
    assert "attachment" in pdf.headers["content-disposition"]


def test_guests_and_strangers_get_nothing(client, db):
    assert client.get("/api/admin/guide.pdf", params=QUERY).status_code == 401
    sign_in_as(client, db, "guest-jf")
    for path in ("guide", "guide.pdf"):
        assert client.get(f"/api/admin/{path}", params=QUERY).status_code == 403


@pytest.mark.parametrize(
    "change",
    [
        {"spyglass": "javascript:alert(1)"},
        {"spyglass": "https://a b.example.com"},
        {"jellyfin": "https://user:pw@example.com"},
        {"jellyfin": ""},
        {"device": ""},
        {"device": "**bold**"},
        {"connection": "pigeon"},
    ],
)
def test_odd_details_are_refused(client, db, change):
    sign_in_as(client, db, ADMIN_JF)
    assert client.get("/api/admin/guide.pdf", params=QUERY | change).status_code == 422
