"""TV mode: accounts saved on a TV and Quick Connect. The fake answers with the Jellyfin 10.9+ shapes."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import device
from app.api.auth import DEVICE_COOKIE, get_jellyfin
from app.auth import SESSION_COOKIE
from app.config import settings
from app.integrations.jellyfin import JellyfinClient
from app.main import app

API_KEY = "test-api-key"
SECRET = "f" * 64
USERS = {"aaaa1111": "Ana", "bbbb2222": "Ben"}


class Server:
    def __init__(self) -> None:
        self.disabled: set[str] = set()
        self.deleted: set[str] = set()
        self.approved: str | None = None  # user id that typed the code on their phone
        self.status: dict[str, int] = {}  # path -> forced status
        self.requests: list[httpx.Request] = []

    def user(self, uid: str) -> dict:
        return {"Name": USERS[uid], "Id": uid, "Policy": {"IsDisabled": uid in self.disabled}}

    def quick_connect(self) -> dict:
        return {
            "Authenticated": self.approved is not None,
            "Secret": SECRET,
            "Code": "123456",
            "DeviceId": "spyglass-tv",
            "DeviceName": "Spyglass TV",
            "AppName": "Spyglass",
            "AppVersion": "0.1.0",
            "DateAdded": "2030-01-01T00:00:00.0000000Z",
        }

    def signed_in(self, uid: str) -> dict:
        return {"User": self.user(uid), "SessionInfo": {}, "AccessToken": "tok", "ServerId": "server1"}

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path in self.status:
            return httpx.Response(self.status[path], text="Error processing request.")
        if path == "/Users/AuthenticateByName":
            uid = next(u for u, n in USERS.items() if n == json.loads(request.content)["Username"])
            return httpx.Response(200, json=self.signed_in(uid))
        if (request.method, path) == ("POST", "/QuickConnect/Initiate"):
            return httpx.Response(200, json=self.quick_connect())
        if (request.method, path) == ("GET", "/QuickConnect/Connect"):
            if request.url.params["secret"] != SECRET:
                return httpx.Response(404)
            return httpx.Response(200, json=self.quick_connect())
        if (request.method, path) == ("POST", "/Users/AuthenticateWithQuickConnect"):
            assert json.loads(request.content) == {"Secret": SECRET}
            return httpx.Response(200, json=self.signed_in(self.approved))
        assert f'Token="{API_KEY}"' in request.headers["Authorization"]
        if path == "/UserImage":
            if request.url.params["userId"] != "aaaa1111":
                return httpx.Response(404)
            return httpx.Response(200, content=b"png", headers={"content-type": "image/png"})
        uid = path.removeprefix("/Users/")
        if uid in USERS and uid not in self.deleted:
            return httpx.Response(200, json=self.user(uid))
        return httpx.Response(404)


@pytest.fixture
def server(db, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "admin_user_ids", "")
    monkeypatch.setattr(settings, "allowed_user_ids", "")
    monkeypatch.setattr(settings, "cookie_secure", True)
    device._pending.clear()
    fake = Server()

    async def override():
        transport = httpx.MockTransport(fake.handle)
        async with JellyfinClient("http://jellyfin.test", API_KEY, transport=transport) as jf:
            yield jf

    app.dependency_overrides[get_jellyfin] = override
    yield fake
    app.dependency_overrides.clear()
    device._pending.clear()


def new_tv() -> TestClient:
    return TestClient(app, base_url="https://testserver")


def sign_in(tv: TestClient, name: str, on_tv: bool = True) -> httpx.Response:
    return tv.post("/api/login", json={"username": name, "password": "pw", "tv": on_tv})


def saved(tv: TestClient) -> list[str]:
    return [a["name"] for a in tv.get("/api/device/accounts").json()]


def user_id(tv: TestClient, name: str) -> int:
    return next(a["user_id"] for a in tv.get("/api/device/accounts").json() if a["name"] == name)


def test_tv_sign_in_saves_the_account_with_a_device_cookie(server):
    tv = new_tv()
    r = sign_in(tv, "Ana")
    cookie = next(c for c in r.headers.get_list("set-cookie") if c.startswith(f"{DEVICE_COOKIE}="))
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower() and "Secure" in cookie
    sign_in(tv, "Ben")
    sign_in(tv, "Ana")
    assert saved(tv) == ["Ana", "Ben"]


def test_sign_in_outside_tv_mode_saves_nothing(server):
    phone = new_tv()
    sign_in(phone, "Ana", on_tv=False)
    assert DEVICE_COOKIE not in phone.cookies
    assert saved(phone) == []


def test_accounts_are_per_device(server):
    tv, other = new_tv(), new_tv()
    sign_in(tv, "Ana")
    sign_in(other, "Ben")
    assert saved(tv) == ["Ana"]
    assert saved(other) == ["Ben"]
    ana = user_id(tv, "Ana")
    assert other.post("/api/device/switch", json={"user_id": ana}).status_code == 403
    assert other.delete(f"/api/device/accounts/{ana}").status_code == 404
    assert other.get(f"/api/img/device/{ana}").status_code == 404
    assert saved(tv) == ["Ana"]


def test_switch_issues_a_session_for_a_saved_account(server):
    tv = new_tv()
    sign_in(tv, "Ana")
    sign_in(tv, "Ben")
    r = tv.post("/api/device/switch", json={"user_id": user_id(tv, "Ana")})
    assert r.status_code == 200 and r.json()["name"] == "Ana"
    assert tv.get("/api/me").json()["name"] == "Ana"


def test_switch_refuses_an_unsaved_user(server):
    sign_in(new_tv(), "Ana")
    stranger = new_tv()
    r = stranger.post("/api/device/switch", json={"user_id": 1})
    assert r.status_code == 403
    assert SESSION_COOKIE not in stranger.cookies


@pytest.mark.parametrize("how", ["disabled", "deleted"])
def test_switch_refuses_and_forgets_an_account_jellyfin_no_longer_allows(server, how):
    tv = new_tv()
    sign_in(tv, "Ana")
    ana = user_id(tv, "Ana")
    tv.cookies.delete(SESSION_COOKIE)
    getattr(server, how).add("aaaa1111")
    assert tv.post("/api/device/switch", json={"user_id": ana}).status_code == 403
    assert SESSION_COOKIE not in tv.cookies
    assert saved(tv) == []


def test_switch_while_jellyfin_fails_keeps_the_account(server):
    tv = new_tv()
    sign_in(tv, "Ana")
    ana = user_id(tv, "Ana")
    server.status["/Users/aaaa1111"] = 500
    assert tv.post("/api/device/switch", json={"user_id": ana}).status_code == 502
    assert saved(tv) == ["Ana"]


def test_allow_list_still_applies(server, monkeypatch):
    tv = new_tv()
    sign_in(tv, "Ana")
    ana = user_id(tv, "Ana")
    monkeypatch.setattr(settings, "allowed_user_ids", "bbbb2222")
    assert saved(tv) == []
    assert tv.post("/api/device/switch", json={"user_id": ana}).status_code == 403
    assert tv.get(f"/api/img/device/{ana}").status_code == 404


def test_remove_forgets_the_account_and_ends_its_session(server):
    tv = new_tv()
    sign_in(tv, "Ana")
    sign_in(tv, "Ben")
    ana, ben = user_id(tv, "Ana"), user_id(tv, "Ben")
    assert tv.delete(f"/api/device/accounts/{ana}").status_code == 204
    assert tv.get("/api/me").json()["name"] == "Ben"
    assert tv.delete(f"/api/device/accounts/{ben}").status_code == 204
    assert tv.get("/api/me").status_code == 401
    assert saved(tv) == []


def test_sign_out_forgets_the_account_on_this_tv(server):
    tv = new_tv()
    sign_in(tv, "Ana")
    sign_in(tv, "Ben")
    assert tv.post("/api/logout").status_code == 204
    assert saved(tv) == ["Ana"]


def test_accounts_unused_for_180_days_expire(server, db):
    tv = new_tv()
    sign_in(tv, "Ana")
    sign_in(tv, "Ben")
    db.execute("UPDATE device_accounts SET last_used = '2000-01-01T00:00:00+00:00' WHERE user_id = 1")
    db.commit()
    assert saved(tv) == ["Ben"]
    assert tv.post("/api/device/switch", json={"user_id": 1}).status_code == 403


def test_profile_picture_only_for_saved_accounts(server):
    tv = new_tv()
    sign_in(tv, "Ana")
    sign_in(tv, "Ben")
    ana, ben = tv.get("/api/device/accounts").json()
    tv.cookies.delete(SESSION_COOKIE)
    r = tv.get(ana["image_url"])
    assert r.status_code == 200 and r.content == b"png"
    assert tv.get(ben["image_url"]).status_code == 404  # no picture: the page shows the initial
    assert new_tv().get(ana["image_url"]).status_code == 404


def test_quick_connect_happy_path(server):
    tv = new_tv()
    started = tv.post("/api/auth/quickconnect/start")
    assert started.status_code == 200
    assert started.json()["code"] == "123456"
    assert SECRET not in started.text
    assert 'Client="Spyglass"' in server.requests[-1].headers["Authorization"]
    url = f"/api/auth/quickconnect/{started.json()['pending']}"

    assert tv.get(url).json() == {"status": "waiting", "me": None}
    server.approved = "aaaa1111"
    done = tv.get(url)
    assert done.json()["status"] == "done" and done.json()["me"]["name"] == "Ana"
    assert SECRET not in done.text
    assert tv.get("/api/me").json()["name"] == "Ana"
    assert saved(tv) == ["Ana"]
    assert tv.get(url).status_code == 410  # used once

    ids = {
        r.headers["Authorization"].split('DeviceId="')[1].split('"')[0]
        for r in server.requests
        if "QuickConnect" in r.url.path
    }
    assert len(ids) == 1


def test_quick_connect_code_belongs_to_the_tv_that_asked(server):
    tv, other = new_tv(), new_tv()
    pending = tv.post("/api/auth/quickconnect/start").json()["pending"]
    other.post("/api/auth/quickconnect/start")
    server.approved = "aaaa1111"
    assert other.get(f"/api/auth/quickconnect/{pending}").status_code == 410
    assert SESSION_COOKIE not in other.cookies


def test_quick_connect_expires_after_five_minutes(server, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(device, "_now", lambda: clock[0])
    tv = new_tv()
    url = f"/api/auth/quickconnect/{tv.post('/api/auth/quickconnect/start').json()['pending']}"
    clock[0] += 299
    assert tv.get(url).status_code == 200
    clock[0] += 2
    server.approved = "aaaa1111"
    assert tv.get(url).status_code == 410
    assert SESSION_COOKIE not in tv.cookies


def test_quick_connect_forgotten_by_jellyfin_reads_as_expired(server):
    tv = new_tv()
    url = f"/api/auth/quickconnect/{tv.post('/api/auth/quickconnect/start').json()['pending']}"
    server.status["/QuickConnect/Connect"] = 404
    assert tv.get(url).status_code == 410


def test_quick_connect_jellyfin_errors(server):
    tv = new_tv()
    server.status["/QuickConnect/Initiate"] = 401
    assert tv.post("/api/auth/quickconnect/start").status_code == 409
    server.status["/QuickConnect/Initiate"] = 500
    assert tv.post("/api/auth/quickconnect/start").status_code == 502
    del server.status["/QuickConnect/Initiate"]

    url = f"/api/auth/quickconnect/{tv.post('/api/auth/quickconnect/start').json()['pending']}"
    server.approved = "aaaa1111"
    server.status["/Users/AuthenticateWithQuickConnect"] = 500
    assert tv.get(url).status_code == 502
    del server.status["/Users/AuthenticateWithQuickConnect"]
    assert tv.get(url).json()["status"] == "done"  # the same code still works after a hiccup


def test_quick_connect_enforces_the_allow_list(server, monkeypatch, db):
    monkeypatch.setattr(settings, "allowed_user_ids", "bbbb2222")
    tv = new_tv()
    url = f"/api/auth/quickconnect/{tv.post('/api/auth/quickconnect/start').json()['pending']}"
    server.approved = "aaaa1111"
    assert tv.get(url).status_code == 403
    assert SESSION_COOKIE not in tv.cookies
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    assert saved(tv) == []
