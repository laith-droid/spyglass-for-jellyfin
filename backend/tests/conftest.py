import json

import pytest

from app.config import settings
from app.db import connect, migrate
from tests.fake_arr import FakeArr


@pytest.fixture
def anyio_backend():
    """Async tests (`@pytest.mark.anyio`) run on asyncio only."""
    return "asyncio"


@pytest.fixture(autouse=True)
def fresh_jellyfin_library_cache():
    """The Jellyfin library listing is cached per process; no test sees another test's library."""
    from app.integrations import jellyfin

    jellyfin._library_cache.clear()
    jellyfin._season_cache.clear()
    jellyfin._server_id_cache.clear()
    yield
    jellyfin._library_cache.clear()
    jellyfin._season_cache.clear()
    jellyfin._server_id_cache.clear()


@pytest.fixture(autouse=True)
def fresh_guest_storage():
    """The last known guest storage state is kept per process; no test sees another test's."""
    from app.guest_storage import storage

    storage.__init__()
    yield
    storage.__init__()


@pytest.fixture(autouse=True)
def arrival_pokes(monkeypatch):
    """No test starts the real Jellyfin listing worker; each start is counted instead."""
    from app import arrival

    pokes: list[None] = []
    monkeypatch.setattr(arrival.watcher, "poke", lambda: pokes.append(None))
    return pokes


@pytest.fixture
def fake_arr():
    """A fake Radarr/Sonarr server. After each test, checks that no command (search/scan) was sent
    except at most one `SeasonSearch` for a single series and season (a guest season request)."""
    fake = FakeArr()
    yield fake
    commands = [r for r in fake.requests if "/command" in r.url.path]
    sent = [f"{r.method} {r.url.path} {r.content.decode()}" for r in commands]
    assert len(commands) <= 1, f"a client sent more than one command: {sent}"
    for request in commands:
        body = json.loads(request.content)
        assert body.get("name") == "SeasonSearch", f"a client sent a command: {sent}"
        assert set(body) == {"name", "seriesId", "seasonNumber"}, f"command not scoped to one season: {sent}"
        assert isinstance(body["seriesId"], int) and isinstance(body["seasonNumber"], int), sent


class FakePush:
    """Stands in for the push service: records (endpoint, payload) and answers `status[endpoint]`
    (201 by default; an exception instance is raised)."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.status: dict[str, int | Exception] = {}

    async def __call__(self, sub, payload: str) -> int:
        self.sent.append((sub["endpoint"], json.loads(payload)))
        answer = self.status.get(sub["endpoint"], 201)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def endpoints(self) -> list[str]:
        return [endpoint for endpoint, _ in self.sent]


@pytest.fixture
def fake_push(monkeypatch):
    """Push notifications switched on, delivered to a `FakePush` instead of the network."""
    from app import push

    monkeypatch.setattr(settings, "vapid_public_key", "test-public-key")
    monkeypatch.setattr(settings, "vapid_private_key", "test-private-key")
    monkeypatch.setattr(settings, "vapid_subject", "https://example.invalid")
    fake = FakePush()
    monkeypatch.setattr(push, "send", fake)
    return fake


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    """A fresh database location per test; the app's settings point at it."""
    path = tmp_path / "data" / "spyglass.sqlite3"
    monkeypatch.setattr(settings, "database_path", path)
    return path


@pytest.fixture
def db(db_path):
    """A fresh, migrated database connection per test."""
    conn = connect(db_path)
    migrate(conn)
    yield conn
    conn.close()
