"""Push notifications: subscriptions, dead-subscription clean-up, and who gets what."""

import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import push
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.main import app

ANA_PHONE = "https://fcm.googleapis.com/fcm/send/ana-phone"
ANA_LAPTOP = "https://updates.push.services.mozilla.com/wpush/v2/ana-laptop"
BEN_PHONE = "https://web.push.apple.com/ben-phone"


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "admin_user_ids", "")
    return TestClient(app, base_url="https://testserver")


def user(db, name: str, role: str = "guest") -> int:
    return dbmod.upsert_user(db, f"jf-{name}", name, role)["id"]


def sign_in(client, user_id: int) -> None:
    client.cookies.set(SESSION_COOKIE, make_session(user_id))


def sub(endpoint: str) -> dict:
    return {"endpoint": endpoint, "expirationTime": None, "keys": {"p256dh": "BPkey", "auth": "authsecret"}}


def subs(db) -> list[tuple[int, str]]:
    return [(r["user_id"], r["endpoint"]) for r in dbmod.push_subscriptions(db)]


# Subscribe / unsubscribe


def test_key_is_shown_only_while_push_is_set_up(client, db, monkeypatch):
    sign_in(client, user(db, "ana"))
    assert client.get("/api/push/key").json() == {"enabled": False, "public_key": ""}
    monkeypatch.setattr(settings, "vapid_public_key", "pub")
    monkeypatch.setattr(settings, "vapid_private_key", "priv")
    monkeypatch.setattr(settings, "vapid_subject", "https://example.invalid")
    assert client.get("/api/push/key").json() == {"enabled": True, "public_key": "pub"}


def test_subscribe_needs_a_session(client, db, fake_push):
    assert client.post("/api/push/subscribe", json=sub(ANA_PHONE)).status_code == 401
    assert client.get("/api/push/key").status_code == 401
    assert subs(db) == []


def test_subscribe_is_refused_while_push_is_not_set_up(client, db):
    sign_in(client, user(db, "ana"))
    assert client.post("/api/push/subscribe", json=sub(ANA_PHONE)).status_code == 503
    assert subs(db) == []


def test_subscribe_and_unsubscribe(client, db, fake_push):
    ana = user(db, "ana")
    sign_in(client, ana)
    assert client.post("/api/push/subscribe", json=sub(ANA_PHONE)).status_code == 204
    assert client.post("/api/push/subscribe", json=sub(ANA_PHONE)).status_code == 204  # again: still one
    assert client.post("/api/push/subscribe", json=sub(ANA_LAPTOP)).status_code == 204
    assert subs(db) == [(ana, ANA_PHONE), (ana, ANA_LAPTOP)]

    assert client.post("/api/push/unsubscribe", json={"endpoint": ANA_PHONE}).status_code == 204
    assert subs(db) == [(ana, ANA_LAPTOP)]
    # Unknown endpoint: nothing to do, still fine.
    assert client.post("/api/push/unsubscribe", json={"endpoint": ANA_PHONE}).status_code == 204


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/x",  # not https
        "https://radarr.lan/api/v3/command",  # not a push service
        "https://fcm.googleapis.com.evil.example/x",
        "https://fcm.googleapis.com:8443/x",
        "not a url",
    ],
)
def test_subscribe_refuses_endpoints_outside_push_services(client, db, fake_push, endpoint):
    sign_in(client, user(db, "ana"))
    assert client.post("/api/push/subscribe", json=sub(endpoint)).status_code == 422
    assert subs(db) == []


def test_unsubscribe_cannot_remove_another_users_subscription(client, db, fake_push):
    ana, ben = user(db, "ana"), user(db, "ben")
    dbmod.save_push_subscription(db, ben, BEN_PHONE, "k", "a")
    sign_in(client, ana)
    assert client.post("/api/push/unsubscribe", json={"endpoint": BEN_PHONE}).status_code == 204
    assert subs(db) == [(ben, BEN_PHONE)]


def test_device_moves_to_whoever_subscribed_last(client, db, fake_push):
    ana, ben = user(db, "ana"), user(db, "ben")
    dbmod.save_push_subscription(db, ana, ANA_PHONE, "k", "a")
    sign_in(client, ben)  # Ben signs in on Ana's phone and turns notifications on
    assert client.post("/api/push/subscribe", json=sub(ANA_PHONE)).status_code == 204
    assert subs(db) == [(ben, ANA_PHONE)]


# Delivery and clean-up


@pytest.mark.anyio
@pytest.mark.parametrize("gone", [404, 410])
async def test_dead_subscriptions_are_removed(db, fake_push, gone):
    ana = user(db, "ana")
    dbmod.save_push_subscription(db, ana, ANA_PHONE, "k", "a")
    dbmod.save_push_subscription(db, ana, ANA_LAPTOP, "k", "a")
    fake_push.status[ANA_PHONE] = gone

    delivered = await push.notify(db, ana, push.Message("Hello"))

    assert delivered == 1
    assert subs(db) == [(ana, ANA_LAPTOP)]


@pytest.mark.anyio
async def test_other_failures_keep_the_subscription(db, fake_push):
    ana = user(db, "ana")
    dbmod.save_push_subscription(db, ana, ANA_PHONE, "k", "a")
    dbmod.save_push_subscription(db, ana, ANA_LAPTOP, "k", "a")
    fake_push.status[ANA_PHONE] = 500
    fake_push.status[ANA_LAPTOP] = OSError("unreachable")

    assert await push.notify(db, ana, push.Message("Hello")) == 0
    assert len(subs(db)) == 2


@pytest.mark.anyio
async def test_nothing_is_sent_while_push_is_not_set_up(db, fake_push, monkeypatch):
    ana = user(db, "ana")
    dbmod.save_push_subscription(db, ana, ANA_PHONE, "k", "a")
    monkeypatch.setattr(settings, "vapid_private_key", "")
    assert await push.notify(db, ana, push.Message("Hello")) == 0
    assert fake_push.sent == []


# Who gets what


@pytest.fixture
def devices(db):
    ana, ben = user(db, "ana"), user(db, "ben")
    dbmod.save_push_subscription(db, ana, ANA_PHONE, "k", "a")
    dbmod.save_push_subscription(db, ben, BEN_PHONE, "k", "a")
    return ana, ben


def test_personal_announcement_goes_only_to_that_user(client, db, fake_push, devices, monkeypatch):
    ana, _ben = devices
    admin = user(db, "admin", "admin")
    monkeypatch.setattr(settings, "admin_user_ids", "jf-admin")
    sign_in(client, admin)

    r = client.post("/api/announcements", json={"title": "Your title moved", "user_id": ana})

    assert r.status_code == 201
    assert fake_push.sent == [(ANA_PHONE, {"title": "Your title moved", "body": "", "url": "/#/log"})]


def test_server_wide_announcement_goes_to_everyone(client, db, fake_push, devices, monkeypatch):
    admin = user(db, "admin", "admin")
    monkeypatch.setattr(settings, "admin_user_ids", "jf-admin")
    sign_in(client, admin)

    client.post("/api/announcements", json={"title": "Maintenance tonight", "body": "Back by 22:00"})

    assert sorted(fake_push.endpoints()) == sorted([ANA_PHONE, BEN_PHONE])


@pytest.mark.anyio
async def test_ready_request_is_pushed_only_to_its_requester(db, fake_push, devices):
    ana, ben = devices
    dbmod.record_request(
        db, user_id=ana, media_type="movie", title="Dune", estimate_bytes=1, state="added", tmdb_id=1
    )
    dbmod.record_request(
        db, user_id=ben, media_type="movie", title="Heat", estimate_bytes=1, state="added", tmdb_id=2
    )
    dbmod.record_request(
        db,
        user_id=ben,
        media_type="season",
        title="A Show",
        estimate_bytes=1,
        state="added",
        tvdb_id=5,
        season_number=2,
    )

    ready = dbmod.mark_ready(db, tmdb_ids=[1], seasons=[(5, 2)])
    db.commit()
    await push.requests_ready(db, ready)

    assert sorted(fake_push.sent) == [
        (ANA_PHONE, {"title": "Dune is ready", "body": "It is in your quarters now.", "url": "/#/quarters"}),
        (
            BEN_PHONE,
            {
                "title": "A Show, season 2 is ready",
                "body": "It is in your quarters now.",
                "url": "/#/quarters",
            },
        ),
    ]
    # Marked once: a second pass finds nothing new to announce.
    assert dbmod.mark_ready(db, tmdb_ids=[1], seasons=[(5, 2)]) == []


@pytest.mark.anyio
async def test_ticket_update_is_pushed_only_to_its_guest(db, fake_push, devices):
    ana, _ben = devices
    ticket = dbmod.add_ticket(
        db, user_id=ana, media_type="movie", jellyfin_item_id="x", title="Dune", issue="missing_subtitles"
    )
    db.execute("UPDATE tickets SET status = 'fixed' WHERE id = ?", (ticket["id"],))
    ticket = db.execute("SELECT * FROM tickets WHERE id = ?", (ticket["id"],)).fetchone()

    await push.ticket_updated(db, ticket)

    assert fake_push.sent == [
        (ANA_PHONE, {"title": "Your ticket for Dune is fixed", "body": "", "url": "/#/flare"})
    ]
