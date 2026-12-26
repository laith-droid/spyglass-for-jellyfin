import asyncio
import logging
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import search as search_mod
from app.api.auth import get_jellyfin
from app.api.estimate import get_arrs, get_estimator
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.estimate import DEFAULT_EPISODES_PER_SEASON, Estimator
from app.integrations import jellyfin as jellyfin_mod
from app.integrations.jellyfin import JellyfinClient
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app
from app.search import app_link, jellyfin_index, poster_url
from tests.fake_arr import API_KEY, BASE_URL, FakeArr
from tests.fake_jellyfin import items_response

GB = 1024**3
PUBLIC = "https://media.example"
JF_USER = "jf-ana"
SERVER_ID = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
JF_USERS = {JF_USER, "jf-ben", "bad id"}

POSTER = [{"coverType": "poster", "remoteUrl": "https://image.tmdb.org/t/p/original/p.jpg"}]
MOVIE_LOOKUP = [
    # In Radarr and in Jellyfin (main library).
    {"title": "Dune", "tmdbId": 438631, "year": 2021, "id": 1, "images": POSTER},
    # In Jellyfin's main library but unknown to Radarr: still Play.
    {"title": "Dune Classic", "tmdbId": 2000, "year": 1965},
    # Nowhere yet: Request.
    {"title": "Dune", "tmdbId": 841, "year": 1984},
    # In Radarr, not in Jellyfin yet (downloading): neither Play nor Request.
    {"title": "Dune: Part Three", "tmdbId": 1000, "year": 2026, "id": 7},
]
SERIES_LOOKUP = [
    {
        "title": "Dune: Prophecy",
        "tvdbId": 400,
        "year": 2024,
        "id": 3,
        "seasons": [
            {"seasonNumber": 0, "statistics": {"totalEpisodeCount": 2, "episodeFileCount": 0}},
            {"seasonNumber": 2, "monitored": True, "statistics": {"totalEpisodeCount": 6}},
            {
                "seasonNumber": 1,
                "monitored": True,
                "statistics": {"totalEpisodeCount": 6, "episodeFileCount": 6},
            },
            {"seasonNumber": 3, "statistics": {"totalEpisodeCount": 8}},
        ],
    },
    {"title": "Dune Tales", "tvdbId": 500, "seasons": [{"seasonNumber": 1}]},
]
JELLYFIN_ITEMS = [
    {"Id": "jf-dune", "Name": "Dune", "Type": "Movie", "ProviderIds": {"Tmdb": "438631"}},
    {
        "Id": "jf-classic",
        "Name": "Dune Classic",
        "Type": "Movie",
        "ProviderIds": {"Tmdb": "2000", "Imdb": "tt1"},
    },
    {"Id": "jf-prophecy", "Name": "Dune: Prophecy", "Type": "Series", "ProviderIds": {"Tvdb": "400"}},
    {"Id": "jf-nothing", "Type": "Movie"},
    {"Id": "jf-episode", "Type": "Episode", "ProviderIds": {"Tmdb": "841"}},
]
# Library the medians come from: one 4 GB movie, one series of 10 episodes of 1 GB.
LIBRARY_MOVIES = [{"id": 1, "title": "a", "tmdbId": 1, "sizeOnDisk": 4 * GB}]
GUEST_TV = "/guest/tv"
# Series 3 (Dune: Prophecy) lives in the guest library unless a test moves it.
LIBRARY_SERIES = [
    {
        "id": 3,
        "title": "b",
        "tvdbId": 1,
        "path": f"{GUEST_TV}/b",
        "statistics": {"episodeFileCount": 10, "sizeOnDisk": 10 * GB},
    }
]


@pytest.fixture
def arr(fake_arr: FakeArr):
    fake = fake_arr  # one fake serves both Radarr and Sonarr paths
    fake.on("GET", "/movie/lookup", MOVIE_LOOKUP)
    fake.on("GET", "/series/lookup", SERIES_LOOKUP)
    fake.on("GET", "/movie", LIBRARY_MOVIES)
    fake.on("GET", "/series", LIBRARY_SERIES)
    return fake


@pytest.fixture
def jellyfin_requests():
    return []


@pytest.fixture
def jellyfin_library():
    return list(JELLYFIN_ITEMS)


@pytest.fixture
def jellyfin_mode():
    # state "up", "down" (connection refused) or "rejected" (401 to the API key).
    return {"state": "up"}


@pytest.fixture
def server_info():
    # What GET /System/Info/Public answers: its status, its body, and every request made to it.
    return {"status": 200, "body": {"Id": SERVER_ID, "ServerName": "media"}, "requests": []}


@pytest.fixture
def client(db, arr, jellyfin_requests, jellyfin_library, jellyfin_mode, server_info, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "jellyfin_public_url", PUBLIC)
    monkeypatch.setattr(settings, "radarr_quality_profile_id", 0)
    monkeypatch.setattr(settings, "sonarr_quality_profile_id", 0)
    monkeypatch.setattr(settings, "sonarr_guest_root_folder", GUEST_TV)

    def fake_jellyfin(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/System/Info/Public":
            # Kept apart from jellyfin_requests, which counts the library listing.
            server_info["requests"].append(request)
            if server_info["status"] is None:
                raise httpx.ConnectError("refused")
            return httpx.Response(server_info["status"], json=server_info["body"])
        jellyfin_requests.append(request)
        if jellyfin_mode["state"] == "down":
            raise httpx.ConnectError("refused")
        if jellyfin_mode["state"] == "rejected":
            return httpx.Response(401, text="Unauthorized")
        if request.method == "GET" and request.url.path == "/Items":
            assert request.url.params["userId"] in JF_USERS
            # Like the real server: unknown parameters (id filters) are ignored.
            return items_response(jellyfin_library, request.url.params)
        return httpx.Response(404)

    async def arrs_override():
        async with (
            RadarrClient(BASE_URL, API_KEY, transport=arr.transport) as radarr,
            SonarrClient(BASE_URL, API_KEY, transport=arr.transport) as sonarr,
        ):
            yield radarr, sonarr

    async def jellyfin_override():
        transport = httpx.MockTransport(fake_jellyfin)
        async with JellyfinClient("http://jellyfin.test", "jf-key", transport=transport) as jf:
            yield jf

    est = Estimator()
    app.dependency_overrides[get_estimator] = lambda: est
    app.dependency_overrides[get_arrs] = arrs_override
    app.dependency_overrides[get_jellyfin] = jellyfin_override
    c = TestClient(app, base_url="https://testserver")
    user = dbmod.upsert_user(db, JF_USER, "ana", "guest")
    c.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    yield c
    app.dependency_overrides.clear()


def hits(client, q="dune"):
    r = client.get("/api/search", params={"q": q})
    assert r.status_code == 200, r.text
    assert r.json()["missing"] is None
    return {(h["kind"], h["tmdb_id"] or h["tvdb_id"]): h for h in r.json()["hits"]}


def test_title_in_main_library_shows_play_never_request(client):
    found = hits(client)
    for tmdb, item in ((438631, "jf-dune"), (2000, "jf-classic")):
        movie = found[("movie", tmdb)]
        assert movie["state"] == "play"
        assert movie["play_url"] == f"{PUBLIC}/web/#/details?id={item}"
        assert movie["estimate"] is None


def test_new_movie_shows_request_with_estimate(client):
    movie = hits(client)[("movie", 841)]
    assert movie["state"] == "request" and movie["estimate"] == 4 * GB and movie["play_url"] is None


def test_movie_already_in_radarr_is_not_requestable(client):
    movie = hits(client)[("movie", 1000)]
    assert movie["state"] == "added" and movie["estimate"] is None


def test_seasons_have_their_own_state(client):
    show = hits(client)[("series", 400)]
    assert show["state"] == "play" and show["play_url"] == f"{PUBLIC}/web/#/details?id=jf-prophecy"
    seasons = [(s["number"], s["state"], s["estimate"]) for s in show["seasons"]]
    # Specials are left out; seasons are in order.
    assert seasons == [(1, "play", None), (2, "added", None), (3, "request", 8 * GB)]


def test_new_show_requests_each_season(client):
    show = hits(client)[("series", 500)]
    assert show["state"] == "request" and show["play_url"] is None
    assert show["seasons"] == [
        {
            "number": 1,
            "episodes": DEFAULT_EPISODES_PER_SEASON,
            "state": "request",
            "estimate": 10 * GB,
            "guessed": True,  # Sonarr's lookup has no episode count: shown as "about"
            "main_library": False,
            "asked": False,
        }
    ]


def test_on_server_titles_are_anchorable_and_requested_ones_are_not(client):
    found = hits(client)
    assert found[("movie", 438631)]["anchorable"] is True
    assert found[("movie", 1000)]["anchorable"] is False  # Requested: on its way
    assert found[("movie", 841)]["anchorable"] is False  # nobody has it
    assert found[("series", 500)]["anchorable"] is False


def test_show_with_mixed_seasons_is_anchorable(client):
    show = hits(client)[("series", 400)]  # in the guest library: Sonarr keeps it under the guest root
    assert [s["state"] for s in show["seasons"]] == ["play", "added", "request"]
    assert show["anchorable"] is True


def test_guest_library_show_season_can_be_requested(client):
    season3 = hits(client)[("series", 400)]["seasons"][-1]
    assert season3["state"] == "request" and season3["estimate"] == 8 * GB
    assert season3["main_library"] is False
    assert season3["guessed"] is False  # Sonarr knows the real count


@pytest.mark.parametrize("folder", ["path", "rootFolderPath"])
def test_main_library_show_season_is_marked_for_asking(client, arr, folder):
    # Same check as the request: neither the path nor the root folder is under the guest root.
    arr.on("GET", "/series", [{**LIBRARY_SERIES[0], "path": "/media/tv/b", folder: "/media/tv"}])
    seasons = {s["number"]: s for s in hits(client)[("series", 400)]["seasons"]}
    assert seasons[3]["state"] == "request" and seasons[3]["main_library"] is True
    # Admins add it and guests ask for it, both with the size estimate.
    assert seasons[3]["estimate"] == 8 * GB and seasons[3]["asked"] is False
    # Seasons already on the server keep their own state.
    assert not seasons[1]["main_library"] and not seasons[2]["main_library"]
    # A show Sonarr does not have is still requestable.
    tales = hits(client)[("series", 500)]["seasons"][0]
    assert tales["main_library"] is False and tales["estimate"] == 10 * GB


def test_main_library_check_reads_the_series_list_at_most_once(client, arr):
    def series_list_reads():
        return [r for r in arr.requests if r.url.path == "/api/v3/series" and "tvdbId" not in r.url.params]

    hits(client)
    first = len(series_list_reads())
    hits(client)
    assert len(series_list_reads()) - first == 1
    # No Sonarr hit with a season to request: no list read at all.
    arr.on("GET", "/series/lookup", [SERIES_LOOKUP[1]])
    before = len(series_list_reads())
    hits(client)
    assert len(series_list_reads()) == before


def test_movies_and_shows_are_interleaved(client):
    kinds = [h["kind"] for h in client.get("/api/search", params={"q": "dune"}).json()["hits"]]
    assert kinds == ["movie", "series", "movie", "series", "movie", "movie"]


def test_search_only_reads_and_stays_cheap_on_a_warm_cache(client, arr, jellyfin_requests):
    hits(client)
    hits(client)
    # Only reads: nothing is added, nothing is searched for (the fixture also rejects /command).
    assert {r.method for r in arr.requests} == {"GET"}
    assert {r.method for r in jellyfin_requests} == {"GET"}
    paths = [r.url.path for r in arr.requests]
    # Each search is two lookups, plus one Sonarr series list read for the main-library check (a hit
    # in Sonarr has a season to request); the arr library lists are read once for the medians and the
    # Jellyfin library once for the cache window.
    assert paths.count("/api/v3/movie/lookup") == 2 and paths.count("/api/v3/series/lookup") == 2
    assert paths.count("/api/v3/movie") == 1 and paths.count("/api/v3/series") == 1 + 2
    assert len(jellyfin_requests) == 1


def test_title_and_year_finds_main_library_movie_radarr_does_not_track(client, jellyfin_requests):
    # Jellyfin's name search finds nothing for "dune classic 1965"; the id match on the library does.
    movie = hits(client, q="dune classic 1965")[("movie", 2000)]
    assert movie["state"] == "play" and movie["play_url"] == f"{PUBLIC}/web/#/details?id=jf-classic"
    assert all("searchTerm" not in r.url.params for r in jellyfin_requests)


def test_match_beyond_fifty_name_matches_still_plays(client, jellyfin_library):
    # A broad term matches many library titles by name; the one we want would sit past item 50.
    jellyfin_library[:0] = [
        {"Id": f"jf-other-{n}", "Type": "Movie", "ProviderIds": {"Tmdb": str(90000 + n)}} for n in range(60)
    ]
    movie = hits(client, q="the")[("movie", 2000)]
    assert movie["state"] == "play" and movie["play_url"] == f"{PUBLIC}/web/#/details?id=jf-classic"


def test_library_titles_past_the_first_page_still_play(
    client, jellyfin_library, jellyfin_requests, monkeypatch
):
    # The real server ignores id filters and answers with its library in pages; the asked titles sit
    # behind unrelated ones. They must still show Play, and a title not on the server must not.
    monkeypatch.setattr(jellyfin_mod, "LIBRARY_PAGE", 8)
    jellyfin_library[1:1] = [
        {
            "Id": f"jf-alien-{n}",
            "Name": f"Alien {n}",
            "Type": "Movie",
            "ProviderIds": {"Tmdb": str(90000 + n)},
        }
        for n in range(20)
    ]
    found = hits(client)
    assert found[("movie", 438631)]["state"] == "play"
    assert found[("movie", 2000)]["state"] == "play"
    assert found[("series", 400)]["state"] == "play"
    assert found[("movie", 841)]["state"] == "request"
    # 24 movies and series (the episode is not listed): three full pages, one listing.
    assert [r.url.params["startIndex"] for r in jellyfin_requests] == ["0", "8", "16"]


def test_library_listing_is_cached_for_a_few_minutes(client, jellyfin_requests, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(jellyfin_mod.time, "monotonic", lambda: clock[0])
    hits(client)
    clock[0] += jellyfin_mod.LIBRARY_CACHE_SECONDS - 1
    hits(client, q="dune classic")
    assert len(jellyfin_requests) == 1
    clock[0] += 1
    hits(client)
    assert len(jellyfin_requests) == 2


def test_nothing_on_the_server_is_one_jellyfin_call(client, jellyfin_library, jellyfin_requests):
    jellyfin_library.clear()
    found = hits(client)
    assert found[("movie", 841)]["state"] == "request"
    assert found[("movie", 2000)]["state"] == "request"
    assert len(jellyfin_requests) == 1
    assert "searchTerm" not in jellyfin_requests[0].url.params


def test_no_lookup_hits_skips_jellyfin(client, arr, jellyfin_requests):
    arr.on("GET", "/movie/lookup", [])
    arr.on("GET", "/series/lookup", [])
    assert hits(client) == {}
    assert jellyfin_requests == []


@pytest.mark.parametrize("q", ["", "a", "  b  ", "x" * 101])
def test_query_must_be_reasonable(client, q):
    assert client.get("/api/search", params={"q": q}).status_code == 422


def test_jellyfin_down_offers_nothing(client):
    async def down():
        transport = httpx.MockTransport(lambda r: httpx.Response(500))
        async with JellyfinClient("http://jellyfin.test", "jf-key", transport=transport) as jf:
            yield jf

    app.dependency_overrides[get_jellyfin] = down
    assert client.get("/api/search", params={"q": "dune"}).status_code == 502


def partial(client) -> tuple[set[str], str | None]:
    r = client.get("/api/search", params={"q": "dune"})
    assert r.status_code == 200, r.text
    return {h["kind"] for h in r.json()["hits"]}, r.json()["missing"]


def test_show_lookup_failing_still_returns_movies(client, arr):
    arr.on("GET", "/series/lookup", status=503)
    assert partial(client) == ({"movie"}, "shows")


def test_movie_lookup_failing_still_returns_shows(client, arr):
    arr.on("GET", "/movie/lookup", status=503)
    assert partial(client) == ({"series"}, "movies")


async def slow(_request: httpx.Request) -> httpx.Response:
    await asyncio.sleep(5)
    return httpx.Response(200, json=[])


@pytest.mark.parametrize(
    ("path", "kinds", "missing"),
    [
        ("/series/lookup", {"movie"}, "shows"),
        ("/movie/lookup", {"series"}, "movies"),
    ],
)
def test_slow_lookup_does_not_hold_up_the_other(client, arr, monkeypatch, path, kinds, missing):
    monkeypatch.setattr(search_mod, "LOOKUP_TIMEOUT", 0.05)
    arr.on_call("GET", path, slow)
    started = time.monotonic()
    assert partial(client) == (kinds, missing)
    assert time.monotonic() - started < 2


def test_both_lookups_failing_says_search_is_unavailable(client, arr):
    arr.on("GET", "/movie/lookup", status=503)
    arr.on("GET", "/series/lookup", status=503)
    r = client.get("/api/search", params={"q": "dune"})
    assert r.status_code == 502
    assert r.json()["detail"] == "Search is not available right now. Try again in a few minutes."


def test_jellyfin_unreachable_says_so(client, jellyfin_mode):
    jellyfin_mode["state"] = "down"
    r = client.get("/api/search", params={"q": "dune"})
    assert r.status_code == 502
    assert r.json()["detail"] == "Jellyfin is not reachable right now"


def test_rejected_api_key_says_so_and_logs_once_without_the_key(client, jellyfin_mode, caplog, monkeypatch):
    monkeypatch.setattr(jellyfin_mod, "_last_key_warning", None)
    jellyfin_mode["state"] = "rejected"
    with caplog.at_level(logging.WARNING, logger="app.integrations.jellyfin"):
        for _ in range(3):
            r = client.get("/api/search", params={"q": "dune"})
            assert r.status_code == 502
            assert r.json()["detail"] == (
                "Spyglass can't sign in to Jellyfin. Ask the admin to check its API key."
            )
            assert "jf-key" not in r.text
    warnings = [rec for rec in caplog.records if rec.name == "app.integrations.jellyfin"]
    assert len(warnings) == 1
    assert warnings[0].levelno == logging.WARNING
    assert "jf-key" not in caplog.text


def test_rejected_key_is_logged_again_after_the_interval(monkeypatch, caplog):
    clock = [1000.0]
    monkeypatch.setattr(jellyfin_mod.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(jellyfin_mod, "_last_key_warning", None)
    with caplog.at_level(logging.WARNING, logger="app.integrations.jellyfin"):
        jellyfin_mod._warn_key_rejected(401)
        clock[0] += jellyfin_mod.KEY_WARNING_INTERVAL - 1
        jellyfin_mod._warn_key_rejected(401)
        clock[0] += 1
        jellyfin_mod._warn_key_rejected(403)
    assert len(caplog.records) == 2


def test_needs_sign_in(client):
    client.cookies.clear()
    assert client.get("/api/search", params={"q": "dune"}).status_code == 401


def test_poster_url_only_https():
    assert poster_url(POSTER) == "/api/img/tmdb/poster/p.jpg"
    assert poster_url([{"coverType": "poster", "remoteUrl": "http://x/p.jpg"}]) is None
    assert poster_url([{"coverType": "fanart", "remoteUrl": "https://x/f.jpg"}]) is None


def test_jellyfin_index_ignores_odd_items():
    movies, series = jellyfin_index(
        JELLYFIN_ITEMS + [{"Id": "x", "Type": "Series", "ProviderIds": {"Tvdb": "n/a"}}]
    )
    assert movies == {438631: "jf-dune", 2000: "jf-classic"}
    assert series == {400: "jf-prophecy"}


def sign_in_as(client, db, jellyfin_id: str, name: str) -> None:
    user = dbmod.upsert_user(db, jellyfin_id, name, "guest")
    client.cookies.set(SESSION_COOKIE, make_session(user["id"]))


def test_play_hits_carry_the_swiftfin_link(client):
    found = hits(client)
    for key, item in (
        (("movie", 438631), "jf-dune"),
        (("movie", 2000), "jf-classic"),
        (("series", 400), "jf-prophecy"),
    ):
        assert found[key]["app_url"] == f"swiftfin://{SERVER_ID}/{JF_USER}/item/{item}"
    # Nothing to play, nothing to open.
    assert found[("movie", 841)]["app_url"] is None
    assert found[("movie", 1000)]["app_url"] is None
    assert found[("series", 500)]["app_url"] is None


def test_each_user_gets_their_own_id_in_the_link(client, db):
    sign_in_as(client, db, "jf-ben", "ben")
    movie = hits(client)[("movie", 438631)]
    assert movie["app_url"] == f"swiftfin://{SERVER_ID}/jf-ben/item/jf-dune"


def test_server_id_is_read_once_without_the_api_key(client, server_info):
    hits(client)
    hits(client, q="dune classic")
    assert len(server_info["requests"]) == 1
    assert "jf-key" not in server_info["requests"][0].headers["Authorization"]


def test_unusable_link_parts_give_no_app_link(client, db, jellyfin_library):
    jellyfin_library[0] = {**jellyfin_library[0], "Id": "jf/dune?x"}
    found = hits(client)
    assert found[("movie", 438631)]["app_url"] is None
    assert found[("movie", 438631)]["play_url"] == f"{PUBLIC}/web/#/details?id=jf%2Fdune%3Fx"
    assert found[("movie", 2000)]["app_url"] is not None
    sign_in_as(client, db, "bad id", "cy")
    assert hits(client)[("movie", 2000)]["app_url"] is None


@pytest.mark.parametrize(
    "status, body", [(None, {}), (500, {}), (200, {"ServerName": "media"}), (200, {"Id": "a b"})]
)
def test_system_info_failing_still_returns_results(client, server_info, status, body):
    server_info["status"], server_info["body"] = status, body
    movie = hits(client)[("movie", 438631)]
    assert movie["state"] == "play" and movie["play_url"] == f"{PUBLIC}/web/#/details?id=jf-dune"
    assert movie["app_url"] is None


def test_server_id_is_tried_again_after_a_failure(client, server_info):
    server_info["status"] = 500
    assert hits(client)[("movie", 438631)]["app_url"] is None
    server_info["status"] = 200
    link = hits(client)[("movie", 438631)]["app_url"]
    assert link == f"swiftfin://{SERVER_ID}/{JF_USER}/item/jf-dune"


def test_app_link_format():
    assert app_link("abc-1", "U2", "i3") == "swiftfin://abc-1/U2/item/i3"
    bad = [(None, "u", "i"), ("s", "", "i"), ("s", "u", None), ("s/x", "u", "i"), ("s", "u", "i\n")]
    for parts in bad:
        assert app_link(*parts) is None
