"""The title page: GET /api/title/{movie|series}/{id}.

Shares the search tests' fakes: their fixtures are imported here, so test arguments shadow them.
"""
# ruff: noqa: F811

import asyncio

import pytest

from app import db as dbmod
from app import search as search_mod
from app.config import settings
from app.search import fact, genres_of, ratings_of, running_of, trailer_link
from tests.test_search import (  # noqa: F401  (fixtures)
    JF_USER,
    MOVIE_LOOKUP,
    POSTER,
    PUBLIC,
    SERIES_LOOKUP,
    SERVER_ID,
    arr,
    client,
    jellyfin_library,
    jellyfin_mode,
    jellyfin_requests,
    server_info,
    sign_in_as,
)

FANART = {"coverType": "fanart", "remoteUrl": "https://image.tmdb.org/t/p/original/f.jpg"}
DUNE = {
    **MOVIE_LOOKUP[0],
    "images": [*POSTER, FANART],
    "overview": "A long description.\nWith a second line.",
    "runtime": 155,
    "certification": "PG-13",
    "genres": ["Science Fiction", "Adventure", "Drama", "War"],
    "studio": "Legendary Pictures",
    "youTubeTrailerId": "n9xhJrPXop4",
    "ratings": {
        "imdb": {"votes": 900000, "value": 8.0, "type": "user"},
        "tmdb": {"votes": 12000, "value": 7.78, "type": "user"},
        "metacritic": {"votes": 0, "value": 0, "type": "user"},  # zero: left out
        "rottenTomatoes": {"votes": 0, "value": 83, "type": "user"},
        "trakt": {"votes": 1, "value": 9.0},  # not one of the four named sources
    },
}
PROPHECY = {**SERIES_LOOKUP[0], "network": "HBO", "status": "continuing", "genres": ["Drama"]}


@pytest.fixture
def details(arr):
    arr.on("GET", "/movie/lookup/tmdb", DUNE)
    arr.on("GET", "/series/lookup", [PROPHECY, SERIES_LOOKUP[1]])
    return arr


def page(client, kind: str, item_id: int, status: int = 200) -> dict:
    r = client.get(f"/api/title/{kind}/{item_id}")
    assert r.status_code == status, r.text
    return r.json()


def test_movie_page_has_the_state_and_facts(client, details):
    p = page(client, "movie", 438631)
    assert p["kind"] == "movie" and p["title"] == "Dune" and p["year"] == 2021
    assert p["state"] == "play"
    assert p["play_url"] == f"{PUBLIC}/web/#/details?id=jf-dune"
    assert p["app_url"] == f"swiftfin://{SERVER_ID}/{JF_USER}/item/jf-dune"
    assert p["overview"] == DUNE["overview"]
    assert p["poster"] == "/api/img/tmdb/poster/p.jpg"
    assert p["backdrop"] == "/api/img/tmdb/backdrop/f.jpg"
    assert p["certification"] == "PG-13"
    assert p["runtime"] == 155
    assert p["genres"] == ["Science Fiction", "Adventure", "Drama"]
    assert p["studio"] == "Legendary Pictures"
    assert p["running"] is None
    assert p["ratings"] == [
        {"source": "imdb", "value": 8.0},
        {"source": "tmdb", "value": 7.8},
        {"source": "rottenTomatoes", "value": 83.0},
    ]
    assert p["trailer_url"] == "https://www.youtube.com/watch?v=n9xhJrPXop4"


def test_title_on_the_server_names_who_added_it(client, details, db, monkeypatch):
    ben = dbmod.upsert_user(db, "jf-ben", "ben", "guest")
    monkeypatch.setattr(settings, "deck_default_adder", "jf-ben")
    assert page(client, "movie", 438631)["added_by"] == "ben"
    db.execute("UPDATE users SET deck_hidden = 1 WHERE id = ?", (ben["id"],))
    db.commit()
    assert page(client, "movie", 438631)["added_by"] is None


def test_title_not_on_the_server_has_no_adder(client, details, db, monkeypatch):
    dbmod.upsert_user(db, "jf-ben", "ben", "guest")
    monkeypatch.setattr(settings, "deck_default_adder", "jf-ben")
    details.on("GET", "/movie/lookup/tmdb", {**MOVIE_LOOKUP[2], "runtime": 120})
    assert page(client, "movie", 841)["added_by"] is None


def test_movie_page_offers_request_with_the_estimate(client, details):
    details.on("GET", "/movie/lookup/tmdb", {**MOVIE_LOOKUP[2], "runtime": 120})
    p = page(client, "movie", 841)
    assert p["state"] == "request" and p["estimate"] > 0
    assert p["play_url"] is None and p["app_url"] is None


def test_unknown_facts_are_left_out(client, details):
    details.on(
        "GET",
        "/movie/lookup/tmdb",
        {
            "title": "Dune",
            "tmdbId": 841,
            "images": [{"coverType": "fanart", "remoteUrl": "http://insecure.example/f.jpg"}],
            "certification": "",
            "genres": None,
            "studio": "x" * 200,
            "ratings": {"value": 7, "votes": 3},  # old shape without sources
            "youTubeTrailerId": "javascript:alert(1)",
        },
    )
    p = page(client, "movie", 841)
    assert p["year"] == 0 and p["overview"] == ""
    assert p["poster"] is None and p["backdrop"] is None
    assert p["certification"] is None and p["runtime"] is None and p["studio"] is None
    assert p["genres"] == [] and p["ratings"] == [] and p["trailer_url"] is None


def test_show_page_lists_every_season(client, details):
    p = page(client, "series", 400)
    assert p["kind"] == "series" and p["state"] == "play"
    assert p["studio"] == "HBO" and p["running"] is True and p["genres"] == ["Drama"]
    assert p["runtime"] is None and p["ratings"] == [] and p["trailer_url"] is None
    # Specials (season 0) stay out; the rest in order, each with its own state.
    assert [(s["number"], s["state"]) for s in p["seasons"]] == [(1, "play"), (2, "added"), (3, "request")]
    assert p["seasons"][2]["estimate"] > 0


def test_show_page_for_a_new_show_marks_guessed_episode_counts(client, details):
    p = page(client, "series", 500)
    assert p["state"] == "request" and p["running"] is None
    assert p["seasons"][0]["guessed"] is True


def test_one_lookup_per_page(client, details):
    page(client, "movie", 438631)
    page(client, "series", 400)
    paths = [r.url.path for r in details.requests]
    assert paths.count("/api/v3/movie/lookup/tmdb") == 1
    assert paths.count("/api/v3/series/lookup") == 1
    assert "/api/v3/movie/lookup" not in paths
    assert all(r.method == "GET" for r in details.requests)


@pytest.mark.parametrize(("kind", "item_id"), [("movie", 999), ("series", 999)])
def test_unknown_title_is_not_found(client, details, kind, item_id):
    if kind == "movie":
        details.on("GET", "/movie/lookup/tmdb", {"message": "not found"}, status=404)
    assert page(client, kind, item_id, 404)["detail"] == "This title could not be found."


def test_lookup_answering_with_another_id_is_not_found(client, details):
    page(client, "movie", 12345, 404)  # the fake always answers with Dune (438631)


@pytest.mark.parametrize("path", ["/api/title/book/1", "/api/title/movie/0", "/api/title/movie/abc"])
def test_address_is_checked(client, details, path):
    assert client.get(path).status_code == 422


def test_lookup_down_says_so_and_search_still_works(client, details):
    details.on("GET", "/movie/lookup/tmdb", status=503)
    assert "not available" in page(client, "movie", 438631, 502)["detail"]
    assert client.get("/api/search", params={"q": "dune"}).status_code == 200


def test_slow_lookup_gives_up(client, details, monkeypatch):
    monkeypatch.setattr(search_mod, "LOOKUP_TIMEOUT", 0.01)

    async def slow(_request):
        await asyncio.sleep(1)

    details.on_call("GET", "/movie/lookup/tmdb", slow)
    page(client, "movie", 438631, 502)


def test_jellyfin_down_offers_nothing(client, details, jellyfin_mode):
    jellyfin_mode["state"] = "down"
    assert client.get("/api/title/movie/438631").status_code == 502


def test_needs_sign_in(client, details):
    client.cookies.clear()
    assert client.get("/api/title/movie/438631").status_code == 401


def test_play_follows_what_this_user_sees_in_jellyfin(client, db, details, jellyfin_library):
    # This user's Jellyfin view does not include Dune: no Play, and Radarr has it, so "added".
    jellyfin_library[:] = [i for i in jellyfin_library if i["Id"] != "jf-dune"]
    sign_in_as(client, db, "jf-ben", "ben")
    p = page(client, "movie", 438631)
    assert p["state"] == "added" and p["play_url"] is None and p["app_url"] is None


def test_fact_checks():
    assert fact("  Warner   Bros. ") == "Warner Bros."
    assert fact("") is None and fact(None) is None and fact(5) is None and fact("x" * 61) is None
    assert genres_of(["A", "", 3, "B", "C", "D"]) == ["A", "B", "C"]
    assert genres_of("Drama") == []
    assert ratings_of(None) == [] and ratings_of({"imdb": {"value": True}}) == []
    assert ratings_of({"imdb": {"value": 11}, "metacritic": {"value": 74}}) == [
        search_mod.Rating(source="metacritic", value=74)
    ]
    assert trailer_link("n9xhJrPXop4") == "https://www.youtube.com/watch?v=n9xhJrPXop4"
    assert trailer_link("n9xhJrPXop4&x=1") is None and trailer_link(None) is None
    assert running_of("continuing") is True and running_of("ended") is False
    assert running_of("upcoming") is None and running_of(None) is None
