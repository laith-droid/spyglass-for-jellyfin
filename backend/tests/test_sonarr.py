import httpx
import pytest

from app.config import Settings
from app.integrations.arr import ArrError
from app.integrations.sonarr import SeriesLookup, SonarrClient
from tests.fake_arr import API_KEY, BASE_URL

pytestmark = pytest.mark.anyio

SEASONS = [{"seasonNumber": 0, "monitored": False}, {"seasonNumber": 1}, {"seasonNumber": 2}]
LOOKUP = {
    "title": "Example Show",
    "tvdbId": 555,
    "year": 2019,
    "titleSlug": "example-show",
    "seasons": SEASONS,
}
SERIES = {
    "id": 9,
    "title": "Example Show",
    "tvdbId": 555,
    "year": 2019,
    "path": "/guest/tv/Example Show",
    "rootFolderPath": "/guest/tv",
    "monitored": True,
    "seasons": [{"seasonNumber": 1, "monitored": False}, {"seasonNumber": 2, "monitored": True}],
    "tags": [3],
    "qualityProfileId": 2,
}


@pytest.fixture
async def sonarr(fake_arr):
    async with SonarrClient(BASE_URL, API_KEY, transport=fake_arr.transport) as client:
        yield client


async def test_lookup_by_term(sonarr, fake_arr):
    fake_arr.on("GET", "/series/lookup", [LOOKUP])
    [hit] = await sonarr.lookup("example")
    assert hit.tvdb_id == 555 and [s.season_number for s in hit.seasons] == [0, 1, 2]
    assert fake_arr.last.url.params["term"] == "example"


async def test_lookup_by_tvdb_id(sonarr, fake_arr):
    fake_arr.on("GET", "/series/lookup", [LOOKUP])
    hit = await sonarr.lookup_tvdb(555)
    assert hit is not None and hit.title == "Example Show"
    assert fake_arr.last.url.params["term"] == "tvdb:555"


async def test_lookup_by_tvdb_id_no_match(sonarr, fake_arr):
    fake_arr.on("GET", "/series/lookup", [])
    assert await sonarr.lookup_tvdb(1) is None


async def test_root_folders(sonarr, fake_arr):
    fake_arr.on("GET", "/rootfolder", [{"id": 2, "path": "/guest/tv"}])
    [folder] = await sonarr.root_folders()
    assert folder.path == "/guest/tv"


async def test_tags_and_create_tag(sonarr, fake_arr):
    fake_arr.on("GET", "/tag", [])
    fake_arr.on("POST", "/tag", {"id": 1, "label": "guest"})
    assert await sonarr.tags() == []
    assert (await sonarr.create_tag("guest")).label == "guest"


async def test_add_series_monitors_only_requested_season(sonarr, fake_arr):
    fake_arr.on("POST", "/series", SERIES)
    series = await sonarr.add_series(
        SeriesLookup.model_validate(LOOKUP),
        root_folder_path="/guest/tv",
        quality_profile_id=2,
        monitored_seasons=[2],
        tags=[3],
    )
    assert series.id == 9
    body = fake_arr.last_json()
    assert body["seasons"] == [
        {"seasonNumber": 0, "monitored": False},
        {"seasonNumber": 1, "monitored": False},
        {"seasonNumber": 2, "monitored": True},
    ]
    assert body["rootFolderPath"] == "/guest/tv"
    assert body["qualityProfileId"] == 2
    assert body["tags"] == [3]
    assert body["addOptions"]["searchForMissingEpisodes"] is True
    assert body["addOptions"]["searchForCutoffUnmetEpisodes"] is False
    # Explicit so Sonarr keeps the per-season flags instead of applying its own monitor preset.
    assert body["addOptions"]["monitor"] == "unknown"
    assert len(fake_arr.requests) == 1


async def test_add_series_rejects_season_not_in_series(sonarr, fake_arr):
    with pytest.raises(ArrError) as err:
        await sonarr.add_series(
            SeriesLookup.model_validate(LOOKUP),
            root_folder_path="/guest/tv",
            quality_profile_id=2,
            monitored_seasons=[7],
        )
    assert "7" in str(err.value)
    assert fake_arr.requests == []


async def test_add_series_without_search(sonarr, fake_arr):
    fake_arr.on("POST", "/series", SERIES)
    await sonarr.add_series(
        SeriesLookup.model_validate(LOOKUP),
        root_folder_path="/guest/tv",
        quality_profile_id=2,
        monitored_seasons=[1],
        search=False,
    )
    assert fake_arr.last_json()["addOptions"]["searchForMissingEpisodes"] is False


async def test_get_series(sonarr, fake_arr):
    fake_arr.on("GET", "/series/9", SERIES)
    series = await sonarr.series(9)
    assert [s.monitored for s in series.seasons] == [False, True]


async def test_episode_files(sonarr, fake_arr):
    fake_arr.on(
        "GET",
        "/episodefile",
        [{"id": 21, "seriesId": 9, "seasonNumber": 2, "relativePath": "S02E01.mkv", "size": 500}],
    )
    [f] = await sonarr.episode_files(9)
    assert f.season_number == 2 and f.size == 500
    assert fake_arr.last.url.params["seriesId"] == "9"


async def test_queue(sonarr, fake_arr):
    fake_arr.on("GET", "/queue/details", [{"id": 1, "seriesId": 9, "episodeId": 4, "seasonNumber": 2}])
    [item] = await sonarr.queue(9)
    assert item.series_id == 9 and item.season_number == 2
    assert fake_arr.last.url.params["seriesId"] == "9"


async def test_queue_all(sonarr, fake_arr):
    fake_arr.on("GET", "/queue/details", [])
    assert await sonarr.queue() == []
    assert "seriesId" not in fake_arr.last.url.params


async def test_delete_episode_file(sonarr, fake_arr):
    fake_arr.on("DELETE", "/episodefile/21")
    assert await sonarr.delete_episode_file(21) is None


async def test_move_series_sends_full_body_with_move_files(sonarr, fake_arr):
    fake_arr.on("GET", "/series/9", SERIES)
    fake_arr.on("PUT", "/series/9", {**SERIES, "path": "/media/tv/Example Show"})
    series = await sonarr.move_series(9, "/media/tv/Example Show")
    assert series.path == "/media/tv/Example Show"
    assert fake_arr.last.url.params["moveFiles"] == "true"
    body = fake_arr.last_json()
    assert body["path"] == "/media/tv/Example Show" and body["qualityProfileId"] == 2


async def test_monitor_season_switches_on_one_season_and_keeps_the_rest(sonarr, fake_arr):
    fake_arr.on("GET", "/series/9", SERIES)
    fake_arr.on_call("PUT", "/series/9", lambda r: httpx.Response(202, content=r.content))
    series = await sonarr.monitor_season(9, 1, add_tags=[4, 3])
    body = fake_arr.last_json()
    assert [(s["seasonNumber"], s["monitored"]) for s in body["seasons"]] == [(1, True), (2, True)]
    assert body["tags"] == [3, 4] and body["path"] == SERIES["path"]
    assert "moveFiles" not in fake_arr.last.url.params
    assert series.id == 9


async def test_monitor_season_rejects_unknown_season(sonarr, fake_arr):
    fake_arr.on("GET", "/series/9", SERIES)
    with pytest.raises(ArrError):
        await sonarr.monitor_season(9, 7)
    assert [r.method for r in fake_arr.requests] == ["GET"]


async def test_search_season_sends_one_season_search(sonarr, fake_arr):
    fake_arr.on("POST", "/command", {"id": 1})
    await sonarr.search_season(9, 2)
    assert fake_arr.last_json() == {"name": "SeasonSearch", "seriesId": 9, "seasonNumber": 2}


async def test_server_error_raises_arr_error(sonarr, fake_arr):
    fake_arr.on("GET", "/series/9", {"message": "boom"}, status=500)
    with pytest.raises(ArrError) as err:
        await sonarr.series(9)
    assert err.value.status_code == 500 and err.value.service == "Sonarr"


async def test_timeout_raises_arr_error(sonarr, fake_arr):
    def slow(request):
        raise httpx.ConnectTimeout("slow", request=request)

    fake_arr.on_call("GET", "/episodefile", slow)
    with pytest.raises(ArrError):
        await sonarr.episode_files(9)


async def test_from_settings_uses_configured_url_and_key():
    cfg = Settings(sonarr_url="http://sonarr.test", sonarr_api_key="k")
    client = SonarrClient.from_settings(cfg)
    try:
        assert str(client._http.base_url) == "http://sonarr.test/api/v3/"
    finally:
        await client.aclose()
