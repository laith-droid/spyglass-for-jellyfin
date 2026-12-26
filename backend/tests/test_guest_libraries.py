"""Giving someone space also lets their Jellyfin account see the guest libraries (never takes it away)."""

import copy
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.auth import get_jellyfin
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.jellyfin import JellyfinClient
from app.library_access import FAILED, MISSING
from app.main import app

GB = 10**9
API_KEY = "test-api-key"
ADMIN_JF = "ad000000000000000000000000000001"
ANA_JF = "a0000000000000000000000000000001"
BRUNO_JF = "b0000000000000000000000000000002"
MOVIE_ROOT = "/data/media/guest/movies"
TV_ROOT = "/data/media/guest/tv/"  # a trailing slash must not matter

MAIN_LIB = "11111111111111111111111111111111"
GUEST_MOVIES = "22222222222222222222222222222222"
GUEST_TV = "33333333333333333333333333333333"
LOOKALIKE = "44444444444444444444444444444444"

FOLDERS = [
    {"Name": "Movies", "ItemId": MAIN_LIB, "Locations": ["/data/media/movies"]},
    {"Name": "Guest films", "ItemId": GUEST_MOVIES, "Locations": ["/data/media/guest/movies"]},
    {"Name": "Guest shows", "ItemId": GUEST_TV, "Locations": ["/data/media/guest/tv/Shows"]},
    # Same name prefix as a guest root, but another folder: never granted.
    {"Name": "Guest films 2", "ItemId": LOOKALIKE, "Locations": ["/data/media/guest/movies2"]},
]

# A policy with the extra fields Jellyfin sends; every one of them must come back unchanged.
POLICY = {
    "IsAdministrator": False,
    "IsDisabled": False,
    "MaxParentalRating": 12,
    "BlockedTags": ["horror"],
    "EnableAllFolders": False,
    "EnabledFolders": [MAIN_LIB],
    "EnableContentDeletion": False,
    "RemoteClientBitrateLimit": 8000000,
    "AuthenticationProviderId": "Jellyfin.Server.Implementations.Users.DefaultAuthenticationProvider",
    "SyncPlayAccess": "CreateAndJoinGroups",
}


class FakeJellyfin:
    """Libraries, users and policy updates. `mode`: "down" refuses connections, "ignore" accepts a
    policy update but keeps the old one, "postfail" answers the update with 500."""

    def __init__(self) -> None:
        self.mode = "ok"
        self.requests: list[httpx.Request] = []
        self.policies = {ANA_JF: copy.deepcopy(POLICY), ADMIN_JF: {**POLICY, "IsAdministrator": True}}

    @property
    def posted(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests if r.method == "POST"]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.mode == "down":
            raise httpx.ConnectError("refused")
        if f'Token="{API_KEY}"' not in request.headers.get("Authorization", ""):
            return httpx.Response(401)
        path = request.url.path
        if request.method == "GET" and path == "/Library/VirtualFolders":
            return httpx.Response(200, json=FOLDERS)
        parts = path.strip("/").split("/")
        if len(parts) >= 2 and parts[0] == "Users" and parts[1] in self.policies:
            uid = parts[1]
            if request.method == "GET" and len(parts) == 2:
                return httpx.Response(200, json={"Id": uid, "Name": uid[:3], "Policy": self.policies[uid]})
            if request.method == "POST" and parts[2:] == ["Policy"]:
                if self.mode == "postfail":
                    return httpx.Response(500)
                if self.mode != "ignore":
                    self.policies[uid] = json.loads(request.content)
                return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture
def jellyfin():
    return FakeJellyfin()


@pytest.fixture
def client(db, jellyfin, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "admin_user_ids", ADMIN_JF)
    monkeypatch.setattr(settings, "radarr_guest_root_folder", MOVIE_ROOT)
    monkeypatch.setattr(settings, "sonarr_guest_root_folder", TV_ROOT)

    async def override():
        async with JellyfinClient(
            "http://jellyfin.test", API_KEY, transport=httpx.MockTransport(jellyfin)
        ) as jf:
            yield jf

    app.dependency_overrides[get_jellyfin] = override
    yield TestClient(app, base_url="https://testserver")
    app.dependency_overrides.clear()


def sign_in_as(client, db, jellyfin_id: str) -> int:
    role = "admin" if jellyfin_id == ADMIN_JF else "guest"
    uid = dbmod.upsert_user(db, jellyfin_id, jellyfin_id[:3], role)["id"]
    db.commit()
    client.cookies.set(SESSION_COOKIE, make_session(uid))
    return uid


def fleet_user(db, jellyfin_id: str) -> int:
    uid = dbmod.upsert_user(db, jellyfin_id, jellyfin_id[:3], "guest")["id"]
    db.commit()
    return uid


def test_saving_space_adds_only_the_guest_libraries_and_keeps_every_other_field(client, db, jellyfin):
    sign_in_as(client, db, ADMIN_JF)
    ana = fleet_user(db, ANA_JF)

    r = client.put(f"/api/admin/users/{ana}/budget", json={"budget": 50 * GB})

    assert r.status_code == 200, r.text
    assert r.json() == {"guest_libraries": True, "warning": ""}
    [sent] = jellyfin.posted
    # The whole policy goes back as it was read, with only the missing guest library ids added.
    assert sent == {**POLICY, "EnabledFolders": [MAIN_LIB, GUEST_MOVIES, GUEST_TV]}
    assert LOOKALIKE not in sent["EnabledFolders"]
    assert [r.url.path for r in jellyfin.requests if r.method == "POST"] == [f"/Users/{ANA_JF}/Policy"]


def test_nothing_is_posted_when_access_is_already_there(client, db, jellyfin):
    sign_in_as(client, db, ADMIN_JF)
    ana = fleet_user(db, ANA_JF)
    # Already there, in Jellyfin's dashed form.
    dashed = f"{GUEST_TV[:8]}-{GUEST_TV[8:12]}-{GUEST_TV[12:16]}-{GUEST_TV[16:20]}-{GUEST_TV[20:]}"
    jellyfin.policies[ANA_JF]["EnabledFolders"] = [GUEST_MOVIES, dashed]

    r = client.put(f"/api/admin/users/{ana}/budget", json={"budget": 50 * GB})

    assert r.json() == {"guest_libraries": True, "warning": ""}
    assert jellyfin.posted == []


def test_nothing_is_posted_with_all_folders_enabled(client, db, jellyfin):
    sign_in_as(client, db, ADMIN_JF)
    ana = fleet_user(db, ANA_JF)
    jellyfin.policies[ANA_JF] = {**POLICY, "EnableAllFolders": True, "EnabledFolders": []}

    assert client.put(f"/api/admin/users/{ana}/budget", json={"budget": GB}).json()["guest_libraries"] is True
    assert jellyfin.posted == []


def test_a_budget_of_zero_never_touches_jellyfin(client, db, jellyfin):
    sign_in_as(client, db, ADMIN_JF)
    ana = fleet_user(db, ANA_JF)
    jellyfin.policies[ANA_JF]["EnabledFolders"] = [MAIN_LIB, GUEST_MOVIES, GUEST_TV]

    r = client.put(f"/api/admin/users/{ana}/budget", json={"budget": 0})

    assert r.json() == {"guest_libraries": None, "warning": ""}
    assert jellyfin.requests == []
    assert jellyfin.policies[ANA_JF]["EnabledFolders"] == [MAIN_LIB, GUEST_MOVIES, GUEST_TV]


@pytest.mark.parametrize("mode", ["down", "postfail", "ignore"])
def test_a_jellyfin_failure_keeps_the_budget_and_says_so(client, db, jellyfin, mode):
    sign_in_as(client, db, ADMIN_JF)
    ana = fleet_user(db, ANA_JF)
    jellyfin.mode = mode

    r = client.put(f"/api/admin/users/{ana}/budget", json={"budget": 50 * GB})

    assert r.status_code == 200, r.text
    assert r.json() == {"guest_libraries": False, "warning": FAILED}
    assert FAILED == (
        "Space saved, but the guest libraries could not be turned on in Jellyfin. Try saving again."
    )
    assert dbmod.get_user(db, ana)["budget_bytes"] == 50 * GB


def test_no_library_inside_a_guest_root_is_a_failure_not_a_guess(client, db, jellyfin, monkeypatch):
    sign_in_as(client, db, ADMIN_JF)
    ana = fleet_user(db, ANA_JF)
    # Only a lookalike path exists for this root: nothing may be granted.
    monkeypatch.setattr(settings, "radarr_guest_root_folder", "/data/media/guest/movi")

    r = client.put(f"/api/admin/users/{ana}/budget", json={"budget": 50 * GB})

    assert r.json() == {"guest_libraries": False, "warning": MISSING}
    assert jellyfin.posted == []


def test_add_account_turns_on_the_guest_libraries(client, db, jellyfin):
    sign_in_as(client, db, ADMIN_JF)

    r = client.post("/api/admin/users", json={"jellyfin_id": ANA_JF, "budget": 80 * GB})

    assert r.status_code == 201, r.text
    assert (r.json()["guest_libraries"], r.json()["warning"]) == (True, "")
    assert jellyfin.posted == [{**POLICY, "EnabledFolders": [MAIN_LIB, GUEST_MOVIES, GUEST_TV]}]


def test_add_account_keeps_the_row_when_jellyfin_refuses_the_policy(client, db, jellyfin):
    sign_in_as(client, db, ADMIN_JF)
    jellyfin.mode = "postfail"

    r = client.post("/api/admin/users", json={"jellyfin_id": ANA_JF, "budget": 80 * GB})

    assert r.status_code == 201, r.text
    assert r.json()["warning"] == FAILED
    assert dbmod.user_by_jellyfin_id(db, ANA_JF)["budget_bytes"] == 80 * GB


def test_a_guest_gets_403_and_nothing_is_posted(client, db, jellyfin):
    sign_in_as(client, db, ANA_JF)
    other = fleet_user(db, BRUNO_JF)

    assert client.put(f"/api/admin/users/{other}/budget", json={"budget": 50 * GB}).status_code == 403
    assert client.post("/api/admin/users", json={"jellyfin_id": ADMIN_JF, "budget": GB}).status_code == 403
    assert jellyfin.requests == []
