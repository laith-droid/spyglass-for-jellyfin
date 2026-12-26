import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.auth import get_jellyfin
from app.auth import SESSION_COOKIE
from app.config import settings
from app.integrations.jellyfin import JellyfinAuthError, JellyfinClient, JellyfinError, JellyfinKeyError
from app.main import app

# Fake accounts on the fake Jellyfin server: username -> (password, user id).
ACCOUNTS = {"ana": ("right-pw", "aaaa1111"), "boss": ("boss-pw", "bbbb2222")}
API_KEY = "test-api-key"


def fake_jellyfin(request: httpx.Request) -> httpx.Response:
    if request.method == "POST" and request.url.path == "/Users/AuthenticateByName":
        body = json.loads(request.content)
        account = ACCOUNTS.get(body["Username"])
        if account is None or account[0] != body["Pw"]:
            return httpx.Response(401, text="Error processing request.")
        return httpx.Response(
            200, json={"User": {"Id": account[1], "Name": body["Username"].title()}, "AccessToken": "tok"}
        )
    if f'Token="{API_KEY}"' not in request.headers.get("Authorization", ""):
        return httpx.Response(401)
    if request.url.path.startswith("/Users/"):
        uid = request.url.path.rsplit("/", 1)[-1]
        names = {v[1]: k for k, v in ACCOUNTS.items()}
        return (
            httpx.Response(200, json={"Id": uid, "Name": names[uid]}) if uid in names else httpx.Response(404)
        )
    if request.url.path == "/Items":
        term = request.url.params["searchTerm"]
        return httpx.Response(200, json={"Items": [{"Name": f"{term} (1999)", "Type": "Movie"}]})
    return httpx.Response(404)


def make_client() -> JellyfinClient:
    return JellyfinClient("http://jellyfin.test", API_KEY, transport=httpx.MockTransport(fake_jellyfin))


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "admin_user_ids", "")
    monkeypatch.setattr(settings, "allowed_user_ids", "")
    monkeypatch.setattr(settings, "cookie_secure", True)

    async def override():
        async with make_client() as jf:
            yield jf

    app.dependency_overrides[get_jellyfin] = override
    yield TestClient(app, base_url="https://testserver")
    app.dependency_overrides.clear()


def test_good_login_sets_session_cookie_and_stores_user(client, db):
    r = client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    assert r.status_code == 200
    assert r.json() == {"name": "Ana", "role": "guest", "jellyfin_id": "aaaa1111"}

    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower() and "Secure" in cookie
    assert "right-pw" not in cookie

    row = db.execute("SELECT jellyfin_id, name, role FROM users").fetchall()
    assert [tuple(x) for x in row] == [("aaaa1111", "Ana", "guest")]

    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.json() == {"name": "Ana", "role": "guest", "jellyfin_id": "aaaa1111"}


def test_second_login_reuses_the_user_row(client, db):
    for _ in range(2):
        assert client.post("/api/login", json={"username": "ana", "password": "right-pw"}).status_code == 200
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_bad_login_returns_401_and_no_cookie(client, db):
    r = client.post("/api/login", json={"username": "ana", "password": "wrong"})
    assert r.status_code == 401
    assert "set-cookie" not in r.headers
    assert "wrong" not in r.text
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_unknown_user_returns_401(client):
    assert client.post("/api/login", json={"username": "nobody", "password": "x"}).status_code == 401


def test_me_without_cookie_returns_401(client):
    assert client.get("/api/me").status_code == 401


def test_server_address_needs_a_session(client, monkeypatch):
    monkeypatch.setattr(settings, "jellyfin_public_url", "https://watch.example.invalid")
    r = client.get("/api/me/server")
    assert r.status_code == 401
    assert "watch.example.invalid" not in r.text


def test_server_address_is_the_public_jellyfin_url(client, monkeypatch):
    monkeypatch.setattr(settings, "jellyfin_public_url", "https://watch.example.invalid/")
    client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    assert client.get("/api/me/server").json() == {"url": "https://watch.example.invalid"}


def test_server_address_falls_back_to_jellyfin_url(client, monkeypatch):
    monkeypatch.setattr(settings, "jellyfin_public_url", "")
    monkeypatch.setattr(settings, "jellyfin_url", "http://jellyfin.example.invalid")
    client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    assert client.get("/api/me/server").json() == {"url": "http://jellyfin.example.invalid"}


def test_me_with_tampered_cookie_returns_401(client):
    client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    value = client.cookies[SESSION_COOKIE]
    client.cookies.set(SESSION_COOKIE, value[:-2] + ("AA" if not value.endswith("AA") else "BB"))
    assert client.get("/api/me").status_code == 401


def test_cookie_signed_with_other_secret_is_rejected(client, monkeypatch):
    client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    monkeypatch.setattr(settings, "session_secret", "another-secret")
    assert client.get("/api/me").status_code == 401


def test_logout_clears_the_session(client):
    client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    r = client.post("/api/logout")
    assert r.status_code == 204
    assert f'{SESSION_COOKIE}=""' in r.headers["set-cookie"] or "Max-Age=0" in r.headers["set-cookie"]
    assert client.get("/api/me").status_code == 401


def test_admin_role_comes_from_admin_user_ids(client, monkeypatch, db):
    monkeypatch.setattr(settings, "admin_user_ids", " zzzz9999 , BBBB2222 ")
    assert (
        client.post("/api/login", json={"username": "boss", "password": "boss-pw"}).json()["role"] == "admin"
    )
    assert client.get("/api/me").json()["role"] == "admin"
    assert db.execute("SELECT role FROM users WHERE jellyfin_id = 'bbbb2222'").fetchone()[0] == "admin"


def test_user_not_in_admin_user_ids_is_guest(client, monkeypatch):
    monkeypatch.setattr(settings, "admin_user_ids", "bbbb2222")
    assert (
        client.post("/api/login", json={"username": "ana", "password": "right-pw"}).json()["role"] == "guest"
    )
    assert client.get("/api/me").json()["role"] == "guest"


def test_removing_an_admin_id_takes_effect_without_new_login(client, monkeypatch):
    monkeypatch.setattr(settings, "admin_user_ids", "bbbb2222")
    client.post("/api/login", json={"username": "boss", "password": "boss-pw"})
    monkeypatch.setattr(settings, "admin_user_ids", "")
    assert client.get("/api/me").json()["role"] == "guest"


def test_empty_allowed_list_lets_everyone_in(client):
    assert client.post("/api/login", json={"username": "ana", "password": "right-pw"}).status_code == 200
    assert client.get("/api/me").status_code == 200


def test_listed_user_gets_in_ignoring_case_and_dashes(client, monkeypatch):
    monkeypatch.setattr(settings, "allowed_user_ids", " zzzz9999 , AAAA-1111 ")
    assert client.post("/api/login", json={"username": "ana", "password": "right-pw"}).status_code == 200
    assert client.get("/api/me").status_code == 200


def test_admin_always_gets_in(client, monkeypatch):
    monkeypatch.setattr(settings, "allowed_user_ids", "aaaa1111")
    monkeypatch.setattr(settings, "admin_user_ids", "BBBB2222")
    r = client.post("/api/login", json={"username": "boss", "password": "boss-pw"})
    assert r.status_code == 200 and r.json()["role"] == "admin"
    assert client.get("/api/me").status_code == 200


def test_unlisted_user_is_refused_without_row_or_cookie(client, monkeypatch, db):
    monkeypatch.setattr(settings, "allowed_user_ids", "bbbb2222")
    r = client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    assert r.status_code == 403
    assert r.json()["detail"] == "This is the test version. Use your usual Spyglass link."
    assert "set-cookie" not in r.headers
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_session_from_before_the_list_stops_working(client, monkeypatch):
    client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    assert client.get("/api/me").status_code == 200
    monkeypatch.setattr(settings, "allowed_user_ids", "bbbb2222")
    assert client.get("/api/me").status_code == 401


def test_login_refused_without_session_secret(client, monkeypatch, db):
    monkeypatch.setattr(settings, "session_secret", "")
    r = client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    assert r.status_code == 503
    assert "set-cookie" not in r.headers


def test_jellyfin_down_returns_502(client):
    def down(_request):
        raise httpx.ConnectError("refused")

    async def override():
        async with JellyfinClient("http://jellyfin.test", API_KEY, transport=httpx.MockTransport(down)) as jf:
            yield jf

    app.dependency_overrides[get_jellyfin] = override
    r = client.post("/api/login", json={"username": "ana", "password": "right-pw"})
    assert r.status_code == 502
    assert "right-pw" not in r.text


def test_wrong_password_and_rejected_key_are_different_errors():
    async def run():
        async with make_client() as jf:
            # A guest's wrong password: their problem, not the key's.
            with pytest.raises(JellyfinAuthError):
                await jf.authenticate_by_name("ana", "nope")
        wrong_key = JellyfinClient(
            "http://jellyfin.test", "old-key", transport=httpx.MockTransport(fake_jellyfin)
        )
        async with wrong_key as jf:
            # The guest's own sign-in does not use the key, so it still works.
            assert (await jf.authenticate_by_name("ana", "right-pw"))["Id"] == "aaaa1111"
            with pytest.raises(JellyfinKeyError) as err:
                await jf.search_items("aaaa1111", "Heat")
            assert "old-key" not in str(err.value)

    asyncio.run(run())


def test_wrong_password_still_says_wrong_username_or_password(client):
    r = client.post("/api/login", json={"username": "ana", "password": "nope"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Wrong username or password"
    assert "nope" not in r.text


def test_jellyfin_client_calls():
    async def run():
        async with make_client() as jf:
            assert (await jf.authenticate_by_name("ana", "right-pw"))["Id"] == "aaaa1111"
            with pytest.raises(JellyfinAuthError):
                await jf.authenticate_by_name("ana", "nope")
            assert (await jf.get_user("bbbb2222"))["Name"] == "boss"
            with pytest.raises(JellyfinError):
                await jf.get_user("missing")
            assert (await jf.search_items("aaaa1111", "Heat"))[0]["Name"] == "Heat (1999)"

    asyncio.run(run())
