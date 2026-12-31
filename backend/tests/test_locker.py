import copy
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.auth import get_jellyfin
from app.api.estimate import get_arrs
from app.api.usage import get_tracker
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app
from app.usage import Usage, UsageTracker
from tests.fake_arr import API_KEY, BASE_URL, FakeArr
from tests.fake_jellyfin import FakeJellyfin

GB = 1024**3
MOVIE_ROOT = "/guest/movies"
TV_ROOT = "/guest/tv"

GUEST_TMDB, MAIN_TMDB, MOVED_TMDB = 10, 20, 30
MOVIES = [
    {"id": 1, "title": "Guest Movie", "tmdbId": GUEST_TMDB, "path": "/guest/movies/Guest Movie",
     "rootFolderPath": "/guest/movies", "sizeOnDisk": 5 * GB, "hasFile": True},
    {"id": 2, "title": "Main Movie", "tmdbId": MAIN_TMDB, "path": "/movies/Main Movie",
     "rootFolderPath": "/movies", "sizeOnDisk": 7 * GB, "hasFile": True},
    # Moved to the main library with its files, but Radarr kept the old guest rootFolderPath.
    {"id": 3, "title": "Moved Movie", "tmdbId": MOVED_TMDB, "path": "/movies/Moved Movie",
     "rootFolderPath": "/guest/movies", "sizeOnDisk": 6 * GB, "hasFile": True},
]  # fmt: skip

MAIN_TVDB, SHARED_TVDB, SOLO_TVDB, MOVED_TVDB = 100, 200, 300, 400
SERIES = [
    {"id": 1, "title": "Main Show", "tvdbId": MAIN_TVDB, "path": "/tv/Main Show", "rootFolderPath": "/tv",
     "seasons": [{"seasonNumber": 1, "monitored": True}]},
    {"id": 2, "title": "Shared Show", "tvdbId": SHARED_TVDB, "path": "/guest/tv/Shared Show",
     "rootFolderPath": "/guest/tv", "tags": [7, 8],
     "seasons": [{"seasonNumber": 1, "monitored": True}, {"seasonNumber": 2, "monitored": True}]},
    {"id": 3, "title": "Solo Show", "tvdbId": SOLO_TVDB, "path": "/guest/tv/Solo Show",
     "rootFolderPath": "/guest/tv", "seasons": [{"seasonNumber": 1, "monitored": True}]},
    {"id": 4, "title": "Moved Show", "tvdbId": MOVED_TVDB, "path": "/tv/Moved Show",
     "rootFolderPath": "/guest/tv", "seasons": [{"seasonNumber": 1, "monitored": True}]},
]  # fmt: skip
EPISODE_FILES = {
    1: [{"id": 1, "seriesId": 1, "seasonNumber": 1, "size": 3 * GB}],
    2: [
        {"id": 11, "seriesId": 2, "seasonNumber": 1, "size": 1 * GB},
        {"id": 12, "seriesId": 2, "seasonNumber": 1, "size": 1 * GB},
        {"id": 21, "seriesId": 2, "seasonNumber": 2, "size": 2 * GB},
        {"id": 22, "seriesId": 2, "seasonNumber": 2, "size": 2 * GB},
        {"id": 23, "seriesId": 2, "seasonNumber": 2, "size": 2 * GB},
    ],
    3: [{"id": 31, "seriesId": 3, "seasonNumber": 1, "size": 4 * GB}],
    4: [{"id": 41, "seriesId": 4, "seasonNumber": 1, "size": 4 * GB}],
}


@pytest.fixture
def arr(fake_arr: FakeArr):
    """Radarr and Sonarr on one fake (their paths do not overlap)."""
    fake = fake_arr
    movies = copy.deepcopy(MOVIES)
    series = copy.deepcopy(SERIES)
    files = copy.deepcopy(EPISODE_FILES)

    def get_movies(request: httpx.Request) -> httpx.Response:
        tmdb = request.url.params.get("tmdbId")
        return httpx.Response(200, json=[m for m in movies if tmdb is None or str(m["tmdbId"]) == tmdb])

    def get_series(request: httpx.Request) -> httpx.Response:
        tvdb = request.url.params.get("tvdbId")
        return httpx.Response(200, json=[s for s in series if tvdb is None or str(s["tvdbId"]) == tvdb])

    def get_files(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=files.get(int(request.url.params["seriesId"]), []))

    fake.on_call("GET", "/movie", get_movies)
    fake.on_call("GET", "/series", get_series)
    fake.on_call("GET", "/episodefile", get_files)
    for m in movies:
        fake.on("DELETE", f"/movie/{m['id']}")
    for s in series:
        fake.on_call("GET", f"/series/{s['id']}", lambda _r, s=s: httpx.Response(200, json=s))
        fake.on_call("PUT", f"/series/{s['id']}", lambda r: httpx.Response(202, json=json.loads(r.content)))
        fake.on("DELETE", f"/series/{s['id']}")
    for fs in files.values():
        for f in fs:
            fake.on("DELETE", f"/episodefile/{f['id']}")
    return fake


@pytest.fixture
def usage():
    return UsageTracker()


PUBLIC = "https://watch.example.test"
# What Jellyfin lists for the guest: the guest movie, the shared show with its season 2 as its own
# item, and the solo show without season items (so its season links to the series).
JF_LIBRARY = [
    {"Id": "movie10", "Type": "Movie", "ProviderIds": {"Tmdb": str(GUEST_TMDB)}},
    {"Id": "series200", "Type": "Series", "ProviderIds": {"Tvdb": str(SHARED_TVDB)}},
    {"Id": "series300", "Type": "Series", "ProviderIds": {"Tvdb": str(SOLO_TVDB)}},
    {"Id": "season200s1", "Type": "Season", "SeriesId": "series200", "IndexNumber": 1},
    {"Id": "season200s2", "Type": "Season", "SeriesId": "series200", "IndexNumber": 2},
]


@pytest.fixture
def jellyfin():
    return FakeJellyfin(copy.deepcopy(JF_LIBRARY))


@pytest.fixture
def client(db, arr, usage, jellyfin, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "radarr_guest_root_folder", MOVIE_ROOT)
    monkeypatch.setattr(settings, "sonarr_guest_root_folder", TV_ROOT)
    monkeypatch.setattr(settings, "jellyfin_public_url", PUBLIC)
    app.dependency_overrides[get_jellyfin] = jellyfin.override()

    async def arrs_override():
        async with (
            RadarrClient(BASE_URL, API_KEY, transport=arr.transport) as r,
            SonarrClient(BASE_URL, API_KEY, transport=arr.transport) as s,
        ):
            yield r, s

    app.dependency_overrides[get_arrs] = arrs_override
    app.dependency_overrides[get_tracker] = lambda: usage
    yield TestClient(app, base_url="https://testserver")
    app.dependency_overrides.clear()


def guest(db, name: str) -> int:
    user = dbmod.upsert_user(db, f"jf-{name}", name, "guest")
    db.execute("UPDATE users SET budget_bytes = ? WHERE id = ?", (50 * GB, user["id"]))
    db.commit()
    return user["id"]


def sign_in(client, user_id: int) -> None:
    client.cookies.set(SESSION_COOKIE, make_session(user_id))


def own_movie(db, user_id: int, tmdb_id: int, estimate: int = 0) -> int:
    rid = dbmod.record_request(
        db, user_id=user_id, media_type="movie", tmdb_id=tmdb_id, title=f"movie {tmdb_id}",
        estimate_bytes=estimate, state="added",
    )  # fmt: skip
    dbmod.add_movie_owner(db, user_id, tmdb_id, rid)
    db.commit()
    return db.execute("SELECT id FROM ownership WHERE request_id = ?", (rid,)).fetchone()[0]


def own_season(db, user_id: int, tvdb_id: int, number: int, estimate: int = 0) -> int:
    rid = dbmod.record_request(
        db, user_id=user_id, media_type="season", tvdb_id=tvdb_id, season_number=number,
        title=f"show {tvdb_id}", estimate_bytes=estimate, state="added",
    )  # fmt: skip
    dbmod.add_season_owner(db, user_id, tvdb_id, number, rid)
    db.commit()
    return db.execute("SELECT id FROM ownership WHERE request_id = ?", (rid,)).fetchone()[0]


def writes(fake: FakeArr) -> list[httpx.Request]:
    return [r for r in fake.requests if r.method in ("POST", "PUT", "DELETE")]


def test_removing_a_movie_deletes_it_with_files_and_frees_the_budget(client, db, arr, usage):
    ana = guest(db, "ana")
    item = own_movie(db, ana, GUEST_TMDB, estimate=6 * GB)
    usage._snapshot = {ana: Usage(movies=5 * GB, tv=2 * GB)}
    sign_in(client, ana)
    assert dbmod.reserved_bytes(db, ana) == 6 * GB

    r = client.delete(f"/api/locker/{item}")

    assert r.status_code == 200, r.text
    assert r.json() == {"freed": 5 * GB}
    [delete] = writes(arr)
    assert (delete.method, delete.url.path) == ("DELETE", "/api/v3/movie/1")
    assert delete.url.params["deleteFiles"] == "true"
    assert delete.url.params["addImportExclusion"] == "false"
    assert dbmod.movie_owner(db, GUEST_TMDB) is None
    assert db.execute("SELECT state FROM requests").fetchone()[0] == "removed"
    assert dbmod.reserved_bytes(db, ana) == 0
    # Usage drops by the item's size right away, without waiting for the background refresh.
    assert client.get("/api/me/usage").json() == {"movies": 0, "tv": 2 * GB, "reserved": 0, "budget": 50 * GB}


def test_another_guests_item_is_403_and_untouched(client, db, arr, usage):
    ana, ben = guest(db, "ana"), guest(db, "ben")
    movie = own_movie(db, ben, GUEST_TMDB)
    season = own_season(db, ben, SHARED_TVDB, 1)
    sign_in(client, ana)

    assert client.delete(f"/api/locker/{movie}").status_code == 403
    assert client.delete(f"/api/locker/{season}").status_code == 403

    assert writes(arr) == []
    assert dbmod.movie_owner(db, GUEST_TMDB) == ben
    assert dbmod.season_owner(db, SHARED_TVDB, 1) == ben


def test_unknown_item_is_404(client, db, arr):
    sign_in(client, guest(db, "ana"))

    assert client.delete("/api/locker/999").status_code == 404
    assert writes(arr) == []


def test_removing_season_2_leaves_another_guests_season_1_untouched(client, db, arr, usage):
    ana, ben = guest(db, "ana"), guest(db, "ben")
    own_season(db, ben, SHARED_TVDB, 1)
    item = own_season(db, ana, SHARED_TVDB, 2)
    usage._snapshot = {ana: Usage(tv=6 * GB), ben: Usage(tv=2 * GB)}
    sign_in(client, ana)

    r = client.delete(f"/api/locker/{item}")

    assert r.status_code == 200, r.text
    assert r.json() == {"freed": 6 * GB}
    put, *deletes = writes(arr)
    # Unmonitored first, so Sonarr does not fetch the season again while its files go.
    assert (put.method, put.url.path) == ("PUT", "/api/v3/series/2")
    sent = json.loads(put.content)
    assert {s["seasonNumber"]: s["monitored"] for s in sent["seasons"]} == {1: True, 2: False}
    assert sent["tags"] == [7, 8]
    assert sent["path"] == "/guest/tv/Shared Show"
    assert [(d.method, d.url.path) for d in deletes] == [
        ("DELETE", "/api/v3/episodefile/21"),
        ("DELETE", "/api/v3/episodefile/22"),
        ("DELETE", "/api/v3/episodefile/23"),
    ]
    assert dbmod.season_owner(db, SHARED_TVDB, 2) is None
    assert dbmod.season_owner(db, SHARED_TVDB, 1) == ben
    assert usage.get(ana) == Usage(tv=0)
    assert usage.get(ben) == Usage(tv=2 * GB)


def test_removing_the_last_season_deletes_the_series(client, db, arr, usage):
    ana = guest(db, "ana")
    item = own_season(db, ana, SOLO_TVDB, 1)
    usage._snapshot = {ana: Usage(tv=4 * GB)}
    sign_in(client, ana)

    r = client.delete(f"/api/locker/{item}")

    assert r.status_code == 200, r.text
    assert r.json() == {"freed": 4 * GB}
    [delete] = writes(arr)
    assert (delete.method, delete.url.path) == ("DELETE", "/api/v3/series/3")
    assert delete.url.params["deleteFiles"] == "true"
    assert delete.url.params["addImportListExclusion"] == "false"
    assert client.get("/api/me/usage").json()["tv"] == 0


@pytest.mark.parametrize("kind", ["movie", "season"])
def test_titles_outside_the_guest_root_are_never_deleted(client, db, arr, kind):
    ana = guest(db, "ana")
    item = own_movie(db, ana, MAIN_TMDB) if kind == "movie" else own_season(db, ana, MAIN_TVDB, 1)
    sign_in(client, ana)

    r = client.delete(f"/api/locker/{item}")

    assert r.status_code == 409
    assert "main library" in r.json()["detail"]
    assert writes(arr) == []


@pytest.mark.parametrize("kind", ["movie", "season"])
def test_a_stale_guest_root_folder_does_not_allow_a_delete(client, db, arr, kind):
    # Files live in the main library; only the leftover rootFolderPath still says guest.
    ana = guest(db, "ana")
    item = own_movie(db, ana, MOVED_TMDB) if kind == "movie" else own_season(db, ana, MOVED_TVDB, 1)
    sign_in(client, ana)

    r = client.delete(f"/api/locker/{item}")

    assert r.status_code == 409
    assert "main library" in r.json()["detail"]
    assert writes(arr) == []
    if kind == "movie":
        assert dbmod.movie_owner(db, MOVED_TMDB) == ana
    else:
        assert dbmod.season_owner(db, MOVED_TVDB, 1) == ana


def test_title_already_gone_from_radarr_just_drops_ownership(client, db, arr):
    ana = guest(db, "ana")
    item = own_movie(db, ana, 4242)
    sign_in(client, ana)

    r = client.delete(f"/api/locker/{item}")

    assert r.json() == {"freed": 0}
    assert writes(arr) == []
    assert dbmod.movie_owner(db, 4242) is None


def test_arr_failure_keeps_ownership(client, db, arr):
    ana = guest(db, "ana")
    item = own_movie(db, ana, GUEST_TMDB)
    arr.on("DELETE", "/movie/1", {"message": "boom"}, status=500)
    sign_in(client, ana)

    assert client.delete(f"/api/locker/{item}").status_code == 502
    assert dbmod.movie_owner(db, GUEST_TMDB) == ana


def test_locker_lists_only_my_items_with_their_size(client, db, arr):
    ana, ben = guest(db, "ana"), guest(db, "ben")
    movie = own_movie(db, ana, GUEST_TMDB)
    own_season(db, ben, SHARED_TVDB, 1)
    season = own_season(db, ana, SHARED_TVDB, 2)
    sign_in(client, ana)

    r = client.get("/api/locker")

    assert r.status_code == 200, r.text
    assert r.json() == [
        {"id": movie, "kind": "movie", "title": f"movie {GUEST_TMDB}", "season_number": None, "size": 5 * GB,
         "play_url": f"{PUBLIC}/web/#/details?id=movie10", "app_url": "swiftfin://server1/jf-ana/item/movie10",
         "poster_url": "/api/img/jf/movie10/thumb", "tmdb_id": GUEST_TMDB, "tvdb_id": None,
         "poster": None},
        {"id": season,"kind": "season", "title": f"show {SHARED_TVDB}", "season_number": 2, "size": 6 * GB,
         "play_url": f"{PUBLIC}/web/#/details?id=season200s2",
         "app_url": "swiftfin://server1/jf-ana/item/season200s2",
         "poster_url": "/api/img/jf/season200s2/thumb", "tmdb_id": None, "tvdb_id": SHARED_TVDB,
         "poster": None},
    ]  # fmt: skip
    assert writes(arr) == []


def links(client) -> dict[int, tuple[str | None, str | None]]:
    r = client.get("/api/locker")
    assert r.status_code == 200, r.text
    return {i["id"]: (i["play_url"], i["app_url"]) for i in r.json()}


def test_a_season_jellyfin_does_not_list_on_its_own_links_to_its_series(client, db):
    ana = guest(db, "ana")
    season = own_season(db, ana, SOLO_TVDB, 1)
    sign_in(client, ana)

    assert links(client)[season] == (
        f"{PUBLIC}/web/#/details?id=series300",
        "swiftfin://server1/jf-ana/item/series300",
    )


def test_titles_jellyfin_does_not_list_yet_have_no_link(client, db):
    ana = guest(db, "ana")
    not_listed = own_movie(db, ana, MAIN_TMDB)  # on disk, but not in this guest's Jellyfin
    downloading = own_movie(db, ana, 99)  # no files yet
    sign_in(client, ana)

    found = links(client)

    assert found[not_listed] == (None, None)
    assert found[downloading] == (None, None)


def test_nothing_on_disk_means_no_jellyfin_call(client, db, jellyfin):
    ana = guest(db, "ana")
    own_season(db, ana, MAIN_TVDB, 2)  # Sonarr has no files for it
    sign_in(client, ana)

    assert list(links(client).values()) == [(None, None)]
    assert jellyfin.requests == []


def test_one_listing_per_library_however_many_rows(client, db, jellyfin):
    ana = guest(db, "ana")
    own_movie(db, ana, GUEST_TMDB)
    own_movie(db, ana, MAIN_TMDB)
    own_season(db, ana, SHARED_TVDB, 1)
    own_season(db, ana, SHARED_TVDB, 2)
    own_season(db, ana, SOLO_TVDB, 1)
    sign_in(client, ana)

    assert all(play for play, _ in links(client).values() if play is not None)
    assert sorted(jellyfin.item_listings()) == ["Movie,Series", "Season"]
    # Kept for a few minutes: loading Quarters again asks Jellyfin nothing new.
    before = len(jellyfin.requests)
    links(client)
    assert len(jellyfin.requests) == before


def test_jellyfin_unreachable_still_lists_quarters_without_links(client, db, jellyfin):
    ana = guest(db, "ana")
    movie = own_movie(db, ana, GUEST_TMDB)
    season = own_season(db, ana, SHARED_TVDB, 2)
    jellyfin.down = True
    sign_in(client, ana)

    assert links(client) == {movie: (None, None), season: (None, None)}


def test_needs_sign_in(client):
    assert client.get("/api/locker").status_code == 401
    assert client.delete("/api/locker/1").status_code == 401


def test_a_title_has_its_poster_before_anything_is_on_disk(client, db, arr):
    cover = {"coverType": "poster", "remoteUrl": "https://image.tmdb.org/t/p/original/abc.jpg"}
    arr.on("GET", "/movie", [{"id": 9, "title": "On Its Way", "tmdbId": 90, "images": [cover]}])
    banner = {"coverType": "poster", "remoteUrl": "https://artworks.thetvdb.com/banners/show.jpg"}
    show = {"id": 8, "title": "Coming Show", "tvdbId": 800, "images": [banner]}
    arr.on_call(
        "GET",
        "/series",
        lambda r: httpx.Response(200, json=[show] if r.url.params.get("tvdbId") == "800" else []),
    )
    arr.on("GET", "/episodefile", [])
    ana = guest(db, "ana")
    own_movie(db, ana, 90)
    own_season(db, ana, 800, 1)
    own_season(db, ana, 900, 1)  # not in Sonarr any more
    sign_in(client, ana)

    movie, season, gone = client.get("/api/locker").json()

    assert (movie["poster"], movie["poster_url"]) == ("/api/img/tmdb/poster/abc.jpg", None)
    assert (season["size"], season["poster"]) == (0, "/api/img/tvdb/poster/banners/show.jpg")
    assert gone["poster"] is None
