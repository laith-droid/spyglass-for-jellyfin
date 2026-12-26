import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api.estimate import get_arrs, get_estimator
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.estimate import (
    DEFAULT_EPISODES_PER_SEASON,
    EPISODE_FALLBACK_BYTES,
    MOVIE_FALLBACK_BYTES,
    REFRESH_SECONDS,
    Estimator,
    Model,
    weighted_median,
)
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.main import app
from tests.fake_arr import API_KEY, BASE_URL, FakeArr

GB = 1024**3
HD, UHD = 4, 5

MOVIES = [
    {"id": 1, "title": "a", "tmdbId": 1, "qualityProfileId": HD, "sizeOnDisk": 2 * GB},
    {"id": 2, "title": "b", "tmdbId": 2, "qualityProfileId": HD, "sizeOnDisk": 5 * GB},
    {"id": 3, "title": "c", "tmdbId": 3, "qualityProfileId": HD, "sizeOnDisk": 9 * GB},
    {"id": 4, "title": "d", "tmdbId": 4, "qualityProfileId": UHD, "sizeOnDisk": 60 * GB},
    {"id": 5, "title": "e", "tmdbId": 5, "qualityProfileId": HD, "sizeOnDisk": 0},  # no file yet
]
SERIES = [
    # 10 episodes of 1 GB, 3 episodes of 3 GB: the median episode is 1 GB.
    {
        "id": 9,
        "title": "Show",
        "tvdbId": 555,
        "runtime": 45,  # minutes per episode; the medians-only path ignores it
        "qualityProfileId": HD,
        "statistics": {"episodeFileCount": 10, "sizeOnDisk": 10 * GB},
        "seasons": [
            {"seasonNumber": 1, "statistics": {"totalEpisodeCount": 8}},
            {"seasonNumber": 2, "statistics": {"totalEpisodeCount": 6}},
        ],
    },
    {
        "id": 10,
        "title": "Other",
        "tvdbId": 556,
        "qualityProfileId": HD,
        "statistics": {"episodeFileCount": 3, "sizeOnDisk": 9 * GB},
    },
]
# A series Sonarr does not have yet: only the lookup knows it, without episode counts.
LOOKUP_NEW = [{"title": "New", "tvdbId": 777, "seasons": [{"seasonNumber": 1}]}]


def series_handler(request: httpx.Request) -> httpx.Response:
    tvdb = request.url.params.get("tvdbId")
    if tvdb is None:
        return httpx.Response(200, json=SERIES)
    return httpx.Response(200, json=[s for s in SERIES if str(s["tvdbId"]) == tvdb])


def lookup_handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=LOOKUP_NEW if request.url.params["term"] == "tvdb:777" else [])


@pytest.fixture
def fake_sonarr():
    fake = FakeArr()
    yield fake
    assert not any("/command" in r.url.path for r in fake.requests)


@pytest.fixture
def library(fake_arr, fake_sonarr):
    fake_arr.on("GET", "/movie", MOVIES)
    fake_sonarr.on_call("GET", "/series", series_handler)
    fake_sonarr.on_call("GET", "/series/lookup", lookup_handler)
    return fake_arr, fake_sonarr


@pytest.fixture
async def arrs(library):
    fake_radarr, fake_sonarr = library
    async with (
        RadarrClient(BASE_URL, API_KEY, transport=fake_radarr.transport) as radarr,
        SonarrClient(BASE_URL, API_KEY, transport=fake_sonarr.transport) as sonarr,
    ):
        yield radarr, sonarr


def test_weighted_median():
    assert weighted_median([]) is None
    assert weighted_median([(3, 1), (1, 1), (2, 1)]) == 2
    assert weighted_median([(1, 10), (3, 3)]) == 1
    assert weighted_median([(1, 1), (2, 1)]) == 1  # lower middle on a tie
    assert weighted_median([(5, 0)]) is None


@pytest.mark.anyio
async def test_movie_is_the_median_of_its_profile(arrs):
    est = Estimator()
    assert await est.movie(*arrs, HD) == 5 * GB  # 2, 5, 9 GB; the file-less movie is ignored
    assert await est.movie(*arrs, UHD) == 60 * GB
    assert await est.movie(*arrs, 0) == 5 * GB  # no profile set: whole library 2, 5, 9, 60 → lower middle


@pytest.mark.anyio
async def test_season_is_median_episode_times_episode_count(arrs):
    est = Estimator()
    assert await est.season(*arrs, HD, 555, 1) == 8 * GB
    assert await est.season(*arrs, HD, 555, 2) == 6 * GB


@pytest.mark.anyio
async def test_season_of_series_not_in_sonarr_uses_default_episode_count(arrs):
    est = Estimator()
    assert await est.season(*arrs, HD, 777, 1) == DEFAULT_EPISODES_PER_SEASON * GB


@pytest.mark.anyio
async def test_unknown_series_or_season_is_none(arrs):
    est = Estimator()
    assert await est.season(*arrs, HD, 555, 9) is None
    assert await est.season(*arrs, HD, 999, 1) is None


@pytest.mark.anyio
async def test_no_data_falls_back(fake_arr, fake_sonarr):
    fake_arr.on("GET", "/movie", [])
    fake_sonarr.on_call(
        "GET",
        "/series",
        lambda r: httpx.Response(200, json=[] if "tvdbId" not in r.url.params else [SERIES[0]]),
    )
    async with (
        RadarrClient(BASE_URL, API_KEY, transport=fake_arr.transport) as radarr,
        SonarrClient(BASE_URL, API_KEY, transport=fake_sonarr.transport) as sonarr,
    ):
        est = Estimator()
        assert await est.movie(radarr, sonarr, HD) == MOVIE_FALLBACK_BYTES
        assert await est.season(radarr, sonarr, HD, 555, 1) == 8 * EPISODE_FALLBACK_BYTES


@pytest.mark.anyio
async def test_profile_without_data_falls_back(arrs):
    est = Estimator()
    assert await est.movie(*arrs, 99) == MOVIE_FALLBACK_BYTES
    assert await est.season(*arrs, 99, 555, 1) == 8 * EPISODE_FALLBACK_BYTES


@pytest.mark.anyio
async def test_medians_are_cached_for_an_hour(arrs, library):
    fake_radarr, fake_sonarr = library
    now = [1000.0]
    est = Estimator(clock=lambda: now[0])

    def list_calls():
        return sum(1 for r in fake_radarr.requests if r.url.path == "/api/v3/movie")

    await est.movie(*arrs, HD)
    now[0] += REFRESH_SECONDS - 1
    await est.movie(*arrs, HD)
    await est.season(*arrs, HD, 555, 1)
    assert list_calls() == 1
    now[0] += 1
    await est.movie(*arrs, HD)
    assert list_calls() == 2


@pytest.mark.anyio
async def test_adopted_model_uses_runtime_without_list_calls(arrs, library):
    fake_radarr, _ = library
    est = Estimator()
    rate = GB // 45
    est.use(
        Model(
            movie={HD: 5 * GB},
            episode={HD: GB},
            movie_rate={HD: rate},
            episode_rate={HD: rate},
            correction={"season": 2.0},
        )
    )
    assert await est.movie(*arrs, HD, 90) == 90 * rate
    assert await est.movie(*arrs, HD) == 5 * GB  # runtime unknown: the median
    assert await est.season(*arrs, HD, 555, 1) == 8 * round(45 * rate * 2.0)  # series runtime 45
    assert await est.season(*arrs, HD, 777, 1) == DEFAULT_EPISODES_PER_SEASON * 2 * GB  # lookup: no runtime
    assert not any(r.url.path == "/api/v3/movie" for r in fake_radarr.requests)


@pytest.fixture
def client(db, library, monkeypatch):
    fake_radarr, fake_sonarr = library
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "radarr_url", "")
    monkeypatch.setattr(settings, "radarr_quality_profile_id", HD)
    monkeypatch.setattr(settings, "sonarr_quality_profile_id", HD)

    async def arrs_override():
        async with (
            RadarrClient(BASE_URL, API_KEY, transport=fake_radarr.transport) as radarr,
            SonarrClient(BASE_URL, API_KEY, transport=fake_sonarr.transport) as sonarr,
        ):
            yield radarr, sonarr

    est = Estimator()
    app.dependency_overrides[get_estimator] = lambda: est
    app.dependency_overrides[get_arrs] = arrs_override
    c = TestClient(app, base_url="https://testserver")
    user = dbmod.upsert_user(db, "ana", "ana", "guest")
    c.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    yield c
    app.dependency_overrides.clear()


def test_api_movie_estimate(client):
    r = client.get("/api/estimate", params={"tmdb": 42})
    assert r.status_code == 200 and r.json() == {"bytes": 5 * GB}


def test_api_season_estimate(client):
    r = client.get("/api/estimate", params={"tvdb": 555, "season": 2})
    assert r.status_code == 200 and r.json() == {"bytes": 6 * GB}


def test_api_unknown_season_is_404(client):
    assert client.get("/api/estimate", params={"tvdb": 555, "season": 9}).status_code == 404


@pytest.mark.parametrize("params", [{}, {"tvdb": 555}, {"tmdb": 1, "tvdb": 555, "season": 1}])
def test_api_needs_exactly_one_kind(client, params):
    assert client.get("/api/estimate", params=params).status_code == 422


def test_api_arrs_unreachable_is_502(client, library):
    fake_radarr, _ = library
    fake_radarr.on("GET", "/movie", status=500)
    assert client.get("/api/estimate", params={"tmdb": 1}).status_code == 502


def test_api_needs_sign_in(client):
    client.cookies.clear()
    assert client.get("/api/estimate", params={"tmdb": 1}).status_code == 401
