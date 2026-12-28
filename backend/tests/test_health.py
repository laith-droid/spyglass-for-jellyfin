import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app import guest_storage, news
from app.config import Settings, settings
from app.guest_storage import storage
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app

MOVIES, TV = "/media/guest/movies", "/media/guest/tv"


class Servers:
    """Radarr and Sonarr answering `/rootfolder`, told apart by host name."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.down: set[str] = set()
        self.folders = {
            "radarr": [{"id": 1, "path": "/media/movies"}, {"id": 2, "path": MOVIES, "accessible": True}],
            "sonarr": [{"id": 1, "path": TV + "/", "accessible": True}],
        }

    def __call__(self, r: httpx.Request) -> httpx.Response:
        name = r.url.host.split(".")[0]
        assert (r.method, r.url.path) == ("GET", "/api/v3/rootfolder")
        self.calls.append(name)
        if name in self.down:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json=self.folders[name])


@pytest.fixture
def servers(monkeypatch):
    fake = Servers()
    for name, value in {
        "guest_drive_path": None,
        "radarr_url": "http://radarr.test",
        "sonarr_url": "http://sonarr.test",
        "radarr_guest_root_folder": MOVIES,
        "sonarr_guest_root_folder": TV,
    }.items():
        monkeypatch.setattr(settings, name, value)
    for client in (RadarrClient, SonarrClient):
        real = client.from_settings.__func__

        def patched(cls, *args, _real=real, **kwargs):
            return _real(cls, *args, **{"transport": httpx.MockTransport(fake), **kwargs})

        monkeypatch.setattr(client, "from_settings", classmethod(patched))
    return fake


def refresh(max_age: float = 0) -> bool | None:
    return asyncio.run(storage.refresh(max_age))


def health(query: str = "") -> bool | None:
    r = TestClient(app).get("/api/health" + query)
    assert r.status_code == 200 and r.json()["ok"] is True
    return r.json()["guest_drive_online"]


def test_health_reports_a_missing_mount(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "guest_drive_path", tmp_path / "missing")
    assert health() is False
    monkeypatch.setattr(settings, "guest_drive_path", tmp_path)
    assert health() is True


@pytest.mark.parametrize("blank", ["", "  "])
def test_a_blank_path_is_unset_not_the_current_folder(blank, monkeypatch):
    monkeypatch.setenv("GL_GUEST_DRIVE_PATH", blank)
    assert Settings(_env_file=None).guest_drive_path is None


def test_plain_health_never_calls_the_servers(servers):
    assert health() is None, "not known yet"
    assert servers.calls == []


def test_live_health_asks_both_servers_at_most_once_a_minute(servers, monkeypatch):
    assert health("?live=true") is True
    assert sorted(servers.calls) == ["radarr", "sonarr"]
    servers.folders["sonarr"][0]["accessible"] = False
    assert health("?live=true") is True, "still the shared answer"
    assert len(servers.calls) == 2

    monkeypatch.setattr(guest_storage, "LIVE_SECONDS", 0)
    monkeypatch.setattr("app.api.health.LIVE_SECONDS", 0)
    assert health("?live=true") is False
    assert health() is False, "the plain check shares it"


def test_only_the_guest_folder_counts(servers):
    servers.folders["radarr"][0]["accessible"] = False  # the main library's folder
    assert refresh() is True


def test_an_unreachable_server_keeps_the_last_answer(servers):
    servers.down = {"radarr", "sonarr"}
    assert refresh() is None
    servers.down = set()
    servers.folders["radarr"][1]["accessible"] = False
    assert refresh() is False
    servers.down = {"radarr"}
    assert refresh() is False
    servers.down = set()
    servers.folders["radarr"][1]["accessible"] = True
    assert refresh() is True
    servers.down = {"radarr", "sonarr"}
    assert refresh() is True


def test_a_folder_the_server_does_not_list_is_not_called_offline(servers):
    servers.folders["radarr"] = [{"id": 1, "path": "/elsewhere", "accessible": False}]
    assert refresh() is True


def test_windows_paths_match(servers, monkeypatch):
    monkeypatch.setattr(settings, "radarr_guest_root_folder", "D:\\Guest\\Movies")
    servers.folders["radarr"] = [{"id": 1, "path": "D:\\Guest\\Movies\\", "accessible": False}]
    assert refresh() is False


def test_a_missing_mount_wins_over_the_servers(servers, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "guest_drive_path", tmp_path / "unplugged")
    assert refresh() is False


def test_an_address_that_cannot_work_does_not_break_health(servers, monkeypatch):
    monkeypatch.setattr(settings, "radarr_url", "http://radarr.test:port")
    assert health("?live=true") is True


def test_the_watcher_says_nothing_until_it_knows_and_asks_rarely(servers, db, monkeypatch):
    servers.down = {"radarr", "sonarr"}
    turns = 0

    async def sleep(_seconds):
        nonlocal turns
        turns += 1
        if turns == 2:
            servers.down = set()
            servers.folders["sonarr"][0]["accessible"] = False
            storage._checked_at -= guest_storage.BACKGROUND_SECONDS
        if turns == 4:
            raise asyncio.CancelledError

    monkeypatch.setattr(news.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(news.watch_drive())
    assert len(servers.calls) == 4, "two checks in four turns"
    titles = [r["title"] for r in db.execute("SELECT title FROM announcements")]
    assert titles == [news.OFFLINE_TITLE]
