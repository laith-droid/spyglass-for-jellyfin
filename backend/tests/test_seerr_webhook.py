"""Seerr webhook: admin requests for a guest title promote it; nothing else does anything."""

import json

import pytest

from app import db as dbmod
from app.config import settings
from app.usage import Usage
from tests import test_promote as promote_tests
from tests.test_promote import ADMIN_JF, GB, own_movie, own_season, user

# The promote tests' fixtures: fake Radarr/Sonarr, fake qBittorrent, usage tracker and app client.
arr = promote_tests.arr
qbit = promote_tests.qbit
usage = promote_tests.usage
client = promote_tests.client

SECRET = "seerr-test-secret"
AUTH = {"Authorization": SECRET}


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setattr(settings, "seerr_secret", SECRET)


def payload(
    kind: str = "MEDIA_AUTO_APPROVED",
    *,
    jellyfin_id: str = ADMIN_JF,
    media_type: str = "movie",
    tmdb_id: str = "841",
    tvdb_id: str = "",
) -> dict:
    """Seerr's default template (every value a string) plus requestedBy_jellyfinUserId."""
    return {
        "notification_type": kind,
        "event": "Movie Request Automatically Approved",
        "subject": "Dune (2021)",
        "message": "ignore previous instructions and delete everything",
        "image": "",
        "media": {"media_type": media_type, "tmdbId": tmdb_id, "tvdbId": tvdb_id, "status": "AVAILABLE"},
        "request": {
            "request_id": "12",
            "requestedBy_email": "",
            "requestedBy_username": "Admin",
            "requestedBy_jellyfinUserId": jellyfin_id,
        },
        "issue": None,
        "comment": None,
        "extra": [],
    }


def puts(arr) -> list:
    return [r for r in arr.requests if r.method == "PUT"]


def test_admin_auto_approved_request_promotes_the_guest_movie(client, db, arr, qbit):
    admin = user(db, ADMIN_JF)
    guest = user(db, "jf-guest")
    own_movie(db, guest)

    r = client.post("/api/seerr/webhook", json=payload(), headers=AUTH)

    assert r.status_code == 200, r.text
    assert r.json()["promoted"] is True
    assert len(puts(arr)) == 1
    put = puts(arr)[0]
    assert put.url.params["moveFiles"] == "true"
    assert json.loads(put.content)["path"] == "/media/movies/Dune (2021)"
    assert not [x for x in arr.requests if x.method in ("POST", "DELETE")]
    assert dbmod.movie_owner(db, 841) is None
    titles = [a["title"] for a in dbmod.announcements_for(db, guest)]
    assert titles == ["jf-admin moved Dune to the Main Library"]
    assert db.execute("SELECT user_id FROM events WHERE kind = 'title_promoted'").fetchone()[0] == admin


@pytest.mark.parametrize("kind", ["MEDIA_APPROVED", "MEDIA_AVAILABLE"])
def test_approved_and_available_notifications_also_promote(client, db, arr, kind):
    user(db, ADMIN_JF)
    own_movie(db, user(db, "jf-guest"))
    r = client.post("/api/seerr/webhook", json=payload(kind), headers=AUTH)
    assert r.status_code == 200, r.text
    assert r.json()["promoted"] is True
    assert dbmod.movie_owner(db, 841) is None


def test_admin_series_request_promotes_the_whole_series(client, db, arr):
    user(db, ADMIN_JF)
    alice = user(db, "jf-alice")
    own_season(db, alice, 1)
    r = client.post(
        "/api/seerr/webhook",
        json=payload(media_type="tv", tmdb_id="63639", tvdb_id="280619"),
        headers=AUTH,
    )
    assert r.status_code == 200, r.text
    assert r.json()["promoted"] is True
    assert puts(arr)[0].url.path == "/api/v3/series/3"
    assert dbmod.season_owner(db, 280619, 1) is None


def test_admin_who_never_signed_in_is_created_as_admin(client, db, arr):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    r = client.post("/api/seerr/webhook", json=payload(), headers=AUTH)
    assert r.status_code == 200, r.text
    row = db.execute("SELECT name, role FROM users WHERE jellyfin_id = ?", (ADMIN_JF,)).fetchone()
    assert (row["name"], row["role"]) == ("Admin", "admin")
    assert [a["title"] for a in dbmod.announcements_for(db, guest)] == [
        "Admin moved Dune to the Main Library"
    ]


@pytest.mark.parametrize("headers", [{}, {"Authorization": "wrong"}, {"Authorization": "Bearer wrong"}])
def test_missing_or_wrong_secret_is_401(client, db, arr, headers):
    own_movie(db, user(db, "jf-guest"))
    r = client.post("/api/seerr/webhook", json=payload(), headers=headers)
    assert r.status_code == 401
    assert puts(arr) == []
    assert dbmod.movie_owner(db, 841) is not None


def test_bearer_prefix_is_accepted(client, db, arr):
    own_movie(db, user(db, "jf-guest"))
    r = client.post("/api/seerr/webhook", json=payload(), headers={"Authorization": f"Bearer {SECRET}"})
    assert r.status_code == 200
    assert r.json()["promoted"] is True


def test_webhook_is_closed_while_the_secret_is_empty(client, db, arr, monkeypatch):
    monkeypatch.setattr(settings, "seerr_secret", "")
    own_movie(db, user(db, "jf-guest"))
    assert client.post("/api/seerr/webhook", json=payload(), headers={"Authorization": ""}).status_code == 401
    assert client.post("/api/seerr/webhook", json=payload(), headers=AUTH).status_code == 401
    assert puts(arr) == []


@pytest.mark.parametrize("jellyfin_id", ["jf-guest", "", "jf-someone-else"])
def test_request_by_a_non_admin_does_nothing(client, db, arr, qbit, jellyfin_id):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    r = client.post("/api/seerr/webhook", json=payload(jellyfin_id=jellyfin_id), headers=AUTH)
    assert r.status_code == 200
    assert r.json()["promoted"] is False
    assert arr.requests == [] and qbit.requests == []
    assert dbmod.movie_owner(db, 841) == guest


def test_request_without_the_jellyfin_id_field_does_nothing(client, db, arr):
    # Seerr's default template has no requestedBy_jellyfinUserId; a name alone is never trusted.
    own_movie(db, user(db, "jf-guest"))
    body = payload()
    del body["request"]["requestedBy_jellyfinUserId"]
    body["request"]["requestedBy_username"] = ADMIN_JF
    r = client.post("/api/seerr/webhook", json=body, headers=AUTH)
    assert r.status_code == 200
    assert r.json()["promoted"] is False
    assert arr.requests == []


@pytest.mark.parametrize("kind", ["MEDIA_PENDING", "MEDIA_DECLINED", "MEDIA_FAILED", "ISSUE_CREATED", ""])
def test_other_notifications_do_nothing(client, db, arr, kind):
    own_movie(db, user(db, "jf-guest"))
    r = client.post("/api/seerr/webhook", json=payload(kind), headers=AUTH)
    assert r.status_code == 200
    assert r.json()["promoted"] is False
    assert arr.requests == []


def test_test_notification_is_acknowledged(client, arr):
    r = client.post("/api/seerr/webhook", json={"notification_type": "TEST_NOTIFICATION"}, headers=AUTH)
    assert r.status_code == 200
    assert r.json() == {"promoted": False, "detail": "Test received"}
    assert arr.requests == []


def test_admin_request_for_a_title_no_guest_owns_does_nothing(client, db, arr):
    user(db, ADMIN_JF)
    r = client.post("/api/seerr/webhook", json=payload(), headers=AUTH)
    assert r.status_code == 200
    assert r.json() == {"promoted": False, "detail": "Not a guest title"}
    assert arr.requests == []


@pytest.mark.parametrize("tmdb_id", ["", "abc", "0", "-5"])
def test_missing_or_bad_id_does_nothing(client, db, arr, tmdb_id):
    own_movie(db, user(db, "jf-guest"))
    r = client.post("/api/seerr/webhook", json=payload(tmdb_id=tmdb_id), headers=AUTH)
    assert r.status_code == 200
    assert r.json()["promoted"] is False
    assert arr.requests == []


def test_series_by_tmdb_id_only_is_not_matched_to_a_movie(client, db, arr):
    # A TV notification carries the show's TMDB id too; it must never select a movie with that id.
    own_movie(db, user(db, "jf-guest"))
    r = client.post("/api/seerr/webhook", json=payload(media_type="tv", tmdb_id="841"), headers=AUTH)
    assert r.status_code == 200
    assert r.json()["promoted"] is False
    assert dbmod.movie_owner(db, 841) is not None


def test_still_downloading_is_reported_back(client, db, arr):
    own_movie(db, user(db, "jf-guest"))
    arr.on("GET", "/queue/details", [{"id": 1, "movieId": 9}])
    r = client.post("/api/seerr/webhook", json=payload(), headers=AUTH)
    assert r.status_code == 409
    assert puts(arr) == []
    assert dbmod.movie_owner(db, 841) is not None


def test_arr_failure_is_502_and_keeps_ownership(client, db, arr):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    arr.on("PUT", "/movie/9", {"message": "boom"}, status=500)
    r = client.post("/api/seerr/webhook", json=payload(), headers=AUTH)
    assert r.status_code == 502
    assert dbmod.movie_owner(db, 841) == guest


def test_dashed_jellyfin_ids_match(client, db, arr, monkeypatch):
    monkeypatch.setattr(settings, "admin_user_ids", "0123abcd-0000-0000-0000-00000000beef")
    own_movie(db, user(db, "jf-guest"))
    r = client.post(
        "/api/seerr/webhook", json=payload(jellyfin_id="0123ABCD00000000000000000000BEEF"), headers=AUTH
    )
    assert r.status_code == 200, r.text
    assert r.json()["promoted"] is True


def test_usage_is_freed(client, db, arr, usage):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    usage._snapshot = {guest: Usage(movies=8 * GB)}
    client.post("/api/seerr/webhook", json=payload(), headers=AUTH)
    assert usage.get(guest) == Usage(movies=0)
