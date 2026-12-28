import json
import os
import re
import stat
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import background, setup_store
from app.api import setup
from app.config import Settings, settings
from app.main import app

EXAMPLE_ENV = Path(__file__).resolve().parents[2] / ".env.example"
FOLDERS = [{"id": 1, "path": "/media/movies"}, {"id": 2, "path": "/media/guest/movies"}]
PROFILES = [{"id": 4, "name": "HD-1080p"}, {"id": 7, "name": "Ultra-HD"}]
CHOICE = {
    "guest_root": "/media/guest/movies",
    "main_root": "/media/movies",
    "guest_profile": 4,
    "main_profile": 7,
}
FINISH = {
    "jellyfin_public_url": "https://jellyfin.example.com",
    "spyglass_url": "https://spyglass.example.com",
    "timezone": "Europe/Paris",
    "radarr": CHOICE,
    "sonarr": CHOICE,
}


class FakeServers:
    """Jellyfin, Radarr, Sonarr and Seerr behind one transport, told apart by host name."""

    def __init__(self) -> None:
        self.keys = {"old-key": "Other app"}
        self.sessions: set[str] = set()
        self.key_status = 204

    def __call__(self, r: httpx.Request) -> httpx.Response:
        return getattr(self, r.url.host.split(".")[0])(r)

    def jellyfin(self, r: httpx.Request) -> httpx.Response:
        path, auth = r.url.path, r.headers.get("Authorization", "")
        if path == "/System/Info/Public":
            return httpx.Response(
                200, json={"ProductName": "Jellyfin Server", "ServerName": "Den", "Version": "10.11.0"}
            )
        if path == "/Users/AuthenticateByName":
            body = json.loads(r.content)
            if body["Pw"] != "right":
                return httpx.Response(401)
            token = f"token-{len(self.sessions)}-{body['Username']}"
            self.sessions.add(token)
            policy = {"IsAdministrator": body["Username"] == "boss"}
            user = {"Id": "BBBB2222", "Name": body["Username"].title(), "Policy": policy}
            return httpx.Response(200, json={"User": user, "AccessToken": token})
        token = next((t for t in self.sessions if f'Token="{t}"' in auth), None)
        if token is None:
            return httpx.Response(401)
        if path == "/Sessions/Logout":
            self.sessions.discard(token)
            return httpx.Response(204)
        if path == "/Auth/Keys" and r.method == "POST":
            if self.key_status == 204:
                self.keys["new-key"] = r.url.params["app"]
            return httpx.Response(self.key_status)
        if path.startswith("/Auth/Keys/") and r.method == "DELETE":
            return httpx.Response(204 if self.keys.pop(path.rsplit("/", 1)[-1], None) else 404)
        if path == "/Auth/Keys":
            return httpx.Response(
                200, json={"Items": [{"AccessToken": k, "AppName": a} for k, a in self.keys.items()]}
            )
        return httpx.Response(404)

    def _arr(self, r: httpx.Request, name: str) -> httpx.Response:
        if r.headers.get("X-Api-Key") != "arr-key":
            return httpx.Response(401)
        answers = {
            "/api/v3/system/status": {"appName": name, "version": "5.0"},
            "/api/v3/rootfolder": FOLDERS,
            "/api/v3/qualityprofile": PROFILES,
        }
        assert r.method == "GET", "setup must never change anything in Radarr or Sonarr"
        return httpx.Response(200, json=answers[r.url.path])

    def radarr(self, r: httpx.Request) -> httpx.Response:
        return self._arr(r, "Radarr")

    def sonarr(self, r: httpx.Request) -> httpx.Response:
        return self._arr(r, "Sonarr")

    def seerr(self, r: httpx.Request) -> httpx.Response:
        ok = r.headers.get("X-Api-Key") == "seerr-key"
        return httpx.Response(200 if ok else 403, json={"id": 1})

    def web(self, _r: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>hello</html>")


@pytest.fixture
def servers(monkeypatch):
    fake = FakeServers()
    monkeypatch.setattr(setup, "transport", httpx.MockTransport(fake))
    return fake


@pytest.fixture
def started(monkeypatch):
    starts: list[None] = []
    monkeypatch.setattr(background, "start", lambda: starts.append(None))
    return starts


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    """An app nobody has configured: built-in defaults only, put back after the test."""
    before, was_set = dict(settings.__dict__), set(settings.model_fields_set)
    for name in [n for n in os.environ if n.startswith("GL_")]:
        monkeypatch.delenv(name)
    clean = Settings(_env_file=None)
    settings.__dict__.update(clean.__dict__)
    settings.__dict__["database_path"] = tmp_path / "data" / "app.sqlite3"
    settings.__dict__["guest_drive_path"] = tmp_path
    settings.model_fields_set.clear()
    monkeypatch.setattr(setup, "WRONG_CODE_DELAY", 0)
    setup.wizard.announce()
    yield
    settings.__dict__.update(before)
    settings.model_fields_set.clear()
    settings.model_fields_set.update(was_set)
    setup.wizard.__init__()


@pytest.fixture
def client(fresh, servers, started):
    return TestClient(app, base_url="https://testserver", headers={"X-Setup-Code": setup.wizard.code})


def connect(client, *, jellyfin=True, arrs=("radarr", "sonarr")):
    if jellyfin:
        body = {"url": "http://jellyfin.test:8096/", "username": "boss", "password": "right"}
        assert client.post("/api/setup/jellyfin", json=body).status_code == 200
    for kind in arrs:
        r = client.post(f"/api/setup/arr/{kind}", json={"url": f"http://{kind}.test", "api_key": " arr-key "})
        assert r.status_code == 200, r.text


def test_the_whole_setup(client, servers, started):
    assert client.get("/api/setup").json() == {"needed": True}
    connect(client)
    r = client.post("/api/setup/finish", json=FINISH)
    assert r.status_code == 200, r.text
    assert r.json() == {"guest_drive_online": True, "notifications": True}

    assert client.get("/api/setup").json() == {"needed": False}
    assert started == [None]
    assert settings.jellyfin_url == "http://jellyfin.test:8096"
    assert settings.jellyfin_api_key == "new-key"
    assert settings.admin_ids() == {"bbbb2222"}
    assert settings.radarr_guest_root_folder == "/media/guest/movies"
    assert settings.sonarr_main_quality_profile_id == 7
    assert settings.cookie_secure is True
    assert servers.sessions == set(), "the administrator's Jellyfin session is signed out"
    assert stat.S_IMODE(setup_store.path().stat().st_mode) == 0o600


def test_finish_says_when_a_guest_folder_is_not_accessible(client, monkeypatch):
    settings.__dict__["guest_drive_path"] = None
    connect(client)
    monkeypatch.setitem(FOLDERS[1], "accessible", False)
    r = client.post("/api/setup/finish", json=FINISH)
    assert r.status_code == 200, r.text
    assert r.json()["guest_drive_online"] is False


def test_saved_settings_survive_a_restart(client):
    connect(client)
    client.post("/api/setup/finish", json=FINISH)
    restarted = Settings(_env_file=None, database_path=settings.database_path)
    assert setup_store.needed(restarted)
    setup_store.load(restarted)
    assert not setup_store.needed(restarted)
    assert restarted.session_secret == settings.session_secret
    assert restarted.timezone == "Europe/Paris"


def test_nothing_secret_reaches_the_browser_or_the_log(client, caplog):
    seen = []
    client.event_hooks["response"].append(lambda r: seen.append(r.read().decode()))
    connect(client)
    client.post("/api/setup/finish", json=FINISH)
    text = " ".join(seen) + caplog.text
    for secret in ("right", "arr-key", "new-key", "token-0-boss", settings.session_secret):
        assert secret not in text.replace("copyright", "")


@pytest.mark.parametrize("code", [None, "", "0000-0000-0000-0000", "é"])
@pytest.mark.parametrize("path", ["code", "jellyfin", "arr/radarr", "seerr", "finish"])
def test_every_step_needs_the_code(client, code, path):
    headers = {} if code is None else {"X-Setup-Code": code.encode()}
    bare = TestClient(app, base_url="https://testserver")
    assert bare.post(f"/api/setup/{path}", json={}, headers=headers).status_code == 401


def test_the_code_may_be_typed_loosely(client):
    typed = setup.wizard.code.lower().replace("-", " ")
    assert client.post("/api/setup/code", headers={"X-Setup-Code": typed}).status_code == 204


def test_setup_is_closed_once_configured(client):
    connect(client)
    client.post("/api/setup/finish", json=FINISH)
    for path in ("code", "jellyfin", "arr/radarr", "seerr", "finish"):
        assert client.post(f"/api/setup/{path}", json={}).status_code == 404


def test_an_install_configured_by_environment_never_opens_setup(fresh, monkeypatch):
    for field in ("jellyfin_url", "jellyfin_api_key", "session_secret", "admin_user_ids"):
        monkeypatch.setitem(settings.__dict__, field, "x")
    bare = TestClient(app, base_url="https://testserver")
    assert bare.get("/api/setup").json() == {"needed": False}
    r = bare.post("/api/setup/code", headers={"X-Setup-Code": setup.wizard.code})
    assert r.status_code == 404


def test_only_a_jellyfin_administrator_can_set_up(client, servers):
    body = {"url": "http://jellyfin.test", "username": "ana", "password": "right"}
    r = client.post("/api/setup/jellyfin", json=body)
    assert (r.status_code, r.json()["detail"]) == (403, "That account is not a Jellyfin administrator")
    assert servers.sessions == set()
    r = client.post("/api/setup/jellyfin", json=body | {"username": "boss", "password": "wrong"})
    assert r.status_code == 400
    r = client.post("/api/setup/jellyfin", json=body | {"url": "http://web.test"})
    assert r.status_code == 502


def test_connecting_jellyfin_again_ends_the_first_session(client, servers):
    connect(client, arrs=())
    connect(client, arrs=())
    assert len(servers.sessions) == 1


def test_arr_mistakes_are_named(client):
    def post(kind, url, key="arr-key"):
        r = client.post(f"/api/setup/arr/{kind}", json={"url": url, "api_key": key})
        return r.status_code, r.json()["detail"]

    assert post("radarr", "http://sonarr.test") == (400, "That address is Sonarr, not Radarr")
    assert post("radarr", "http://radarr.test", "nope") == (400, "Radarr did not accept that API key")
    assert post("sonarr", "http://web.test")[0] == 502
    assert post("radarr", "http://radarr.test", "clé")[0] == 400


@pytest.mark.parametrize(
    "url", ["radarr.test", "file:///etc/passwd", "http://", "http://a:b@radarr.test", "http://r.test/?a=1"]
)
def test_only_plain_web_addresses(client, url):
    assert client.post("/api/setup/arr/radarr", json={"url": url, "api_key": "k"}).status_code == 422


def test_seerr_is_optional_but_checked(client):
    bad = {"url": "http://seerr.test", "api_key": "nope"}
    assert client.post("/api/setup/seerr", json=bad).status_code == 502
    connect(client)
    assert client.post("/api/setup/finish", json=FINISH | {"use_seerr": True}).status_code == 409
    assert client.post("/api/setup/seerr", json=bad | {"api_key": "seerr-key"}).status_code == 204
    assert client.post("/api/setup/finish", json=FINISH | {"use_seerr": True}).status_code == 200
    assert settings.seerr_api_key == "seerr-key"


@pytest.mark.parametrize(
    "change",
    [
        {"guest_root": "/media/movies"},
        {"guest_root": "/somewhere/else"},
        {"guest_profile": 99},
    ],
)
def test_choices_are_checked(client, change):
    connect(client)
    assert client.post("/api/setup/finish", json=FINISH | {"radarr": CHOICE | change}).status_code == 400
    assert setup_store.needed()


@pytest.mark.parametrize(
    ("guest", "main"),
    [("/media/guest", "/media"), ("/media", "/media/movies"), ("D:\\tv\\guest", "D:\\tv"), ("/m/", "/m")],
)
def test_guest_and_main_folders_must_be_separate(client, monkeypatch, guest, main):
    monkeypatch.setitem(globals(), "FOLDERS", [{"id": 1, "path": guest}, {"id": 2, "path": main}])
    connect(client)
    choice = CHOICE | {"guest_root": guest, "main_root": main}
    r = client.post("/api/setup/finish", json=FINISH | {"radarr": choice, "sonarr": choice})
    assert (r.status_code, "must be separate" in r.json()["detail"]) == (400, True)


def test_steps_cannot_be_skipped(client):
    assert client.post("/api/setup/finish", json=FINISH).json()["detail"] == "Connect Jellyfin first"
    connect(client, arrs=("radarr",))
    assert client.post("/api/setup/finish", json=FINISH).json()["detail"] == "Connect Sonarr first"


def test_plain_http_can_still_sign_in_but_has_no_notifications(client):
    connect(client)
    r = client.post("/api/setup/finish", json=FINISH | {"spyglass_url": "http://192.0.2.10:8000"})
    assert r.json()["notifications"] is False
    assert settings.cookie_secure is False


def test_a_forced_secure_cookie_refuses_plain_http(client, servers, started, monkeypatch):
    connect(client)
    plain = FINISH | {"spyglass_url": "http://192.0.2.10:8000"}
    with monkeypatch.context() as forced:
        # As GL_COOKIE_SECURE=true in the environment would.
        forced.setattr(settings, "cookie_secure", True)
        r = client.post("/api/setup/finish", json=plain)
        assert (r.status_code, "GL_COOKIE_SECURE" in r.json()["detail"]) == (409, True)
    assert setup_store.needed() and not setup_store.path().exists() and started == []
    assert servers.keys == {"old-key": "Other app"}


def test_the_example_env_file_has_no_comment_after_a_value():
    # Not every env file reader drops a comment after a value, above all after an empty one.
    lines = EXAMPLE_ENV.read_text(encoding="utf-8").splitlines()
    keys = [line for line in lines if re.match(r"\s*(#\s*)?(export\s+)?GL_\w+\s*=", line)]
    assert keys, "the file was read"
    assert [line for line in keys if "#" in line.split("=", 1)[1]] == []


def test_the_example_env_file_leaves_cookie_and_time_zone_to_the_wizard(fresh):
    loaded = Settings(_env_file=EXAMPLE_ENV)
    assert "jellyfin_url" in loaded.model_fields_set, "the file was read"
    assert not {"cookie_secure", "timezone"} & loaded.model_fields_set


def test_a_refused_api_key_changes_nothing(client, servers, started):
    connect(client)
    servers.key_status = 500
    assert client.post("/api/setup/finish", json=FINISH).status_code == 502
    assert setup_store.needed() and not setup_store.path().exists() and started == []


def test_an_unwritable_data_folder_is_explained_and_leaves_no_key(client, servers, monkeypatch, started):
    connect(client)
    with monkeypatch.context() as broken:
        broken.setattr(setup_store, "save", lambda _v: (_ for _ in ()).throw(PermissionError()))
        for _ in range(2):
            r = client.post("/api/setup/finish", json=FINISH)
            assert (r.status_code, "data folder" in r.json()["detail"]) == (500, True)
            assert servers.keys == {"old-key": "Other app"}
    assert setup_store.needed() and started == []

    assert client.post("/api/setup/finish", json=FINISH).status_code == 200
    assert servers.keys == {"old-key": "Other app", "new-key": "Spyglass"}


def test_an_install_without_an_admin_keeps_running_as_before(fresh, started, monkeypatch):
    for field in ("jellyfin_url", "jellyfin_api_key", "session_secret"):
        monkeypatch.setitem(settings.__dict__, field, "x")
    with TestClient(app, base_url="https://testserver") as running:
        assert running.get("/api/setup").json() == {"needed": False}
    assert started == [None]


def test_the_environment_wins_and_a_clash_is_named(client, monkeypatch):
    cfg = Settings(_env_file=None, radarr_url="http://from-env", radarr_api_key="", cookie_secure=False)
    setup_store.apply({"radarr_url": "http://saved", "radarr_api_key": "k", "cookie_secure": True}, cfg)
    assert (cfg.radarr_url, cfg.radarr_api_key, cfg.cookie_secure) == ("http://from-env", "k", False)

    connect(client)
    monkeypatch.setattr(settings, "radarr_url", "http://from-env")
    r = client.post("/api/setup/finish", json=FINISH)
    assert (r.status_code, "GL_RADARR_URL" in r.json()["detail"]) == (409, True)


@pytest.mark.parametrize("content", ["not json", "[]", '{"timezone": 5, "unknown": 1}'])
def test_a_broken_saved_file_does_not_stop_the_app(fresh, content):
    setup_store.path().parent.mkdir(parents=True)
    setup_store.path().write_text(content)
    setup_store.load()
    assert setup_store.needed() and settings.timezone == "UTC"


def test_vapid_keys_are_usable():
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from py_vapid import Vapid

    public, private = setup.vapid_keys()
    loaded = Vapid.from_string(private)
    raw = loaded.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    assert setup.base64_encode(raw).decode() == public
