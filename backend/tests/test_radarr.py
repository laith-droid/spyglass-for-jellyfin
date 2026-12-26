import httpx
import pytest

from app.config import Settings
from app.integrations.arr import ArrError
from app.integrations.radarr import MovieLookup, RadarrClient
from tests.fake_arr import API_KEY, BASE_URL

pytestmark = pytest.mark.anyio

MOVIE = {
    "id": 7,
    "title": "Example Film",
    "tmdbId": 1234,
    "year": 2020,
    "path": "/guest/movies/Example Film (2020)",
    "rootFolderPath": "/guest/movies",
    "monitored": True,
    "hasFile": True,
    "sizeOnDisk": 4_000_000_000,
    "tags": [3],
    "qualityProfileId": 1,
}
LOOKUP = {
    "title": "Example Film",
    "tmdbId": 1234,
    "year": 2020,
    "titleSlug": "example-film-1234",
    "images": [],
}


@pytest.fixture
async def radarr(fake_arr):
    async with RadarrClient(BASE_URL, API_KEY, transport=fake_arr.transport) as client:
        yield client


async def test_lookup_by_term(radarr, fake_arr):
    fake_arr.on("GET", "/movie/lookup", [LOOKUP, {**LOOKUP, "tmdbId": 99, "id": 5}])
    hits = await radarr.lookup("example")
    assert [h.tmdb_id for h in hits] == [1234, 99]
    assert hits[0].id is None and hits[1].id == 5
    assert fake_arr.last.url.params["term"] == "example"


async def test_lookup_by_tmdb_id(radarr, fake_arr):
    fake_arr.on("GET", "/movie/lookup/tmdb", LOOKUP)
    hit = await radarr.lookup_tmdb(1234)
    assert hit.title == "Example Film"
    assert fake_arr.last.url.params["tmdbId"] == "1234"


async def test_root_folders(radarr, fake_arr):
    fake_arr.on(
        "GET", "/rootfolder", [{"id": 1, "path": "/guest/movies", "freeSpace": 10, "accessible": True}]
    )
    [folder] = await radarr.root_folders()
    assert folder.path == "/guest/movies" and folder.free_space == 10


async def test_tags_and_create_tag(radarr, fake_arr):
    fake_arr.on("GET", "/tag", [{"id": 3, "label": "guest"}])
    fake_arr.on("POST", "/tag", {"id": 4, "label": "guest-abc"})
    assert [t.label for t in await radarr.tags()] == ["guest"]
    tag = await radarr.create_tag("guest-abc")
    assert tag.id == 4
    assert fake_arr.last_json() == {"label": "guest-abc"}


async def test_add_movie_searches_only_that_movie(radarr, fake_arr):
    fake_arr.on("POST", "/movie", MOVIE)
    movie = await radarr.add_movie(
        MovieLookup.model_validate(LOOKUP), root_folder_path="/guest/movies", quality_profile_id=1, tags=[3]
    )
    assert movie.id == 7
    body = fake_arr.last_json()
    assert body["tmdbId"] == 1234
    assert body["rootFolderPath"] == "/guest/movies"
    assert body["qualityProfileId"] == 1
    assert body["tags"] == [3]
    assert body["addOptions"] == {"searchForMovie": True}
    assert len(fake_arr.requests) == 1


async def test_add_movie_without_search(radarr, fake_arr):
    fake_arr.on("POST", "/movie", MOVIE)
    await radarr.add_movie(
        MovieLookup.model_validate(LOOKUP),
        root_folder_path="/guest/movies",
        quality_profile_id=1,
        search=False,
    )
    assert fake_arr.last_json()["addOptions"] == {"searchForMovie": False}


async def test_get_movie(radarr, fake_arr):
    fake_arr.on("GET", "/movie/7", MOVIE)
    movie = await radarr.movie(7)
    assert movie.size_on_disk == 4_000_000_000 and movie.has_file


async def test_movie_files(radarr, fake_arr):
    fake_arr.on("GET", "/moviefile", [{"id": 11, "movieId": 7, "relativePath": "film.mkv", "size": 123}])
    [f] = await radarr.movie_files(7)
    assert f.size == 123 and f.movie_id == 7
    assert fake_arr.last.url.params["movieId"] == "7"


async def test_queue(radarr, fake_arr):
    fake_arr.on(
        "GET",
        "/queue/details",
        [{"id": 1, "movieId": 7, "title": "x", "status": "downloading", "size": 100, "sizeleft": 40}],
    )
    [item] = await radarr.queue(7)
    assert item.movie_id == 7 and item.sizeleft == 40
    assert fake_arr.last.url.params["movieId"] == "7"


async def test_delete_movie_file(radarr, fake_arr):
    fake_arr.on("DELETE", "/moviefile/11")
    assert await radarr.delete_movie_file(11) is None
    assert fake_arr.last.method == "DELETE"


async def test_delete_movie_with_files(radarr, fake_arr):
    fake_arr.on("DELETE", "/movie/7")
    await radarr.delete_movie(7)
    params = fake_arr.last.url.params
    assert params["deleteFiles"] == "true" and params["addImportExclusion"] == "false"


async def test_move_movie_sends_full_body_with_move_files(radarr, fake_arr):
    moved = {**MOVIE, "path": "/media/movies/Example Film (2020)"}
    fake_arr.on("GET", "/movie/7", MOVIE)
    fake_arr.on("PUT", "/movie/7", moved)
    movie = await radarr.move_movie(7, "/media/movies/Example Film (2020)")
    assert movie.path == "/media/movies/Example Film (2020)"
    assert fake_arr.last.url.params["moveFiles"] == "true"
    body = fake_arr.last_json()
    assert body["path"] == "/media/movies/Example Film (2020)"
    assert body["qualityProfileId"] == 1  # untouched fields are sent back as-is


async def test_non_2xx_raises_arr_error(radarr, fake_arr):
    fake_arr.on("GET", "/movie/8", {"message": "NotFound"}, status=404)
    with pytest.raises(ArrError) as err:
        await radarr.movie(8)
    assert err.value.status_code == 404 and err.value.service == "Radarr"


async def test_wrong_api_key_raises_arr_error(fake_arr):
    async with RadarrClient(BASE_URL, "wrong", transport=fake_arr.transport) as client:
        with pytest.raises(ArrError) as err:
            await client.root_folders()
    assert err.value.status_code == 401


async def test_timeout_raises_arr_error(radarr, fake_arr):
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    fake_arr.on_call("GET", "/rootfolder", slow)
    with pytest.raises(ArrError) as err:
        await radarr.root_folders()
    assert err.value.status_code is None and "timed out" in str(err.value)


async def test_connection_error_raises_arr_error(radarr, fake_arr):
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    fake_arr.on_call("GET", "/tag", down)
    with pytest.raises(ArrError):
        await radarr.tags()


async def test_unexpected_shape_raises_arr_error(radarr, fake_arr):
    fake_arr.on("GET", "/movie/7", {"title": "no id"})
    with pytest.raises(ArrError):
        await radarr.movie(7)


async def test_from_settings_uses_configured_url_and_key():
    cfg = Settings(radarr_url="http://radarr.test/", radarr_api_key="k")
    client = RadarrClient.from_settings(cfg)
    try:
        assert str(client._http.base_url) == "http://radarr.test/api/v3/"
        assert client._http.headers["X-Api-Key"] == "k"
    finally:
        await client.aclose()
