import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.usage import get_tracker
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.main import app
from app.usage import Usage, UsageTracker

GB = 1024**3


@pytest.fixture
def usage():
    return UsageTracker()


@pytest.fixture
def client(db, usage, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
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


def test_creating_a_recommendation_leaves_usage_unchanged(client, db, usage):
    uid = sign_in(client, db)
    usage._snapshot = {uid: Usage(movies=3 * GB, tv=GB)}
    before = client.get("/api/me/usage").json()

    r = client.post(
        "/api/recommendations",
        json={"title": "  Dune  ", "note": "Great on a big screen", "tmdb_id": 841},
    )

    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["title"], body["note"], body["media_type"]) == ("Dune", "Great on a big screen", "movie")
    assert (body["tmdb_id"], body["state"], body["decided_at"]) == (841, "pending", None)
    assert (
        client.get("/api/me/usage").json()
        == before
        == {"movies": 3 * GB, "tv": GB, "reserved": 0, "budget": 20 * GB}
    )
    assert dbmod.reserved_bytes(db, uid) == 0
    assert db.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 0


def test_guest_sees_only_their_own_recommendations(client, db):
    other = dbmod.upsert_user(db, "jf-ben", "ben", "guest")["id"]
    dbmod.add_recommendation(db, user_id=other, media_type="movie", title="Ben's pick")
    sign_in(client, db)
    client.post("/api/recommendations", json={"title": "Alien"})
    client.post(
        "/api/recommendations", json={"title": "The Expanse", "media_type": "series", "tvdb_id": 280619}
    )
    db.execute("UPDATE recommendations SET state = 'declined' WHERE title = 'Alien'")
    db.commit()

    r = client.get("/api/recommendations")

    assert r.status_code == 200
    got = [(x["title"], x["media_type"], x["state"]) for x in r.json()]
    assert got == [("The Expanse", "series", "pending"), ("Alien", "movie", "declined")]
    assert [r["title"] for r in dbmod.recommendations_of(db, other)] == ["Ben's pick"]


@pytest.mark.parametrize(
    "body",
    [{}, {"title": ""}, {"title": "   "}, {"title": "x", "media_type": "season"}, {"title": "x" * 201}],
)
def test_invalid_recommendation_is_422(client, db, body):
    sign_in(client, db)

    assert client.post("/api/recommendations", json=body).status_code == 422
    assert db.execute("SELECT COUNT(*) FROM recommendations").fetchone()[0] == 0


def test_needs_sign_in(client):
    assert client.post("/api/recommendations", json={"title": "Dune"}).status_code == 401
    assert client.get("/api/recommendations").status_code == 401
