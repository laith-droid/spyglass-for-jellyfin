import asyncio
import statistics
from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import calibrate
from app import db as dbmod
from app.auth import SESSION_COOKIE, make_session
from app.calibrate import (
    MAX_CORRECTION,
    MIN_CORRECTION,
    MIN_PROFILE_OUTCOMES,
    Outcome,
    adopted_model,
    corrections,
    mdape,
    next_run,
    record_outcomes,
    run_daily,
    shrunk,
)
from app.config import settings
from app.estimate import (
    EPISODE_FALLBACK_BYTES,
    MOVIE_FALLBACK_BYTES,
    Estimator,
    Model,
    fit_library,
    weighted_median,
)
from app.integrations.arr import ArrError
from app.integrations.radarr import Movie, RadarrClient
from app.integrations.sonarr import Series, SonarrClient
from app.main import app
from tests.fake_arr import API_KEY, BASE_URL

HD, UHD = 4, 5
R = 50 * 1024**2  # bytes per minute of a typical HD movie
E = 20 * 1024**2  # bytes per episode-minute
NOW = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)


def movie(tmdb_id, runtime, size, profile=HD, year=2020):
    return Movie(
        id=tmdb_id,
        title=f"m{tmdb_id}",
        tmdb_id=tmdb_id,
        runtime=runtime,
        size_on_disk=size,
        quality_profile_id=profile,
        year=year,
    )


# HD movies at R, 2R and 3R bytes per minute: the median rate is 2R, the median size 240R.
MOVIES = [
    movie(1, 100, 100 * R),
    movie(2, 120, 240 * R),
    movie(3, 90, 270 * R),
    movie(4, 0, 60 * 1024**3, profile=UHD),  # no runtime: counts for the median only
    movie(5, 100, 0),  # no file
]
SERIES = [
    Series.model_validate(
        {
            "id": 9,
            "title": "Show",
            "tvdbId": 555,
            "year": 2019,
            "runtime": 45,
            "qualityProfileId": HD,
            "statistics": {"episodeFileCount": 10, "sizeOnDisk": 10 * 45 * E},
            "seasons": [
                {"seasonNumber": 1, "statistics": {"episodeFileCount": 8, "sizeOnDisk": 8 * 54 * E}},
                {"seasonNumber": 2, "statistics": {"episodeFileCount": 0, "sizeOnDisk": 0}},
            ],
        }
    ),
    Series.model_validate(
        {
            "id": 10,
            "title": "Other",
            "tvdbId": 556,
            "qualityProfileId": HD,
            "statistics": {"episodeFileCount": 3, "sizeOnDisk": 3 * 99 * E},
        }
    ),
]


# Library model


def test_weighted_median_of_rates():
    assert weighted_median([(R, 1), (2 * R, 1), (3 * R, 1)]) == 2 * R
    assert weighted_median([(45 * E, 10), (99 * E, 3)]) == 45 * E


def test_fit_library_rates_and_medians():
    lib = fit_library(MOVIES, SERIES)
    assert lib.movie_rate[HD] == 2 * R
    assert UHD not in lib.movie_rate  # its only movie has no runtime
    assert lib.movie[HD] == 240 * R and lib.movie[UHD] == 60 * 1024**3
    assert lib.episode_rate[HD] == E  # only the series with a runtime has a rate
    assert lib.episode[HD] == 45 * E  # 10 episodes of 45E outweigh 3 of 99E
    assert lib.correction == {}


def test_estimate_is_rate_times_runtime_else_median_else_fallback():
    lib = fit_library(MOVIES, SERIES)
    assert lib.movie_bytes(HD, 150) == 300 * R
    assert lib.movie_bytes(HD, 0) == 240 * R  # runtime unknown: the old median path
    assert lib.movie_bytes(UHD, 150) == 60 * 1024**3  # no rate for the profile: its median
    assert lib.movie_bytes(99, 150) == MOVIE_FALLBACK_BYTES
    assert lib.episode_bytes(HD, 30) == 30 * E
    assert lib.episode_bytes(HD) == 45 * E
    assert lib.episode_bytes(99, 30) == EPISODE_FALLBACK_BYTES
    assert lib.predict("season", HD, 30, episodes=8) == 8 * 30 * E


def test_correction_multiplies_and_profile_key_wins():
    lib = fit_library(MOVIES, SERIES)
    model = Model(**{**lib.__dict__, "correction": {"movie": 1.5, "movie:4": 1.25, "season": 0.5}})
    assert model.movie_bytes(HD, 100) == round(200 * R * 1.25)
    assert model.movie_bytes(UHD) == round(60 * 1024**3 * 1.5)
    assert model.episode_bytes(HD, 30) == round(30 * E * 0.5)


def test_model_json_round_trip():
    lib = fit_library(MOVIES, SERIES)
    model = Model(**{**lib.__dict__, "correction": {"movie": 1.1}})
    assert Model.from_json(model.to_json()) == model


def test_medians_only_drops_rates_and_correction():
    lib = fit_library(MOVIES, SERIES)
    old = Model(**{**lib.__dict__, "correction": {"movie": 2.0}}).medians_only()
    assert old.movie_bytes(HD, 150) == 240 * R
    assert old.movie_rate == {} and old.correction == {}


# Correction statistics


def test_shrinkage_toward_one():
    assert shrunk(1.5, 0) == 1.0
    assert shrunk(1.5, 10) == pytest.approx(1.25)  # w = 10 / 20
    assert shrunk(1.5, 90) == pytest.approx(1.45)  # w = 90 / 100
    assert shrunk(0.8, 30) == pytest.approx(0.85)  # w = 30 / 40


def test_shrinkage_is_clamped():
    assert shrunk(10.0, 1000) == MAX_CORRECTION
    assert shrunk(0.01, 1000) == MIN_CORRECTION


def test_corrections_per_type_and_per_profile_from_ten():
    samples = [("movie", HD, 1.2)] * MIN_PROFILE_OUTCOMES + [("movie", UHD, 2.0)] * 3 + [("season", HD, 0.9)]
    out = corrections(samples)
    assert set(out) == {"movie", "season", f"movie:{HD}"}
    assert out["movie"] == pytest.approx(shrunk(1.2, 13))
    assert out[f"movie:{HD}"] == pytest.approx(shrunk(1.2, 10))
    assert out["season"] == pytest.approx(shrunk(0.9, 1))
    assert corrections([]) == {}


def test_mdape():
    assert mdape([]) is None
    assert mdape([(110, 100), (80, 100), (100, 100)]) == pytest.approx(0.1)
    assert mdape([(5, 0)]) is None  # nothing to divide by


# Outcomes


@pytest.fixture
def user(db):
    return dbmod.upsert_user(db, "ana", "ana", "guest")["id"]


def ready(db, user, *, tmdb_id=None, tvdb_id=None, season=None, estimate=5, state="ready"):
    media = "movie" if tmdb_id is not None else "season"
    rid = dbmod.record_request(
        db,
        user_id=user,
        media_type=media,
        title="t",
        estimate_bytes=estimate,
        state=state,
        tmdb_id=tmdb_id,
        tvdb_id=tvdb_id,
        season_number=season,
    )
    db.commit()
    return rid


def test_outcomes_recorded_once_per_ready_request(db, user):
    movie_rid = ready(db, user, tmdb_id=2, estimate=200 * R)
    season_rid = ready(db, user, tvdb_id=555, season=1, estimate=7)
    ready(db, user, tmdb_id=1, state="added")  # not there yet
    ready(db, user, tmdb_id=5)  # no file on disk: skipped
    ready(db, user, tmdb_id=77)  # gone from Radarr: skipped
    ready(db, user, tvdb_id=555, season=2)  # no episode files

    assert record_outcomes(db, MOVIES, SERIES) == 2
    assert record_outcomes(db, MOVIES, SERIES) == 0  # re-runs never duplicate
    rows = {r["request_id"]: r for r in db.execute("SELECT * FROM estimate_outcomes")}
    assert set(rows) == {movie_rid, season_rid}
    m = rows[movie_rid]
    assert (m["media_type"], m["quality_profile_id"], m["estimate_bytes"], m["actual_bytes"]) == (
        "movie",
        HD,
        200 * R,
        240 * R,
    )
    assert (m["runtime_minutes"], m["year"], m["episodes"]) == (120, 2020, None)
    s = rows[season_rid]
    assert (s["actual_bytes"], s["episodes"], s["runtime_minutes"], s["year"]) == (8 * 54 * E, 8, 45, 2019)


def add_outcome(db, user, *, actual, runtime, profile=HD, media="movie", episodes=None, recorded=NOW):
    rid = ready(db, user, tmdb_id=1000 + actual % 100000, state="removed")
    db.execute(
        """
        INSERT INTO estimate_outcomes (request_id, media_type, quality_profile_id, estimate_bytes,
            actual_bytes, episodes, runtime_minutes, year, recorded_at)
        VALUES (?, ?, ?, 0, ?, ?, ?, NULL, ?)
        """,
        (rid, media, profile, actual, episodes, runtime or None, recorded.isoformat(timespec="seconds")),
    )
    db.commit()


RUNTIMES = [60, 90, 120, 150, 180]


def test_zero_outcomes_adopts_the_library_model_with_correction_one(db):
    result = calibrate.calibrate(db, MOVIES, SERIES, NOW)
    assert result.adopted and result.n == 0
    assert result.mdape_before is None and result.mdape_after is None
    model = adopted_model(db)
    assert model == fit_library(MOVIES, SERIES)
    assert model.factor("movie", HD) == 1.0 and model.factor("season", HD) == 1.0


def test_better_candidate_is_adopted_and_both_scores_stored(db, user):
    # Downloads land 20% above rate × runtime; the median-only model is far off.
    for rt in RUNTIMES:
        add_outcome(db, user, actual=round(2.4 * R * rt), runtime=rt)
    result = calibrate.calibrate(db, MOVIES, SERIES, NOW)
    assert result.adopted and result.n == 5
    correction = shrunk(1.2, 5)
    held_out = shrunk(1.2, 4)  # leave-one-out: each is predicted from the other four
    assert result.mdape_after == pytest.approx(abs(held_out - 1.2) / 1.2)
    assert result.mdape_before == pytest.approx(1 / 3)  # 240R against 360R in the middle
    row = db.execute("SELECT * FROM estimate_models").fetchone()
    assert (row["n"], row["adopted"]) == (5, 1)
    assert row["mdape_before"] == pytest.approx(result.mdape_before)
    assert row["mdape_after"] == pytest.approx(result.mdape_after)
    assert adopted_model(db).correction == {"movie": pytest.approx(correction)}


def test_worse_candidate_is_not_adopted(db, user):
    perfect = Model(movie={}, episode={}, movie_rate={HD: 2 * R}, correction={"movie": 1.2})
    db.execute(
        "INSERT INTO estimate_models (created_at, params, n, adopted) VALUES (?, ?, 0, 1)",
        ((NOW - timedelta(days=1)).isoformat(), perfect.to_json()),
    )
    for rt in RUNTIMES:
        add_outcome(db, user, actual=perfect.movie_bytes(HD, rt), runtime=rt)
    result = calibrate.calibrate(db, MOVIES, SERIES, NOW)
    assert not result.adopted
    assert result.mdape_before == 0 and result.mdape_after > 0
    assert adopted_model(db) == perfect
    assert db.execute("SELECT COUNT(*) FROM estimate_models WHERE adopted = 0").fetchone()[0] == 1


def adopt_current(db, correction):
    """Store an adopted model with the library's HD rate (2R) and a movie correction."""
    model = Model(movie={}, episode={}, movie_rate={HD: 2 * R}, correction={"movie": correction})
    db.execute(
        "INSERT INTO estimate_models (created_at, params, n, adopted) VALUES (?, ?, 0, 1)",
        ((NOW - timedelta(days=1)).isoformat(), model.to_json()),
    )
    return model


def test_leave_one_out_rejects_what_the_in_sample_score_would_adopt(db, user):
    ratios = [1.0, 1.4, 1.8]  # actual / (2R × runtime)
    current = adopt_current(db, 1.08)
    for ratio in ratios:
        add_outcome(db, user, actual=round(ratio * 200 * R), runtime=100)

    def err(c, r):
        return abs(c - r) / r

    before = sorted(err(1.08, r) for r in ratios)[1]
    in_sample = sorted(err(shrunk(1.4, 3), r) for r in ratios)[1]
    held_out = sorted(
        err(shrunk(statistics.median(ratios[:i] + ratios[i + 1 :]), 2), r) for i, r in enumerate(ratios)
    )[1]
    assert in_sample < before < held_out  # the old score would have adopted

    result = calibrate.calibrate(db, MOVIES, SERIES, NOW)
    assert result.mdape_before == pytest.approx(before)
    assert result.mdape_after == pytest.approx(held_out)
    assert not result.adopted and adopted_model(db) == current
    row = db.execute("SELECT * FROM estimate_models ORDER BY id DESC").fetchone()
    assert row["mdape_after"] == pytest.approx(held_out)
    # The stored candidate still learns from all three.
    assert Model.from_json(row["params"]).correction == {"movie": pytest.approx(shrunk(1.4, 3))}


def test_one_outcome_is_held_out_with_correction_one(db, user):
    add_outcome(db, user, actual=round(1.5 * 200 * R), runtime=100)
    result = calibrate.calibrate(db, MOVIES, SERIES, NOW)
    assert result.mdape_after == pytest.approx(0.5 / 1.5)  # predicted 200R with correction 1.0
    params = db.execute("SELECT params FROM estimate_models").fetchone()["params"]
    assert Model.from_json(params).correction == {"movie": pytest.approx(shrunk(1.5, 1))}


def test_outcomes_older_than_the_window_are_ignored(db, user):
    add_outcome(db, user, actual=round(2.4 * R * 100), runtime=100, recorded=NOW - timedelta(days=91))
    result = calibrate.calibrate(db, MOVIES, SERIES, NOW)
    assert result.n == 0 and adopted_model(db).correction == {}


def test_outcome_without_runtime_uses_the_median():
    lib = fit_library(MOVIES, SERIES)
    assert Outcome("movie", HD, 1, runtime=0, episodes=1).base(lib) == 240 * R
    assert Outcome("season", HD, 1, runtime=30, episodes=8).base(lib) == 8 * 30 * E


# The run against Radarr/Sonarr and the live estimator


@pytest.mark.anyio
async def test_run_lists_once_and_updates_the_estimator(db, user, fake_arr):
    fake_arr.on("GET", "/movie", [m.model_dump(by_alias=True) for m in MOVIES])
    fake_arr.on("GET", "/series", [s.model_dump(by_alias=True) for s in SERIES])
    ready(db, user, tmdb_id=2)
    est = Estimator()
    async with (
        RadarrClient(BASE_URL, API_KEY, transport=fake_arr.transport) as radarr,
        SonarrClient(BASE_URL, API_KEY, transport=fake_arr.transport) as sonarr,
    ):
        result = await calibrate.run(db, radarr, sonarr, est, NOW)
        assert result.adopted and result.n == 1
        calls = [(r.method, r.url.path) for r in fake_arr.requests]
        assert calls == [("GET", "/api/v3/movie"), ("GET", "/api/v3/series")]
        # The estimator now uses rate × runtime × correction, with no further list calls.
        expected = adopted_model(db).movie_bytes(HD, 150)
        assert await est.movie(radarr, sonarr, HD, 150) == expected
        assert len(fake_arr.requests) == 2


def test_estimator_reads_the_adopted_model_at_startup(db, db_path):
    calibrate.calibrate(db, MOVIES, SERIES, NOW)
    est = Estimator()
    calibrate.load_from_settings(est)
    assert est._adopted == adopted_model(db)


# Schedule

LOCAL = timezone(timedelta(hours=1))


class Clock:
    def __init__(self, start: datetime, stop_after: int = 2) -> None:
        self.now = start
        self.sleeps: list[float] = []
        self.stop_after = stop_after

    def __call__(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        if len(self.sleeps) == self.stop_after:
            raise asyncio.CancelledError
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)


def test_next_run():
    at = datetime(2026, 12, 10, 3, 30, tzinfo=LOCAL)
    assert next_run(at, 4) == datetime(2026, 12, 10, 4, 0, tzinfo=LOCAL)
    assert next_run(at.replace(hour=4, minute=0), 4) == datetime(2026, 12, 11, 4, 0, tzinfo=LOCAL)
    assert next_run(at.replace(hour=22), 4) == datetime(2026, 12, 11, 4, 0, tzinfo=LOCAL)


async def drive(clock: Clock, last: datetime | None, job, hour: int = 4) -> None:
    with pytest.raises(asyncio.CancelledError):
        await run_daily(hour=hour, job=job, last_run=lambda: last, now=clock, sleep=clock.sleep)


@pytest.mark.anyio
async def test_runs_at_startup_when_overdue_then_daily_at_the_hour():
    clock = Clock(datetime(2026, 12, 10, 10, 0, tzinfo=LOCAL))
    runs: list[datetime] = []

    async def job():
        runs.append(clock.now)

    await drive(clock, None, job)
    assert runs == [
        datetime(2026, 12, 10, 10, 0, tzinfo=LOCAL),  # startup: never ran
        datetime(2026, 12, 11, 4, 0, tzinfo=LOCAL),
        datetime(2026, 12, 12, 4, 0, tzinfo=LOCAL),
    ]
    assert clock.sleeps == [18 * 3600, 24 * 3600]


@pytest.mark.anyio
async def test_no_startup_run_when_the_last_is_recent():
    clock = Clock(datetime(2026, 12, 10, 10, 0, tzinfo=LOCAL), stop_after=1)
    runs: list[datetime] = []

    async def job():
        runs.append(clock.now)

    await drive(clock, clock.now - timedelta(hours=6), job, hour=6)
    assert runs == [datetime(2026, 12, 11, 6, 0, tzinfo=LOCAL)]


@pytest.mark.anyio
async def test_startup_run_when_the_last_is_a_day_old():
    clock = Clock(datetime(2026, 12, 10, 10, 0, tzinfo=LOCAL), stop_after=0)
    runs = []

    async def job():
        runs.append(clock.now)

    await drive(clock, clock.now - timedelta(hours=24), job)
    assert len(runs) == 1


@pytest.mark.anyio
async def test_a_failed_run_keeps_the_loop_and_the_model(db, db_path):
    calibrate.calibrate(db, MOVIES, SERIES, NOW)
    before = adopted_model(db)
    clock = Clock(datetime(2026, 12, 10, 10, 0, tzinfo=LOCAL))
    calls = []

    async def job():
        calls.append(1)
        raise ArrError("Radarr", "down") if len(calls) == 1 else RuntimeError("boom")

    await drive(clock, None, job)
    assert len(calls) == 3
    assert adopted_model(db) == before
    assert db.execute("SELECT COUNT(*) FROM estimate_models").fetchone()[0] == 1


# Admin accuracy line


@pytest.fixture
def admin_client(db, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "admin_user_ids", "jf-admin")
    c = TestClient(app, base_url="https://testserver")
    uid = dbmod.upsert_user(db, "jf-admin", "boss", "admin")["id"]
    c.cookies.set(SESSION_COOKIE, make_session(uid))
    return c


def test_admin_estimates_before_any_run(admin_client):
    r = admin_client.get("/api/admin/estimates")
    assert r.status_code == 200 and r.json() == {"error": None, "n": 0, "tuned_at": None}


def test_admin_estimates_shows_the_live_models_error(admin_client, db):
    db.execute(
        "INSERT INTO estimate_models (created_at, params, n, mdape_before, mdape_after, adopted)"
        " VALUES ('2026-12-09T03:00:00+00:00', '{}', 8, 0.12, 0.08, 1)"
    )
    db.commit()
    assert admin_client.get("/api/admin/estimates").json() == {
        "error": 0.08,
        "n": 8,
        "tuned_at": "2026-12-09T03:00:00+00:00",
    }
    db.execute(
        "INSERT INTO estimate_models (created_at, params, n, mdape_before, mdape_after, adopted)"
        " VALUES ('2026-12-10T03:00:00+00:00', '{}', 9, 0.07, 0.09, 0)"
    )
    db.commit()
    assert admin_client.get("/api/admin/estimates").json()["error"] == 0.07  # kept model's score


def test_admin_estimates_is_admin_only(admin_client, db):
    uid = dbmod.upsert_user(db, "guest", "guest", "guest")["id"]
    admin_client.cookies.set(SESSION_COOKIE, make_session(uid))
    assert admin_client.get("/api/admin/estimates").status_code == 403
