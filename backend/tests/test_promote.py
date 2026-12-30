"""Promote to main: the move is made with file move on, nothing is deleted or searched."""

import json
import re
from dataclasses import replace
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.admin import get_promote_config, get_qbit
from app.api.estimate import get_arrs
from app.api.usage import get_tracker
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.qbittorrent import QbitClient
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app
from app.promote import PromoteConfig
from app.usage import Usage, UsageTracker
from tests.fake_arr import API_KEY, BASE_URL, FakeArr

GB = 1024**3
ADMIN_JF = "jf-admin"
CFG = PromoteConfig(
    radarr_guest_root="/guest/movies",
    sonarr_guest_root="/guest/tv",
    radarr_main_root="/media/movies",
    sonarr_main_root="/media/tv",
    guest_category="guests",
    guest_downloads_path="/downloads/guests",
)
GUEST_HASH = "AAAA1111"
MAIN_HASH = "BBBB2222"
DUNE = {
    "id": 9,
    "title": "Dune",
    "tmdbId": 841,
    "year": 2021,
    "path": "/guest/movies/Dune (2021)",
    "rootFolderPath": "/guest/movies",
    "hasFile": True,
    "sizeOnDisk": 8 * GB,
    "tags": [1, 5],
}
EXPANSE = {
    "id": 3,
    "title": "The Expanse",
    "tvdbId": 280619,
    "path": "/guest/tv/The Expanse",
    "rootFolderPath": "/guest/tv",
    "seasons": [{"seasonNumber": 1}, {"seasonNumber": 2}],
    "tags": [1, 2],
}
TAGS = [{"id": 1, "label": "guest-1"}, {"id": 2, "label": "guest-2"}, {"id": 5, "label": "4k"}]


class FakeQbit:
    """A fake qBittorrent Web API v2 that records every request."""

    def __init__(self, fail: bool = False) -> None:
        self.requests: list[httpx.Request] = []
        self.fail = fail
        self.transport = httpx.MockTransport(self._handle)
        self.torrents = [
            {
                "hash": GUEST_HASH.lower(),
                "name": "Dune",
                "category": "guests",
                "content_path": "/downloads/guests/Dune.2021.mkv",
                "save_path": "/downloads/guests",
            },
            {"hash": MAIN_HASH.lower(), "name": "Dune", "category": "movies"},
        ]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            return httpx.Response(500)
        path = request.url.path
        if path == "/api/v2/auth/login":
            return httpx.Response(200, text="Ok.")
        if path == "/api/v2/torrents/info":
            wanted = set(request.url.params["hashes"].split("|"))
            return httpx.Response(200, json=[t for t in self.torrents if t["hash"] in wanted])
        if path == "/api/v2/torrents/delete":
            return httpx.Response(200)
        return httpx.Response(404)

    def deleted(self) -> list[dict]:
        return [
            {k: v[0] for k, v in parse_qs(r.content.decode()).items()}
            for r in self.requests
            if r.url.path == "/api/v2/torrents/delete"
        ]


@pytest.fixture
def arr(fake_arr: FakeArr):
    fake = fake_arr
    fake.on("GET", "/movie", [DUNE])
    fake.on("GET", "/movie/9", DUNE)
    fake.on_call("PUT", "/movie/9", lambda r: httpx.Response(202, json=json.loads(r.content)))
    fake.on("GET", "/series", [EXPANSE])
    fake.on("GET", "/series/3", EXPANSE)
    fake.on_call("PUT", "/series/3", lambda r: httpx.Response(202, json=json.loads(r.content)))
    fake.on(
        "GET",
        "/episodefile",
        [
            {"id": 1, "seriesId": 3, "seasonNumber": 1, "size": 2 * GB},
            {"id": 2, "seriesId": 3, "seasonNumber": 1, "size": 2 * GB},
            {"id": 3, "seriesId": 3, "seasonNumber": 2, "size": 3 * GB},
        ],
    )
    fake.on("GET", "/queue/details", [])
    fake.on("GET", "/tag", TAGS)
    # The history holds the guest grab and a main-library grab (category "movies") of the same title,
    # so every promote also checks that the category filter keeps the main torrent.
    history = [
        {"downloadId": GUEST_HASH, "eventType": "grabbed"},
        {"downloadId": MAIN_HASH, "eventType": "grabbed"},
        {"eventType": "movieFileRenamed"},
    ]
    fake.on("GET", "/history/movie", history)
    fake.on("GET", "/history/series", history)
    return fake


@pytest.fixture
def qbit():
    return FakeQbit()


@pytest.fixture
def usage():
    tracker = UsageTracker()
    return tracker


@pytest.fixture
def client(db, arr, qbit, usage, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "admin_user_ids", ADMIN_JF)

    async def arrs_override():
        async with (
            RadarrClient(BASE_URL, API_KEY, transport=arr.transport) as r,
            SonarrClient(BASE_URL, API_KEY, transport=arr.transport) as s,
        ):
            yield r, s

    async def qbit_override():
        async with QbitClient("http://qbit.test", "u", "p", transport=qbit.transport) as q:
            yield q

    app.dependency_overrides[get_arrs] = arrs_override
    app.dependency_overrides[get_qbit] = qbit_override
    app.dependency_overrides[get_tracker] = lambda: usage
    app.dependency_overrides[get_promote_config] = lambda: CFG
    c = TestClient(app, base_url="https://testserver")
    yield c
    app.dependency_overrides.clear()


def user(db, jellyfin_id: str) -> int:
    role = "admin" if jellyfin_id == ADMIN_JF else "guest"
    return dbmod.upsert_user(db, jellyfin_id, jellyfin_id, role)["id"]


def sign_in(client, uid: int) -> None:
    client.cookies.set(SESSION_COOKIE, make_session(uid))


def own_movie(db, uid: int, tmdb_id: int = 841, title: str = "Dune") -> int:
    rid = dbmod.record_request(
        db, user_id=uid, media_type="movie", title=title, estimate_bytes=GB, state="ready", tmdb_id=tmdb_id
    )
    dbmod.add_movie_owner(db, uid, tmdb_id, rid)
    db.commit()
    return rid


def own_season(db, uid: int, season: int) -> int:
    rid = dbmod.record_request(
        db,
        user_id=uid,
        media_type="season",
        title="The Expanse",
        estimate_bytes=GB,
        state="ready",
        tvdb_id=280619,
        season_number=season,
    )
    dbmod.add_season_owner(db, uid, 280619, season, rid)
    db.commit()
    return rid


def assert_no_delete_or_search(arr: FakeArr) -> None:
    assert not [r for r in arr.requests if r.method == "DELETE"]
    assert not [r for r in arr.requests if "/command" in r.url.path]
    assert not [r for r in arr.requests if r.method == "POST"]


def test_promote_movie_moves_files_frees_budget_and_announces(client, db, arr, qbit, usage):
    admin = user(db, ADMIN_JF)
    guest = user(db, "jf-guest")
    rid = own_movie(db, guest)
    usage._snapshot = {guest: Usage(movies=8 * GB, tv=GB)}
    sign_in(client, admin)

    r = client.post("/api/admin/promote", json={"tmdb_id": 841})

    assert r.status_code == 200, r.text
    assert r.json() == {"title": "Dune", "freed": 8 * GB, "torrents_removed": 1, "warning": ""}
    puts = [x for x in arr.requests if x.method == "PUT"]
    assert len(puts) == 1
    assert puts[0].url.path == "/api/v3/movie/9"
    assert puts[0].url.params["moveFiles"] == "true"
    body = json.loads(puts[0].content)
    assert body["path"] == "/media/movies/Dune (2021)"
    assert body["rootFolderPath"] == "/media/movies"
    assert body["tags"] == [5]  # guest tag gone, other tags kept
    assert_no_delete_or_search(arr)
    # Both hashes were looked up, but only the guest-category torrent goes, with its separate
    # copy under the guest downloads folder. The main-library torrent stays.
    info = next(x for x in qbit.requests if x.url.path == "/api/v2/torrents/info")
    assert set(info.url.params["hashes"].lower().split("|")) == {GUEST_HASH.lower(), MAIN_HASH.lower()}
    assert qbit.deleted() == [{"hashes": GUEST_HASH.lower(), "deleteFiles": "true"}]

    assert usage.get(guest) == Usage(movies=0, tv=GB)
    assert dbmod.movie_owner(db, 841) is None
    assert db.execute("SELECT state FROM requests WHERE id = ?", (rid,)).fetchone()["state"] == "promoted"
    mine = dbmod.announcements_for(db, guest)
    assert [a["title"] for a in mine] == ["jf-admin moved Dune to the Main Library"]
    assert mine[0]["user_id"] == guest
    assert dbmod.announcements_for(db, admin) == []  # per-account, not server-wide


def test_promote_series_frees_every_season_owner(client, db, arr, qbit, usage):
    admin = user(db, ADMIN_JF)
    alice, bob = user(db, "jf-alice"), user(db, "jf-bob")
    own_season(db, alice, 1)
    own_season(db, bob, 2)
    usage._snapshot = {alice: Usage(tv=4 * GB), bob: Usage(tv=3 * GB)}
    sign_in(client, admin)

    r = client.post("/api/admin/promote", json={"tvdb_id": 280619})

    assert r.status_code == 200, r.text
    assert r.json()["freed"] == 7 * GB
    put = next(x for x in arr.requests if x.method == "PUT")
    assert put.url.path == "/api/v3/series/3"
    assert put.url.params["moveFiles"] == "true"
    body = json.loads(put.content)
    assert body["path"] == "/media/tv/The Expanse"
    assert body["tags"] == []
    assert_no_delete_or_search(arr)
    assert usage.get(alice) == Usage(tv=0) and usage.get(bob) == Usage(tv=0)
    assert dbmod.season_owner(db, 280619, 1) is None and dbmod.season_owner(db, 280619, 2) is None
    for uid in (alice, bob):
        titles = [a["title"] for a in dbmod.announcements_for(db, uid)]
        assert titles == ["jf-admin moved The Expanse to the Main Library"]


def test_promote_pushes_only_to_the_owner(client, db, arr, qbit, usage, fake_push):
    admin = user(db, ADMIN_JF)
    guest, other = user(db, "jf-guest"), user(db, "jf-other")
    own_movie(db, guest)
    usage._snapshot = {guest: Usage(movies=8 * GB)}
    dbmod.save_push_subscription(db, guest, "https://fcm.googleapis.com/fcm/send/guest", "k", "a")
    dbmod.save_push_subscription(db, other, "https://fcm.googleapis.com/fcm/send/other", "k", "a")
    dbmod.save_push_subscription(db, admin, "https://fcm.googleapis.com/fcm/send/admin", "k", "a")
    sign_in(client, admin)

    assert client.post("/api/admin/promote", json={"tmdb_id": 841}).status_code == 200

    assert fake_push.endpoints() == ["https://fcm.googleapis.com/fcm/send/guest"]
    assert fake_push.sent[0][1]["title"] == "jf-admin moved Dune to the Main Library"


def test_guest_cannot_promote(client, db, arr):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    sign_in(client, guest)
    assert client.post("/api/admin/promote", json={"tmdb_id": 841}).status_code == 403
    assert not [x for x in arr.requests if x.method == "PUT"]


def test_title_without_guest_owner_is_404(client, db, arr):
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 404
    assert not [x for x in arr.requests if x.method == "PUT"]


def test_needs_exactly_one_id(client, db):
    sign_in(client, user(db, ADMIN_JF))
    assert client.post("/api/admin/promote", json={}).status_code == 422
    assert client.post("/api/admin/promote", json={"tmdb_id": 1, "tvdb_id": 2}).status_code == 422


def test_title_already_outside_guest_root_is_not_moved(client, db, arr):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    arr.on("GET", "/movie", [{**DUNE, "path": "/media/movies/Dune (2021)"}])
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 409
    assert not [x for x in arr.requests if x.method == "PUT"]
    assert dbmod.movie_owner(db, 841) == guest


def test_still_downloading_is_refused(client, db, arr, qbit):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    arr.on("GET", "/queue/details", [{"id": 1, "movieId": 9}])
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 409
    assert not [x for x in arr.requests if x.method == "PUT"]
    assert qbit.requests == []


def test_arr_failure_on_move_keeps_ownership(client, db, arr, qbit, usage):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    usage._snapshot = {guest: Usage(movies=8 * GB)}
    arr.on("PUT", "/movie/9", {"message": "boom"}, status=500)
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 502
    assert dbmod.movie_owner(db, 841) == guest
    assert usage.get(guest) == Usage(movies=8 * GB)
    assert qbit.requests == []
    assert dbmod.announcements_for(db, guest) == []


def test_qbit_failure_still_promotes_with_a_warning(client, db, arr, qbit):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    qbit.fail = True
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 200
    assert r.json()["torrents_removed"] == 0
    assert "could not be removed" in r.json()["warning"]
    assert dbmod.movie_owner(db, 841) is None


def test_torrent_saving_into_a_library_root_keeps_its_files(client, db, arr, qbit):
    # The guest category saves straight into the guest movie root: the torrent's files are the
    # title's files, which Radarr is still moving, so only the torrent is removed.
    qbit.torrents[0]["content_path"] = "/guest/movies/Dune (2021)"
    qbit.torrents[0]["save_path"] = "/guest/movies"
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 200, r.text
    assert qbit.deleted() == [{"hashes": GUEST_HASH.lower(), "deleteFiles": "false"}]
    assert r.json()["torrents_removed"] == 1
    assert "files were kept" in r.json()["warning"]
    assert dbmod.movie_owner(db, 841) is None


def test_torrent_without_a_known_path_keeps_its_files(client, db, arr, qbit):
    qbit.torrents[0]["content_path"] = ""
    qbit.torrents[0]["save_path"] = ""
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 200, r.text
    assert qbit.deleted() == [{"hashes": GUEST_HASH.lower(), "deleteFiles": "false"}]


def test_mismatched_mount_path_keeps_its_files(client, db, arr, qbit):
    # qBittorrent sees the guest drive under another mount than Radarr: its path is outside every
    # Radarr/Sonarr root folder, yet it is the title's own files. Not under the downloads folder,
    # so only the torrent goes.
    qbit.torrents[0]["content_path"] = "/data/guest/movies/Dune (2021)"
    qbit.torrents[0]["save_path"] = "/data/guest/movies"
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 200, r.text
    assert qbit.deleted() == [{"hashes": GUEST_HASH.lower(), "deleteFiles": "false"}]
    assert "files were kept" in r.json()["warning"]


def test_without_a_downloads_folder_files_are_always_kept(client, db, arr, qbit):
    app.dependency_overrides[get_promote_config] = lambda: replace(CFG, guest_downloads_path="")
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 200, r.text
    assert qbit.deleted() == [{"hashes": GUEST_HASH.lower(), "deleteFiles": "false"}]
    assert r.json()["torrents_removed"] == 1


def test_without_qbit_the_torrent_is_left_alone(client, db, arr):
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    app.dependency_overrides[get_qbit] = lambda: None
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 200
    assert r.json()["torrents_removed"] == 0
    assert r.json()["warning"] == ""
    assert dbmod.movie_owner(db, 841) is None


def test_empty_guest_category_removes_no_torrent(client, db, arr, qbit):
    # Torrents without a category have category "", so an empty setting must not match them.
    app.dependency_overrides[get_promote_config] = lambda: replace(CFG, guest_category="")
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 200, r.text
    assert r.json()["torrents_removed"] == 0
    warning = "No guest category is set for the download client, so no torrent was removed."
    assert r.json()["warning"] == warning
    assert qbit.deleted() == []
    assert dbmod.movie_owner(db, 841) is None


@pytest.mark.parametrize("case", ["empty category", "removal failed", "files kept"])
def test_move_warnings_name_no_torrent_program(client, db, arr, qbit, case):
    if case == "empty category":
        app.dependency_overrides[get_promote_config] = lambda: replace(CFG, guest_category="")
    elif case == "removal failed":
        qbit.fail = True
    else:
        qbit.torrents[0]["content_path"] = "/guest/movies/Dune (2021)"
    own_movie(db, user(db, "jf-guest"))
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 200, r.text
    assert r.json()["warning"]
    assert not re.search("qbittorrent|transmission|deluge", r.text, re.IGNORECASE)


@pytest.mark.parametrize("unset", ["radarr_main_root", "radarr_guest_root"])
def test_root_folder_not_set_is_503(client, db, arr, qbit, usage, unset):
    app.dependency_overrides[get_promote_config] = lambda: replace(CFG, **{unset: ""})
    guest = user(db, "jf-guest")
    own_movie(db, guest)
    usage._snapshot = {guest: Usage(movies=8 * GB)}
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tmdb_id": 841})
    assert r.status_code == 503
    assert not [x for x in arr.requests if x.method == "PUT"]
    assert qbit.requests == []
    assert dbmod.movie_owner(db, 841) == guest
    assert usage.get(guest) == Usage(movies=8 * GB)
    assert dbmod.announcements_for(db, guest) == []


def test_series_root_folder_not_set_is_503(client, db, arr):
    app.dependency_overrides[get_promote_config] = lambda: replace(CFG, sonarr_main_root="")
    guest = user(db, "jf-guest")
    own_season(db, guest, 1)
    sign_in(client, user(db, ADMIN_JF))
    r = client.post("/api/admin/promote", json={"tvdb_id": 280619})
    assert r.status_code == 503
    assert not [x for x in arr.requests if x.method == "PUT"]
    assert dbmod.season_owner(db, 280619, 1) == guest


def test_guest_titles_lists_movies_and_series_once(client, db):
    alice, bob = user(db, "jf-alice"), user(db, "jf-bob")
    own_movie(db, alice)
    own_season(db, alice, 1)
    own_season(db, bob, 2)
    sign_in(client, user(db, ADMIN_JF))
    r = client.get("/api/admin/guest-titles")
    assert r.status_code == 200
    assert r.json() == [
        {
            "media_type": "movie",
            "tmdb_id": 841,
            "tvdb_id": None,
            "title": "Dune",
            "owners": ["jf-alice"],
            "seasons": [],
        },
        {
            "media_type": "series",
            "tmdb_id": None,
            "tvdb_id": 280619,
            "title": "The Expanse",
            "owners": ["jf-alice", "jf-bob"],
            "seasons": [1, 2],
        },
    ]
