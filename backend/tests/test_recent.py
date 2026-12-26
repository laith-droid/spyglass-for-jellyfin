"""Recently added titles under the empty Spyglass box: main libraries only, one tile per title."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import recent as recent_mod
from app.api.auth import get_jellyfin
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.jellyfin import JellyfinClient
from app.main import app

PUBLIC = "https://media.example"
JF_USER = "a0000000000000000000000000000001"
MOVIES, TV, GUEST_MOVIES, GUEST_TV, SOON, YOUTUBE, COMMERCIALS = (str(n) * 32 for n in range(1, 8))
FOLDERS = [
    {"Name": "Movies", "ItemId": MOVIES, "CollectionType": "movies", "Locations": ["/data/movies"]},
    {"Name": "TV Shows", "ItemId": TV, "CollectionType": "tvshows", "Locations": ["/data/tv"]},
    {
        "Name": "Guest Movies",
        "ItemId": GUEST_MOVIES,
        "CollectionType": "movies",
        "Locations": ["/data/guest/m"],
    },
    {
        "Name": "Guest TV Shows",
        "ItemId": GUEST_TV,
        "CollectionType": "tvshows",
        "Locations": ["/data/guest/t"],
    },
    {"Name": "Coming Soon", "ItemId": SOON, "CollectionType": "movies", "Locations": ["/data/soon"]},
    {"Name": "YouTube", "ItemId": YOUTUBE, "CollectionType": "tvshows", "Locations": ["/data/yt"]},
    {"Name": "Commercials", "ItemId": COMMERCIALS, "CollectionType": "movies", "Locations": ["/data/ads"]},
]


def movie(n: int, library: str = MOVIES, **extra) -> dict:
    return {
        "Id": f"m{n}",
        "Name": f"Movie {n}",
        "Type": "Movie",
        "ProviderIds": {"Tmdb": str(1000 + n)},
        "DateCreated": f"2026-01-{n:02d}T00:00:00Z",
        "ProductionYear": 2020,
        "ImageTags": {"Primary": "tag"},
        "Path": f"/data/movies/{n}.mkv",
        "_library": library,
        **extra,
    }


@pytest.fixture
def jf():
    """The fake server: items by library, `down` refuses every call; `calls` counts the requests."""
    state = {"items": [], "down": False, "calls": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if state["down"]:
            raise httpx.ConnectError("refused")
        path = request.url.path
        if path == "/Library/VirtualFolders":
            return httpx.Response(200, json=FOLDERS)
        if path == "/System/Info/Public":
            return httpx.Response(200, json={"Id": "server1"})
        if path == "/Items":
            p = request.url.params
            assert p["userId"] == JF_USER
            assert p["includeItemTypes"] == "Movie,Series"  # never episodes
            found = [i for i in state["items"] if i["_library"] == p["parentId"]]
            return httpx.Response(200, json={"Items": found[: int(p["limit"])]})
        return httpx.Response(404)

    async def override():
        async with JellyfinClient(
            "http://jellyfin.test", "jf-key", transport=httpx.MockTransport(handle)
        ) as c:
            yield c

    app.dependency_overrides[get_jellyfin] = override
    state["override"] = override
    yield state
    app.dependency_overrides.clear()


@pytest.fixture
def client(db, jf, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "jellyfin_public_url", PUBLIC)
    monkeypatch.setattr(settings, "radarr_guest_root_folder", "/data/guest/m")
    monkeypatch.setattr(settings, "sonarr_guest_root_folder", "/data/guest/t/")
    recent_mod._cache.clear()
    c = TestClient(app, base_url="https://testserver")
    user = dbmod.upsert_user(db, JF_USER, "ana", "guest")
    c.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    return c


def get(client):
    r = client.get("/api/recent")
    assert r.status_code == 200
    return r.json()


def test_main_titles_come_back_as_play_hits_newest_first(client, jf):
    series = {
        "Id": "s1",
        "Name": "Show",
        "Type": "Series",
        "ProviderIds": {"Tvdb": "77"},
        "DateCreated": "2026-02-01T00:00:00Z",
        "_library": TV,
    }
    jf["items"] = [movie(1), movie(2), series]
    out = get(client)
    assert [h["title"] for h in out] == ["Show", "Movie 2", "Movie 1"]
    show, film = out[0], out[1]
    assert show["kind"] == "series" and show["tvdb_id"] == 77 and show["tmdb_id"] is None
    assert show["poster"] is None  # no image tag
    assert film["state"] == "play" and film["tmdb_id"] == 1002 and film["year"] == 2020
    assert film["play_url"] == f"{PUBLIC}/web/#/details?id=m2"
    assert film["app_url"] == f"swiftfin://server1/{JF_USER}/item/m2"
    assert film["poster"] == "/api/img/jf/m2/poster"


def test_guest_libraries_never_appear_even_when_jellyfin_returns_them(client, jf, monkeypatch):
    # Jellyfin ignores the library filter here and answers with guest items for every library.
    jf["items"] = [movie(1)]

    def everything(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/Library/VirtualFolders":
            return httpx.Response(200, json=FOLDERS)
        if request.url.path == "/System/Info/Public":
            return httpx.Response(200, json={"Id": "server1"})
        guest = movie(5, GUEST_MOVIES, Path="/data/guest/m/guest.mkv")
        guest_show = {**movie(6), "Id": "s6", "Type": "Series", "ProviderIds": {"Tvdb": "9"}}
        guest_show["Path"] = "/data/guest/t/Show"
        return httpx.Response(200, json={"Items": [guest, guest_show, movie(1)]})

    async def override():
        async with JellyfinClient("http://jf.test", "k", transport=httpx.MockTransport(everything)) as c:
            yield c

    app.dependency_overrides[get_jellyfin] = override
    assert [h["title"] for h in get(client)] == ["Movie 1"]


def test_only_main_libraries_are_read(client, jf):
    asked: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/Library/VirtualFolders":
            return httpx.Response(200, json=FOLDERS)
        asked.append(request.url.params.get("parentId", ""))
        return httpx.Response(200, json={"Items": []})

    async def override():
        async with JellyfinClient("http://jf.test", "k", transport=httpx.MockTransport(handle)) as c:
            yield c

    app.dependency_overrides[get_jellyfin] = override
    assert get(client) == []
    assert sorted(asked) == sorted([MOVIES, TV])  # not guest, Coming Soon, YouTube or Commercials


def test_at_most_twelve_and_one_tile_per_title(client, jf):
    jf["items"] = [movie(n) for n in range(1, 21)] + [movie(1)]  # a repeated id shows once
    out = get(client)
    assert len(out) == 12
    assert out[0]["title"] == "Movie 20"
    assert len({h["tmdb_id"] for h in out}) == 12


def test_titles_without_an_id_are_dropped(client, jf):
    nameless = movie(2)
    nameless["ProviderIds"] = {"Imdb": "tt1"}
    jf["items"] = [movie(1), nameless]
    assert [h["title"] for h in get(client)] == ["Movie 1"]


def test_jellyfin_down_gives_an_empty_list(client, jf):
    jf["down"] = True
    assert get(client) == []


def test_the_answer_is_kept_for_a_few_minutes(client, jf):
    jf["items"] = [movie(1)]
    get(client)
    calls = jf["calls"]
    assert [h["title"] for h in get(client)] == ["Movie 1"]
    assert jf["calls"] == calls


def test_signed_out_is_refused(db, jf):
    assert TestClient(app, base_url="https://testserver").get("/api/recent").status_code == 401
