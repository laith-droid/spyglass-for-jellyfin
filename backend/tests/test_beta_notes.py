"""Coming Soon placeholders are not "on the server", Can request hides what is here, Actors is people only."""

# Fixtures are shared with the search tests by import, which ruff reads as a redefinition.
# ruff: noqa: F811

from app.search import is_placeholder, jellyfin_index
from tests.test_discover import get, seerr  # noqa: F401
from tests.test_search import (  # noqa: F401  (fixtures shared with the search tests)
    GB,
    arr,
    client,
    jellyfin_library,
    jellyfin_mode,
    jellyfin_requests,
    server_info,
)

COMING_SOON = "/data/media/coming-soon/Dune Part Three (2026)/Dune Part Three (2026).mkv"
MOVIES = "/data/media/movies/Dune (2021)/Dune (2021).mkv"


def test_placeholder_paths_are_told_from_real_ones():
    assert is_placeholder(COMING_SOON)
    assert is_placeholder("/data/Coming Soon/x/y.mkv")
    assert not is_placeholder("/data/media/movies/Coming Soon Pictures (2020)/x.mkv")
    assert not is_placeholder(MOVIES)
    assert not is_placeholder(None)


def test_index_skips_placeholders_but_keeps_a_real_copy():
    items = [
        {"Id": "stub", "Type": "Movie", "ProviderIds": {"Tmdb": "5"}, "Path": COMING_SOON},
        {"Id": "real", "Type": "Movie", "ProviderIds": {"Tmdb": "5"}, "Path": MOVIES},
        {"Id": "only-stub", "Type": "Movie", "ProviderIds": {"Tmdb": "6"}, "Path": COMING_SOON},
        {
            "Id": "show-stub",
            "Type": "Series",
            "ProviderIds": {"Tvdb": "7"},
            "Path": "/data/media/coming-soon/s",
        },
    ]
    assert jellyfin_index(items) == ({5: "real"}, {})


def test_a_coming_soon_placeholder_is_added_not_play(client, seerr, arr, jellyfin_library):
    # Dune: Part Three: Radarr has it (no file), Jellyfin only has the stand-in file.
    seerr.search = [
        {"id": 1000, "mediaType": "movie", "title": "Dune: Part Three", "releaseDate": "2026-12-18"}
    ]
    arr.on("GET", "/movie", [{"id": 7, "title": "Dune: Part Three", "tmdbId": 1000, "sizeOnDisk": 0}])
    jellyfin_library.append(
        {"Id": "jf-d3", "Type": "Movie", "ProviderIds": {"Tmdb": "1000"}, "Path": COMING_SOON}
    )
    (hit,) = get(client, "/api/search", q="dune part three")["hits"]
    assert hit["state"] == "added"
    assert hit["play_url"] is None and hit["app_url"] is None
    # The same title page.
    arr.on("GET", "/movie/lookup/tmdb", {"title": "Dune: Part Three", "tmdbId": 1000, "year": 2026, "id": 7})
    page = get(client, "/api/title/movie/1000")
    assert page["state"] == "added" and page["play_url"] is None


def test_a_real_copy_next_to_the_placeholder_still_plays(client, seerr, jellyfin_library):
    seerr.search = [
        {"id": 1000, "mediaType": "movie", "title": "Dune: Part Three", "releaseDate": "2026-12-18"}
    ]
    jellyfin_library.append(
        {"Id": "stub", "Type": "Movie", "ProviderIds": {"Tmdb": "1000"}, "Path": COMING_SOON}
    )
    jellyfin_library.append({"Id": "real", "Type": "Movie", "ProviderIds": {"Tmdb": "1000"}, "Path": MOVIES})
    (hit,) = get(client, "/api/search", q="dune part three")["hits"]
    assert hit["state"] == "play" and hit["play_url"].endswith("id=real")


def test_can_request_drops_play_and_added_and_on_the_server_keeps_play(client, seerr):
    request = get(client, "/api/search", q="dune", availability="request")["hits"]
    assert request and {h["state"] for h in request} == {"request"}
    server = get(client, "/api/search", q="dune", availability="server")["hits"]
    assert server and {h["state"] for h in server} == {"play"}


def test_can_request_browse_row_drops_titles_already_here(client, seerr):
    seerr.discover["trending"] = [
        {"id": 438631, "mediaType": "movie", "title": "Dune", "releaseDate": "2021-09-15"},  # on the server
        {"id": 841, "mediaType": "movie", "title": "Dune", "releaseDate": "1984-12-14"},  # requestable
    ]
    body = get(client, "/api/discover", row="trending", availability="request")
    assert [(h["title"], h["year"], h["state"]) for h in body["hits"]] == [("Dune", 1984, "request")]


def test_the_list_is_filled_from_the_next_page(client, seerr):
    # Page one (all of the fake's answer) has only what is here; the filter must not leave it empty
    # when later candidates qualify. Candidates beyond the first 20 are looked at too.
    here = [{"id": 438631, "mediaType": "movie", "title": "Dune", "releaseDate": "2021-09-15"}]
    free = [
        {"id": 5000 + n, "mediaType": "movie", "title": f"Free {n}", "releaseDate": "2020-01-01"}
        for n in range(25)
    ]
    seerr.discover["trending"] = here * 20 + free
    body = get(client, "/api/discover", row="trending", availability="request")
    assert len(body["hits"]) == 20 and {h["state"] for h in body["hits"]} == {"request"}


def test_actors_filter_gives_people_only(client, seerr):
    body = get(client, "/api/search", q="keanu", type="person")
    assert body["hits"] == []
    assert [p["name"] for p in body["people"]] == ["Keanu Reeves"]
    assert get(client, "/api/discover", row="filtered", type="person")["hits"] == []
    assert GB  # fixture module constant, kept imported for parity with the other test files
