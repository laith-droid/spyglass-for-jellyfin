"""Bridge: adding a Jellyfin account to the fleet before its first sign-in."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.auth import JELLYFIN_DOWN, JELLYFIN_KEY_REJECTED, get_jellyfin
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.jellyfin import JellyfinClient
from app.main import app

GB = 10**9
API_KEY = "test-api-key"
ADMIN_JF = "ad000000000000000000000000000001"
ANA_JF = "a0000000000000000000000000000001"
BRUNO_JF = "b0000000000000000000000000000002"
CORA_JF = "c0000000000000000000000000000003"  # disabled on Jellyfin

# Invented accounts on the fake Jellyfin server, with the extra fields Jellyfin sends.
JF_USERS = [
    {
        "Id": BRUNO_JF,
        "Name": "bruno",
        "HasPassword": True,
        "Policy": {"IsDisabled": False, "IsAdministrator": False},
    },
    {
        "Id": ANA_JF,
        "Name": "Ana",
        "HasPassword": True,
        "Policy": {"IsDisabled": False},
        "LastLoginDate": "2026-01-01",
    },
    {"Id": CORA_JF, "Name": "Cora", "Policy": {"IsDisabled": True}},
    {"Id": ADMIN_JF, "Name": "Captain", "Policy": {"IsDisabled": False, "IsAdministrator": True}},
]


class FakeJellyfin:
    """Answers /Users, /Users/{id} and sign-in; `mode` "down" refuses connections, "badkey" says 401."""

    def __init__(self) -> None:
        self.mode = "ok"
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.mode == "down":
            raise httpx.ConnectError("refused")
        path = request.url.path
        if request.method == "POST" and path == "/Users/AuthenticateByName":
            name = json.loads(request.content)["Username"]
            user = next((u for u in JF_USERS if u["Name"].lower() == name.lower()), None)
            if user is None:
                return httpx.Response(401)
            return httpx.Response(
                200, json={"User": {"Id": user["Id"], "Name": user["Name"]}, "AccessToken": "t"}
            )
        if self.mode == "badkey" or f'Token="{API_KEY}"' not in request.headers.get("Authorization", ""):
            return httpx.Response(401)
        if request.method == "GET" and path == "/Users":
            return httpx.Response(200, json=JF_USERS)
        if request.method == "GET" and path.startswith("/Users/"):
            uid = path.rsplit("/", 1)[-1].replace("-", "").lower()
            user = next((u for u in JF_USERS if u["Id"] == uid), None)
            return httpx.Response(200, json=user) if user else httpx.Response(404)
        return httpx.Response(404)


@pytest.fixture
def jellyfin():
    return FakeJellyfin()


@pytest.fixture
def client(db, jellyfin, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "radarr_guest_root_folder", "")
    monkeypatch.setattr(settings, "sonarr_guest_root_folder", "")
    monkeypatch.setattr(settings, "admin_user_ids", ADMIN_JF)

    async def override():
        async with JellyfinClient(
            "http://jellyfin.test", API_KEY, transport=httpx.MockTransport(jellyfin)
        ) as jf:
            yield jf

    app.dependency_overrides[get_jellyfin] = override
    yield TestClient(app, base_url="https://testserver")
    app.dependency_overrides.clear()


def sign_in_as(client, db, jellyfin_id: str, name: str) -> int:
    role = "admin" if jellyfin_id == ADMIN_JF else "guest"
    uid = dbmod.upsert_user(db, jellyfin_id, name, role)["id"]
    client.cookies.set(SESSION_COOKIE, make_session(uid))
    return uid


def test_list_leaves_out_fleet_members_and_disabled_accounts(client, db):
    sign_in_as(client, db, ADMIN_JF, "Captain")

    r = client.get("/api/admin/jellyfin-users")

    assert r.status_code == 200, r.text
    # Sorted by name regardless of case; only id and name, nothing else from Jellyfin.
    assert r.json() == [{"jellyfin_id": ANA_JF, "name": "Ana"}, {"jellyfin_id": BRUNO_JF, "name": "bruno"}]


def test_admin_adds_an_account_and_it_shows_in_the_fleet(client, db, jellyfin):
    admin = sign_in_as(client, db, ADMIN_JF, "Captain")

    r = client.post("/api/admin/users", json={"jellyfin_id": BRUNO_JF, "budget": 150 * GB})

    assert r.status_code == 201, r.text
    added = r.json()
    assert added == {
        "id": added["id"],
        "name": "bruno",
        "role": "guest",
        "budget": 150 * GB,
        "movies": 0,
        "tv": 0,
        "reserved": 0,
        "open_flares": 0,
        "last_request_at": None,
        "space_request": None,
        "not_in_jellyfin": 0,
        # No guest root folder is set here, so Jellyfin is not asked to change anything.
        "guest_libraries": None,
        "warning": "",
    }
    row = dbmod.get_user(db, added["id"])
    assert (row["jellyfin_id"], row["name"], row["budget_bytes"]) == (BRUNO_JF, "bruno", 150 * GB)
    event = db.execute("SELECT user_id, kind FROM events WHERE kind = 'user_added'").fetchone()
    assert tuple(event) == (admin, "user_added")
    # Nothing on Jellyfin was changed: only reads.
    assert {r.method for r in jellyfin.requests} == {"GET"}
    assert [u["jellyfin_id"] for u in client.get("/api/admin/jellyfin-users").json()] == [ANA_JF]


def test_id_and_name_come_from_jellyfin_not_the_request(client, db):
    sign_in_as(client, db, ADMIN_JF, "Captain")
    dashed = f"{BRUNO_JF[:8]}-{BRUNO_JF[8:12]}-{BRUNO_JF[12:16]}-{BRUNO_JF[16:20]}-{BRUNO_JF[20:]}".upper()

    r = client.post("/api/admin/users", json={"jellyfin_id": dashed, "budget": GB, "name": "Mallory"})

    # Stored in the form Jellyfin answers with (the one sign-in stores), under Jellyfin's name.
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "bruno"
    assert dbmod.user_by_jellyfin_id(db, dashed) is None
    assert dbmod.user_by_jellyfin_id(db, BRUNO_JF)["id"] == r.json()["id"]
    # The same account asked for in its plain form is already there.
    r = client.post("/api/admin/users", json={"jellyfin_id": BRUNO_JF, "budget": 5 * GB})
    assert r.status_code == 409


def test_first_sign_in_lands_on_the_added_row_and_keeps_the_budget(client, db):
    sign_in_as(client, db, ADMIN_JF, "Captain")
    added = client.post("/api/admin/users", json={"jellyfin_id": ANA_JF, "budget": 80 * GB}).json()
    client.cookies.clear()

    r = client.post("/api/login", json={"username": "ana", "password": ""})

    assert r.status_code == 200, r.text
    assert r.json()["jellyfin_id"] == ANA_JF
    rows = db.execute("SELECT id, budget_bytes FROM users WHERE jellyfin_id = ?", (ANA_JF,)).fetchall()
    assert [tuple(row) for row in rows] == [(added["id"], 80 * GB)]
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2


@pytest.mark.parametrize("jellyfin_id", [CORA_JF, "dead0000000000000000000000000000"])
def test_unknown_or_disabled_account_is_404(client, db, jellyfin_id):
    sign_in_as(client, db, ADMIN_JF, "Captain")

    r = client.post("/api/admin/users", json={"jellyfin_id": jellyfin_id, "budget": GB})

    assert r.status_code == 404
    assert dbmod.user_by_jellyfin_id(db, jellyfin_id) is None


def test_bad_id_is_refused_before_jellyfin(client, db, jellyfin):
    sign_in_as(client, db, ADMIN_JF, "Captain")

    for bad in ["../Items", "a/b", "", "x" * 10]:
        assert client.post("/api/admin/users", json={"jellyfin_id": bad, "budget": GB}).status_code == 422
    assert client.post("/api/admin/users", json={"jellyfin_id": ANA_JF, "budget": -1}).status_code == 422
    assert jellyfin.requests == []


def test_already_in_the_fleet_is_409_and_keeps_the_budget(client, db):
    sign_in_as(client, db, ADMIN_JF, "Captain")
    ana = dbmod.upsert_user(db, ANA_JF, "Ana", "guest")["id"]
    dbmod.set_budget(db, ana, 20 * GB)
    db.commit()

    r = client.post("/api/admin/users", json={"jellyfin_id": ANA_JF, "budget": 999 * GB})

    assert r.status_code == 409
    assert dbmod.get_user(db, ana)["budget_bytes"] == 20 * GB


@pytest.mark.parametrize(("mode", "detail"), [("down", JELLYFIN_DOWN), ("badkey", JELLYFIN_KEY_REJECTED)])
def test_jellyfin_unreachable_or_key_rejected(client, db, jellyfin, mode, detail):
    sign_in_as(client, db, ADMIN_JF, "Captain")
    jellyfin.mode = mode

    listed = client.get("/api/admin/jellyfin-users")
    added = client.post("/api/admin/users", json={"jellyfin_id": ANA_JF, "budget": GB})

    for r in (listed, added):
        assert r.status_code == 502
        assert r.json()["detail"] == detail
    assert dbmod.user_by_jellyfin_id(db, ANA_JF) is None


@pytest.mark.parametrize(
    ("method", "path"), [("GET", "/api/admin/jellyfin-users"), ("POST", "/api/admin/users")]
)
def test_guests_get_403_and_signed_out_callers_401(client, db, jellyfin, method, path):
    sign_in_as(client, db, ANA_JF, "Ana")
    body = {"jellyfin_id": BRUNO_JF, "budget": GB}

    assert client.request(method, path, json=body).status_code == 403
    client.cookies.clear()
    assert client.request(method, path, json=body).status_code == 401
    assert jellyfin.requests == []
    assert dbmod.user_by_jellyfin_id(db, BRUNO_JF) is None
