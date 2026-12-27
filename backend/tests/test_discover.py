"""Filters, people and Browse rows from Seerr (app.discover), and the fall-back to Radarr/Sonarr."""

# Fixtures are shared with the search tests by import, which ruff reads as a redefinition.
# ruff: noqa: F811

import asyncio

import httpx
import pytest

from app import discover as discover_mod
from app.api.search import get_seerr
from app.discover import Filters, credit_candidates, discover_params
from app.integrations.seerr import SeerrClient
from app.main import app
from tests.test_search import (  # noqa: F401  (fixtures shared with the search tests)
    GB,
    PUBLIC,
    arr,
    client,
    jellyfin_library,
    jellyfin_mode,
    jellyfin_requests,
    server_info,
)

SEERR_URL = "http://seerr.test"
SEERR_KEY = "seerr-key"

PERSON = {
    "id": 6384,
    "mediaType": "person",
    "name": "Keanu Reeves",
    "profilePath": "/keanu.jpg",
    "knownForDepartment": "Acting",
    "knownFor": [{"mediaType": "movie", "title": "The Matrix"}, {"mediaType": "movie", "title": "John Wick"}],
}
SEARCH = [
    PERSON,
    {
        "id": 438631,
        "mediaType": "movie",
        "title": "Dune",
        "releaseDate": "2021-09-15",
        "posterPath": "/dune.jpg",
        "voteAverage": 7.8,
        "originalLanguage": "en",
        "genreIds": [878, 12],
    },
    {
        "id": 841,
        "mediaType": "movie",
        "title": "Dune",
        "releaseDate": "1984-12-14",
        "voteAverage": 6.3,
        "originalLanguage": "en",
        "genreIds": [878],
    },
    {
        "id": 90001,
        "mediaType": "tv",
        "name": "Dune: Prophecy",
        "firstAirDate": "2024-11-17",
        "genreIds": [10765],
    },
    {"id": 90002, "mediaType": "tv", "name": "Duneless", "firstAirDate": "2020-01-01", "genreIds": [18]},
]
TV = {90001: {"externalIds": {"tvdbId": 400}}, 90002: {"externalIds": {"tvdbId": None}}}
CREDITS = {
    "cast": [
        {"id": 245891, "mediaType": "movie", "title": "John Wick", "releaseDate": "2014-10-24"},
        {
            "id": 603,
            "mediaType": "movie",
            "title": "The Matrix",
            "releaseDate": "1999-03-30",
            "posterPath": "/m.jpg",
        },
        {"id": 90001, "mediaType": "tv", "name": "Dune: Prophecy", "firstAirDate": "2024-11-17"},
        {"id": 1, "mediaType": "movie", "title": "Undated"},
        {"id": 603, "mediaType": "movie", "title": "The Matrix", "releaseDate": "1999-03-30"},
    ],
    "crew": [
        {
            "id": 999,
            "mediaType": "movie",
            "title": "Directed",
            "releaseDate": "2021-12-22",
            "job": "Director",
        },
        {"id": 998, "mediaType": "movie", "title": "Sound", "releaseDate": "2021-12-22", "job": "Sound"},
    ],
}


class FakeSeerr:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.mode = "up"  # "up", "down" (connection refused) or "error" (500)
        self.tv = dict(TV)
        self.search = list(SEARCH)
        self.credits = CREDITS
        self.discover: dict[str, list] = {"movies": [], "tv": [], "trending": []}

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.mode == "down":
            raise httpx.ConnectError("refused")
        if self.mode == "error":
            return httpx.Response(500)
        if request.headers.get("X-Api-Key") != SEERR_KEY:
            return httpx.Response(401)
        path = request.url.path.removeprefix("/api/v1")
        if path == "/search":
            return httpx.Response(200, json={"results": self.search})
        if path.startswith("/discover/"):
            return httpx.Response(200, json={"results": self.discover[path.rsplit("/", 1)[1]]})
        if path.startswith("/person/") and path.endswith("/combined_credits"):
            return httpx.Response(200, json=self.credits)
        if path.startswith("/person/"):
            return httpx.Response(
                200, json={"id": 6384, "name": "Keanu Reeves", "knownForDepartment": "Acting"}
            )
        if path.startswith("/tv/") and int(path.rsplit("/", 1)[1]) in self.tv:
            return httpx.Response(200, json=self.tv[int(path.rsplit("/", 1)[1])])
        return httpx.Response(404)

    def paths(self) -> list[str]:
        return [r.url.path.removeprefix("/api/v1") for r in self.requests]


@pytest.fixture
def seerr(client, monkeypatch):  # noqa: F811
    fake = FakeSeerr()
    monkeypatch.setattr(discover_mod, "_tvdb_ids", {})
    monkeypatch.setattr(discover_mod, "_service_cache", {})

    async def override():
        async with SeerrClient(SEERR_URL, SEERR_KEY, transport=httpx.MockTransport(fake.handle)) as s:
            yield s

    app.dependency_overrides[get_seerr] = override
    return fake


def get(client, path, **params):
    r = client.get(path, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def by_title(hits):
    return {(h["title"], h["year"]): h for h in hits}


# --- filter → query mapping ----------------------------------------------------------------------


def test_scifi_1990s_rating_filters_map_to_each_kinds_query():
    f = Filters(genre="scifi", year_from=1990, year_to=2000, min_rating=7, runtime_min=80, runtime_max=150)
    assert discover_params("movie", f) == {
        "sortBy": "popularity.desc",
        "page": 1,
        "genre": 878,
        "primaryReleaseDateGte": "1990-01-01",
        "primaryReleaseDateLte": "2000-12-31",
        "voteAverageGte": 7.0,
        "withRuntimeGte": 80,
        "withRuntimeLte": 150,
    }
    tv = discover_params("tv", f)
    assert tv is not None and tv["genre"] == 10765
    assert tv["firstAirDateGte"] == "1990-01-01" and tv["firstAirDateLte"] == "2000-12-31"
    assert "primaryReleaseDateGte" not in tv


def test_no_filters_is_just_popular_and_language_is_passed_on():
    assert discover_params("movie", Filters()) == {"sortBy": "popularity.desc", "page": 1}
    assert discover_params("tv", Filters(language="ja"))["language"] == "ja"


def test_a_genre_the_kind_lacks_matches_nothing_for_that_kind():
    assert discover_params("tv", Filters(genre="horror")) is None
    assert discover_params("movie", Filters(genre="horror")) is not None


def test_unknown_genre_and_language_are_dropped():
    clean = Filters(genre="'; drop", language="english!").clean()
    assert clean.genre is None and clean.language is None


def test_filtered_browse_asks_seerr_with_the_mapped_query(client, seerr):
    seerr.discover["movies"] = [
        {
            "id": 603,
            "title": "The Matrix",
            "releaseDate": "1999-03-30",
            "voteAverage": 8.2,
            "genreIds": [878],
        },
        {"id": 604, "title": "Low", "releaseDate": "1999-03-30", "voteAverage": 5, "genreIds": [878]},
    ]
    body = get(
        client,
        "/api/discover",
        row="filtered",
        type="movie",
        genre="scifi",
        year_from=1990,
        year_to=2000,
        min_rating=7,
    )
    # Seerr is asked with the mapped query, once, for movies only.
    (call,) = [r for r in seerr.requests if r.url.path.endswith("/discover/movies")]
    assert call.url.params["genre"] == "878"
    assert call.url.params["primaryReleaseDateGte"] == "1990-01-01"
    assert call.url.params["voteAverageGte"] == "7.0"
    assert not [p for p in seerr.paths() if p.endswith("/discover/tv")]
    # Sensible titles with a state each; the low-rated one is dropped.
    assert [h["title"] for h in body["hits"]] == ["The Matrix"]
    assert body["hits"][0]["state"] == "request" and body["hits"][0]["estimate"] == 4 * GB


def test_availability_filter_keeps_what_is_on_the_server_or_requestable(client, seerr):
    server = get(client, "/api/search", q="dune", availability="server")["hits"]
    assert {(h["title"], h["year"]) for h in server} == {("Dune", 2021), ("Dune: Prophecy", 2024)}
    assert {h["state"] for h in server} == {"play"}
    request = get(client, "/api/search", q="dune", availability="request")["hits"]
    assert [(h["title"], h["year"]) for h in request] == [("Dune", 1984)]


# --- search: people and titles ---------------------------------------------------------------------


def test_search_returns_the_person_first_with_a_photo_and_known_for(client, seerr):
    body = get(client, "/api/search", q="keanu reeves")
    assert body["people"] == [
        {
            "id": 6384,
            "name": "Keanu Reeves",
            "photo": "/api/img/tmdb/poster/keanu.jpg",
            "known_for": "The Matrix, John Wick",
        }
    ]
    assert body["limited"] is False


def test_a_whole_name_query_puts_people_first(client, seerr):
    assert get(client, "/api/search", q="keanu reeves")["people_first"] is True
    assert get(client, "/api/search", q="  KEANU   Reeves matrix")["people_first"] is True


def test_a_title_query_keeps_people_below_the_titles(client, seerr):
    body = get(client, "/api/search", q="dune")
    assert body["people_first"] is False
    assert len(body["people"]) <= 3 and body["hits"]
    body = get(client, "/api/search", q="keanu")  # only part of the name
    assert body["people_first"] is False and len(body["people"]) == 1


def test_strong_match_ignores_case_and_accents():
    from app.discover import strong_match

    assert strong_match("zoe saldana", "Zoë Saldaña")
    assert strong_match("ZENDAYA", "Zendaya")
    assert not strong_match("dune", "Dune Kossatz")
    assert not strong_match("", "Zendaya")


def test_search_titles_have_states_from_the_server(client, seerr):
    found = by_title(get(client, "/api/search", q="dune")["hits"])
    dune = found[("Dune", 2021)]
    assert dune["state"] == "play" and dune["play_url"] == f"{PUBLIC}/web/#/details?id=jf-dune"
    assert dune["poster"] == "/api/img/tmdb/poster/dune.jpg"
    old = found[("Dune", 1984)]
    assert old["state"] == "request" and old["estimate"] == 4 * GB


def test_search_filters_apply_to_typed_searches(client, seerr):
    body = get(client, "/api/search", q="dune", type="movie", year_from=2000, min_rating=7)
    assert [(h["title"], h["year"]) for h in body["hits"]] == [("Dune", 2021)]
    assert body["people"] == []  # filtered searches are about titles
    body = get(client, "/api/search", q="dune", genre="drama")
    assert [h["title"] for h in body["hits"]] == ["Duneless"]


# --- TV ids ---------------------------------------------------------------------------------------


def test_show_is_resolved_to_its_tvdb_id_before_it_gets_a_state(client, seerr):
    found = by_title(get(client, "/api/search", q="dune")["hits"])
    show = found[("Dune: Prophecy", 2024)]
    assert show["tvdb_id"] == 400 and show["tmdb_id"] is None
    # TVDB 400 is in Jellyfin: Play, found by the TVDB id and not the TMDB one.
    assert show["state"] == "play" and show["play_url"] == f"{PUBLIC}/web/#/details?id=jf-prophecy"
    assert "/tv/90001" in seerr.paths()


def test_show_without_a_tvdb_id_is_shown_but_cannot_be_requested(client, seerr):
    found = by_title(get(client, "/api/search", q="dune")["hits"])
    show = found[("Duneless", 2020)]
    assert show["tvdb_id"] is None and show["seasons"] == [] and show["estimate"] is None
    requestable = {h["title"] for h in get(client, "/api/search", q="dune", availability="request")["hits"]}
    assert "Duneless" not in requestable


def test_tvdb_ids_are_remembered_between_searches(client, seerr):
    get(client, "/api/search", q="dune")
    get(client, "/api/search", q="dune")
    assert seerr.paths().count("/tv/90001") == 1


# --- people pages ---------------------------------------------------------------------------------


def test_credits_are_distinct_newest_first_and_only_cast_and_directing():
    titles = [(c.title, c.year) for c in credit_candidates(CREDITS)]
    assert titles == [
        ("Dune: Prophecy", 2024),
        ("Directed", 2021),
        ("John Wick", 2014),
        ("The Matrix", 1999),
    ]


def test_credits_skip_self_appearances_and_titles_with_no_poster_and_no_year():
    credits = {
        "cast": [
            {
                "id": 1,
                "mediaType": "tv",
                "name": "Talk",
                "firstAirDate": "2020-01-01",
                "character": "Himself",
            },
            {
                "id": 2,
                "mediaType": "tv",
                "name": "Talk 2",
                "firstAirDate": "2020-01-01",
                "character": "Self - Guest",
            },
            {"id": 3, "mediaType": "movie", "title": "Real", "releaseDate": "2001-01-01", "character": "Neo"},
            {"id": 4, "mediaType": "movie", "title": "Posterless", "posterPath": "/p.jpg"},
            {"id": 5, "mediaType": "movie", "title": "Nothing"},
        ]
    }
    assert [c.title for c in credit_candidates(credits)] == ["Real", "Posterless"]


def test_person_page_lists_titles_with_their_usual_state(client, seerr, jellyfin_library):  # noqa: F811
    jellyfin_library.append({"Id": "jf-matrix", "Type": "Movie", "ProviderIds": {"Tmdb": "603"}})
    page = get(client, "/api/person/6384")
    assert page["person"]["name"] == "Keanu Reeves"
    hits = by_title(page["hits"])
    matrix = hits[("The Matrix", 1999)]
    assert matrix["state"] == "play" and matrix["play_url"] == f"{PUBLIC}/web/#/details?id=jf-matrix"
    assert hits[("John Wick", 2014)]["state"] == "request"
    assert [h["year"] for h in page["hits"]] == sorted((h["year"] for h in page["hits"]), reverse=True)


def test_person_page_keeps_older_titles_past_the_first_forty(client, seerr, jellyfin_library):  # noqa: F811
    jellyfin_library.append({"Id": "jf-matrix", "Type": "Movie", "ProviderIds": {"Tmdb": "603"}})
    recent = [
        {
            "id": 5000 + i,
            "mediaType": "movie",
            "title": f"Recent {i}",
            "releaseDate": f"{2024 - i % 20}-01-01",
        }
        for i in range(60)
    ]
    seerr.credits = {"cast": [*recent, CREDITS["cast"][1]], "crew": []}
    page = get(client, "/api/person/6384")
    assert len(page["hits"]) == 61
    matrix = by_title(page["hits"])[("The Matrix", 1999)]
    assert matrix["state"] == "play"


# --- Browse rows -----------------------------------------------------------------------------------


def test_browse_rows(client, seerr):
    seerr.discover["trending"] = [PERSON, SEARCH[1]]
    seerr.discover["movies"] = [SEARCH[2]]
    seerr.discover["tv"] = [{"id": 90001, "name": "Dune: Prophecy", "firstAirDate": "2024-11-17"}]
    assert [h["title"] for h in get(client, "/api/discover", row="trending")["hits"]] == ["Dune"]
    assert [h["year"] for h in get(client, "/api/discover", row="movies")["hits"]] == [1984]
    shows = get(client, "/api/discover", row="shows")["hits"]
    assert [(h["kind"], h["tvdb_id"]) for h in shows] == [("series", 400)]


def test_browse_without_seerr_is_a_502_not_a_crash(client, seerr):
    seerr.mode = "down"
    assert client.get("/api/discover", params={"row": "trending"}).status_code == 502
    assert client.get("/api/person/6384").status_code == 502


# --- Seerr down: the arrs still answer ----------------------------------------------------------------


@pytest.mark.parametrize("mode", ["down", "error"])
def test_search_still_works_through_the_arrs_when_seerr_is_down(client, seerr, mode):
    seerr.mode = mode
    body = get(client, "/api/search", q="dune")
    assert body["missing"] is None and body["people"] == [] and body["limited"] is False
    titles = {(h["kind"], h["tmdb_id"] or h["tvdb_id"]) for h in body["hits"]}
    assert ("movie", 438631) in titles and ("series", 400) in titles  # the Radarr/Sonarr hits


def test_search_works_when_seerr_is_not_set_up_at_all(client):
    # No Seerr override and no GL_SEERR_URL: the plain Radarr/Sonarr search.
    body = get(client, "/api/search", q="dune")
    assert ("movie", 438631) in {(h["kind"], h["tmdb_id"]) for h in body["hits"]}


def test_fallback_applies_the_filters_it_can_and_says_when_it_could_not(client, seerr):
    seerr.mode = "down"
    body = get(client, "/api/search", q="dune", type="movie", year_from=2000)
    assert {h["kind"] for h in body["hits"]} == {"movie"} and all(h["year"] >= 2000 for h in body["hits"])
    assert body["limited"] is False
    assert get(client, "/api/search", q="dune", min_rating=7)["limited"] is True


def test_a_slow_seerr_falls_back_within_the_budget(client, seerr, monkeypatch):
    monkeypatch.setattr(discover_mod, "SEERR_BUDGET", 0.05)
    original = seerr.handle

    def slow(request):
        import time

        time.sleep(0.3)
        return original(request)

    seerr.handle = slow  # type: ignore[method-assign]
    body = get(client, "/api/search", q="dune")
    assert body["people"] == [] and ("movie", 438631) in {(h["kind"], h["tmdb_id"]) for h in body["hits"]}


# --- Seerr is used for lookups only ----------------------------------------------------------------------


def test_only_lookups_are_ever_sent_to_seerr(client, seerr):
    get(client, "/api/search", q="dune")
    get(client, "/api/discover", row="trending")
    get(client, "/api/person/6384")
    assert seerr.requests
    assert {r.method for r in seerr.requests} == {"GET"}
    assert not [p for p in seerr.paths() if "request" in p]
    assert all(r.headers["X-Api-Key"] == SEERR_KEY for r in seerr.requests)


def test_odd_values_from_seerr_are_dropped(client, seerr):
    seerr.search = [
        {"id": 5, "mediaType": "movie", "title": "x" * 500, "releaseDate": "2020-01-01"},
        {"id": -3, "mediaType": "movie", "title": "Negative", "releaseDate": "2020-01-01"},
        {"id": 7, "mediaType": "movie", "title": "Bad poster", "posterPath": "//evil.example/x.jpg"},
        {"id": 8, "mediaType": "movie", "title": "Rated", "voteAverage": 99, "releaseDate": "oops"},
    ]
    hits = get(client, "/api/search", q="odd")["hits"]
    assert [h["title"] for h in hits] == ["Bad poster", "Rated"]
    assert all(h["poster"] is None for h in hits) and hits[1]["year"] == 0


def test_seerr_query_spaces_are_percent_20_not_plus():
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"results": []})

    async def run() -> None:
        async with SeerrClient(SEERR_URL, SEERR_KEY, transport=httpx.MockTransport(handle)) as s:
            await s.search("keanu reeves")

    asyncio.run(run())
    url = str(seen[0].url)
    assert "query=keanu%20reeves" in url and "+" not in url


# --- streaming service rows --------------------------------------------------------------------------


def discover_calls(seerr):
    return [r for r in seerr.requests if "/discover/" in r.url.path]


def test_popular_rows_ask_for_us_services_and_enough_ratings(client, seerr):
    get(client, "/api/discover", row="movies")
    get(client, "/api/discover", row="shows")
    calls = discover_calls(seerr)
    assert len(calls) == 2
    for call in calls:
        assert call.url.params["watchRegion"] == "US"
        assert call.url.params["voteCountGte"] == "25"
        assert call.url.params["watchProviders"] == "8|350|337|1899|9|15|386|2303|2616"
    # The filtered list is the guest's own question: none of that is added to it.
    seerr.requests.clear()
    get(client, "/api/discover", row="filtered", type="movie", genre="scifi")
    (call,) = discover_calls(seerr)
    assert "watchProviders" not in call.url.params and "voteCountGte" not in call.url.params


def test_service_rows_merge_by_date_without_future_titles(client, seerr):
    seerr.discover["movies"] = [
        {"id": 700, "title": "Not out", "releaseDate": "2999-01-01"},
        {"id": 438631, "title": "Dune", "releaseDate": "2021-09-15"},
        {"id": 841, "title": "Dune", "releaseDate": "1984-12-14"},
        {"id": 701, "title": "Undated"},
    ]
    seerr.discover["tv"] = [
        {"id": 90001, "name": "Dune: Prophecy", "firstAirDate": "2024-11-17"},
        {"id": 90002, "name": "Duneless", "firstAirDate": "2020-01-01"},
    ]
    rows = get(client, "/api/discover/services")
    names = ["Netflix", "Apple TV", "Disney+", "HBO Max", "Prime Video", "Hulu", "Peacock", "Paramount+"]
    assert [r["name"] for r in rows] == names
    for row in rows:
        assert [(h["title"], h["year"], h["state"]) for h in row["hits"]] == [
            ("Dune: Prophecy", 2024, "play"),
            ("Dune", 2021, "play"),
            ("Duneless", 2020, "request"),
            ("Dune", 1984, "request"),
        ]
    calls = discover_calls(seerr)
    assert len(calls) == 16
    movie = next(r for r in calls if r.url.path.endswith("/movies"))
    assert movie.url.params["sortBy"] == "primary_release_date.desc"
    assert movie.url.params["primaryReleaseDateLte"] < "2999"
    show = next(r for r in calls if r.url.path.endswith("/tv"))
    assert show.url.params["sortBy"] == "first_air_date.desc" and show.url.params["firstAirDateLte"]
    assert {r.url.params["watchRegion"] for r in calls} == {"US"}
    assert {r.url.params["voteCountGte"] for r in calls} == {"25"}
    assert "2303|2616" in {r.url.params["watchProviders"] for r in calls}


def test_a_show_two_tmdb_entries_resolve_to_is_in_a_service_row_once(client, seerr):
    seerr.tv[90003] = {"externalIds": {"tvdbId": 400}}  # the same TVDB id as 90001
    seerr.discover["movies"] = [SEARCH[1]]
    seerr.discover["tv"] = [
        {"id": 90003, "name": "Dune: Prophecy", "firstAirDate": "2020-01-01"},
        {"id": 90001, "name": "Dune: Prophecy", "firstAirDate": "2024-11-17"},
    ]
    for row in get(client, "/api/discover/services"):
        # Once, ahead of the 2021 movie: where the newer entry sorts.
        assert [h["title"] for h in row["hits"]] == ["Dune: Prophecy", "Dune"]


def test_service_rows_are_cached_for_an_hour(client, seerr, monkeypatch):
    seerr.discover["movies"] = [SEARCH[2]]
    get(client, "/api/discover/services")
    get(client, "/api/discover/services")
    assert len(discover_calls(seerr)) == 16
    monkeypatch.setattr(discover_mod, "SERVICE_CACHE_SECONDS", 0)
    get(client, "/api/discover/services")
    assert len(discover_calls(seerr)) == 32


def test_a_service_row_seerr_cannot_answer_is_left_out(client, seerr):
    seerr.discover["movies"] = [SEARCH[2]]
    original = seerr.handle

    def netflix_fails(request):
        if request.url.params.get("watchProviders") == "8":
            return httpx.Response(500)
        return original(request)

    async def override():
        transport = httpx.MockTransport(netflix_fails)
        async with SeerrClient(SEERR_URL, SEERR_KEY, transport=transport) as s:
            yield s

    working = app.dependency_overrides[get_seerr]
    app.dependency_overrides[get_seerr] = override
    names = [r["name"] for r in get(client, "/api/discover/services")]
    assert "Netflix" not in names and len(names) == 7
    # The failure is not remembered.
    app.dependency_overrides[get_seerr] = working
    assert len(get(client, "/api/discover/services")) == 8


def test_an_unreadable_show_is_left_out_of_its_row_only(client, seerr):
    seerr.discover["movies"] = [SEARCH[2]]
    seerr.discover["tv"] = [{"id": 5555, "name": "Unknown to Seerr", "firstAirDate": "2024-01-01"}]
    rows = get(client, "/api/discover/services")
    assert len(rows) == 8 and [h["title"] for h in rows[0]["hits"]] == ["Dune"]


def test_service_rows_without_seerr_are_empty(client, seerr):
    seerr.mode = "down"
    assert get(client, "/api/discover/services") == []
