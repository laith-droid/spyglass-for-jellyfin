"""Daily calibration of the size estimates (`app.estimate`): learn from what guest downloads took.

Once a day (at `GL_ESTIMATE_CALIBRATE_HOUR` local time, and at startup when the last run is more
than a day old) one run:
1. Records an outcome for every "ready" request that has none yet: the estimate it was given and
   the bytes really on disk (Radarr movie `sizeOnDisk`, Sonarr season `statistics.sizeOnDisk`).
   One row per request, never updated.
2. Fits a candidate model from the whole library (`estimate.fit_library`): medians and bytes per
   minute of runtime per quality profile.
3. Learns a correction from the outcomes of the last `WINDOW_DAYS`: per media type (and per type
   and profile once it has `MIN_PROFILE_OUTCOMES`), the median of actual / predicted, shrunk
   toward 1.0 while there are few samples and clamped to `MIN_CORRECTION`..`MAX_CORRECTION`.
4. Scores the current model and the candidate on those outcomes (median absolute percentage error)
   and adopts the candidate only when it is not worse. The candidate is scored leave-one-out: each
   outcome is predicted with a correction learned from all the *other* outcomes, so it is never
   graded on the downloads it learned from; the stored `mdape_after` is that score. The stored and
   adopted candidate still learns from all of them. Every run is stored in `estimate_models`.

The run lists Radarr `/movie` and Sonarr `/series` once each and makes no other arr call.
Plain statistics only, so every number can be explained.
"""

import asyncio
import logging
import sqlite3
import statistics
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from app import db
from app.config import settings
from app.estimate import Estimator, Model, estimator, fit_library
from app.integrations.arr import ArrError
from app.integrations.radarr import Movie, RadarrClient
from app.integrations.sonarr import Series, SonarrClient

log = logging.getLogger(__name__)

DAY = timedelta(days=1)
# Outcomes older than this no longer teach the correction or score the models.
WINDOW_DAYS = 90
# A quality profile gets its own correction once it has this many outcomes.
MIN_PROFILE_OUTCOMES = 10
# Shrinkage: with n outcomes the learned ratio gets weight n / (n + SHRINK_N), 1.0 the rest.
SHRINK_N = 10
MIN_CORRECTION, MAX_CORRECTION = 0.5, 2.0


def shrunk(median_ratio: float, n: int) -> float:
    """The correction for `n` outcomes whose median actual / predicted is `median_ratio`."""
    if n <= 0:
        return 1.0
    w = n / (n + SHRINK_N)
    return min(max(1.0 + w * (median_ratio - 1.0), MIN_CORRECTION), MAX_CORRECTION)


def corrections(samples: Iterable[tuple[str, int, float]]) -> dict[str, float]:
    """`(media type, profile id, actual / predicted)` samples → corrections keyed "movie",
    "season" and, for a profile with enough samples, "movie:<profile>" / "season:<profile>"."""
    by_type: dict[str, list[float]] = defaultdict(list)
    by_profile: dict[tuple[str, int], list[float]] = defaultdict(list)
    for media_type, profile, ratio in samples:
        by_type[media_type].append(ratio)
        by_profile[(media_type, profile)].append(ratio)
    out = {t: shrunk(statistics.median(r), len(r)) for t, r in by_type.items()}
    for (media_type, profile), ratios in by_profile.items():
        if len(ratios) >= MIN_PROFILE_OUTCOMES:
            out[f"{media_type}:{profile}"] = shrunk(statistics.median(ratios), len(ratios))
    return out


def mdape(pairs: Iterable[tuple[int, int]]) -> float | None:
    """Median absolute percentage error of `(predicted, actual)` pairs, as a fraction (0.12 = 12%).
    None when there is nothing to score."""
    errors = [abs(predicted - actual) / actual for predicted, actual in pairs if actual > 0]
    return statistics.median(errors) if errors else None


@dataclass(frozen=True)
class Outcome:
    media_type: str
    profile: int
    actual: int
    runtime: int  # minutes, 0 when unknown
    episodes: int  # 1 for a movie

    def base(self, model: Model) -> int:
        return model.base(self.media_type, self.profile, self.runtime, self.episodes)

    def predict(self, model: Model) -> int:
        return model.predict(self.media_type, self.profile, self.runtime, self.episodes)


def score(model: Model, outcomes: list[Outcome]) -> float | None:
    return mdape((o.predict(model), o.actual) for o in outcomes)


def candidate(library: Model, outcomes: list[Outcome]) -> Model:
    """The library model with the correction learned from `outcomes` (exactly 1.0 with none)."""
    samples = [(o.media_type, o.profile, o.actual / b) for o in outcomes if (b := o.base(library)) > 0]
    return replace(library, correction=corrections(samples))


def loo_score(library: Model, outcomes: list[Outcome]) -> float | None:
    """MdAPE of the candidate scored leave-one-out: each outcome is predicted with the correction
    learned from all the others (exactly 1.0 when it is the only one). None with no outcomes."""
    return mdape(
        (o.predict(candidate(library, outcomes[:i] + outcomes[i + 1 :])), o.actual)
        for i, o in enumerate(outcomes)
    )


def record_outcomes(conn: sqlite3.Connection, movies: list[Movie], series: list[Series]) -> int:
    """Write an outcome for each "ready" request without one whose files are still there.
    Returns how many were written. Commits."""
    by_tmdb = {m.tmdb_id: m for m in movies}
    by_tvdb = {s.tvdb_id: s for s in series}
    rows = conn.execute(
        """
        SELECT * FROM requests r WHERE r.state = 'ready' AND r.main = 0
          AND NOT EXISTS (SELECT 1 FROM estimate_outcomes o WHERE o.request_id = r.id)
        ORDER BY r.id
        """
    ).fetchall()
    written = 0
    for row in rows:
        if row["media_type"] == "movie":
            movie = by_tmdb.get(row["tmdb_id"])
            if movie is None:
                continue
            actual, episodes, profile = movie.size_on_disk, None, movie.quality_profile_id
            runtime, year = movie.runtime, movie.year
        else:
            show = by_tvdb.get(row["tvdb_id"])
            season = (
                next((s for s in show.seasons if s.season_number == row["season_number"]), None)
                if show
                else None
            )
            stats = season.statistics if season else None
            if show is None or stats is None or stats.episode_file_count <= 0:
                continue
            actual, episodes, profile = stats.size_on_disk, stats.episode_file_count, show.quality_profile_id
            runtime, year = show.runtime, show.year
        if actual <= 0:
            continue
        written += conn.execute(
            """
            INSERT OR IGNORE INTO estimate_outcomes (request_id, media_type, quality_profile_id,
                estimate_bytes, actual_bytes, episodes, runtime_minutes, year, recorded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["media_type"],
                profile,
                row["estimate_bytes"],
                actual,
                episodes,
                runtime or None,
                year or None,
                db.utcnow(),
            ),
        ).rowcount
    conn.commit()
    return written


def recent_outcomes(conn: sqlite3.Connection, now: datetime) -> list[Outcome]:
    since = (now - timedelta(days=WINDOW_DAYS)).astimezone(UTC).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT * FROM estimate_outcomes WHERE recorded_at >= ? ORDER BY id", (since,)
    ).fetchall()
    return [
        Outcome(
            media_type=r["media_type"],
            profile=r["quality_profile_id"],
            actual=r["actual_bytes"],
            runtime=r["runtime_minutes"] or 0,
            episodes=r["episodes"] or 1,
        )
        for r in rows
    ]


def adopted_model(conn: sqlite3.Connection) -> Model | None:
    """The newest adopted model, or None before the first adoption."""
    row = conn.execute(
        "SELECT params FROM estimate_models WHERE adopted = 1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return Model.from_json(row["params"]) if row else None


def latest_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM estimate_models ORDER BY id DESC LIMIT 1").fetchone()


def last_run_at(conn: sqlite3.Connection) -> datetime | None:
    row = latest_run(conn)
    return datetime.fromisoformat(row["created_at"]) if row else None


@dataclass(frozen=True)
class Run:
    version: int
    n: int
    mdape_before: float | None
    mdape_after: float | None
    adopted: bool


def calibrate(conn: sqlite3.Connection, movies: list[Movie], series: list[Series], now: datetime) -> Run:
    """One calibration run on already-listed library data. Stores the run and commits."""
    record_outcomes(conn, movies, series)
    outcomes = recent_outcomes(conn, now)
    library = fit_library(movies, series)
    new = candidate(library, outcomes)
    # Before the first adoption the live estimator uses library medians only: score that.
    current = adopted_model(conn) or library.medians_only()
    before, after = score(current, outcomes), loo_score(library, outcomes)
    adopt = before is None or (after is not None and after <= before)
    cur = conn.execute(
        """
        INSERT INTO estimate_models (created_at, params, n, mdape_before, mdape_after, adopted)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            now.astimezone(UTC).isoformat(timespec="seconds"),
            new.to_json(),
            len(outcomes),
            before,
            after,
            int(adopt),
        ),
    )
    conn.commit()
    return Run(cur.lastrowid, len(outcomes), before, after, adopt)


async def run(
    conn: sqlite3.Connection, radarr: RadarrClient, sonarr: SonarrClient, est: Estimator, now: datetime
) -> Run:
    """List the library once, calibrate, and hand the (possibly new) adopted model to `est`."""
    movies = await radarr.movies()
    series = await sonarr.all_series()
    result = calibrate(conn, movies, series, now)
    est.use(adopted_model(conn))
    log.info(
        "estimate calibration v%s: n=%s mdape %s -> %s, %s",
        result.version,
        result.n,
        result.mdape_before,
        result.mdape_after,
        "adopted" if result.adopted else "kept the current model",
    )
    return result


def _local_now() -> datetime:
    return datetime.now().astimezone()


async def run_from_settings() -> None:
    conn = db.connect(settings.database_path)
    try:
        async with RadarrClient.from_settings() as radarr, SonarrClient.from_settings() as sonarr:
            await run(conn, radarr, sonarr, estimator, _local_now())
    finally:
        conn.close()


def last_run_from_settings() -> datetime | None:
    conn = db.connect(settings.database_path)
    try:
        return last_run_at(conn)
    finally:
        conn.close()


def load_from_settings(est: Estimator = estimator) -> None:
    """Hand the adopted model (if any) to the estimator, e.g. at startup."""
    conn = db.connect(settings.database_path)
    try:
        est.use(adopted_model(conn))
    finally:
        conn.close()


def next_run(now: datetime, hour: int) -> datetime:
    """The next `hour`:00 strictly after `now`, in `now`'s time zone."""
    at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    return at if at > now else at + DAY


async def _attempt(job: Callable[[], Awaitable[object]]) -> None:
    """Run once; a failure is logged and the current model stays."""
    try:
        await job()
    except ArrError as exc:
        log.warning("estimate calibration failed: %s", exc)
    except Exception:
        log.exception("estimate calibration failed unexpectedly")


async def run_daily(
    *,
    hour: int | None = None,
    job: Callable[[], Awaitable[object]] = run_from_settings,
    last_run: Callable[[], datetime | None] = last_run_from_settings,
    now: Callable[[], datetime] = _local_now,
    sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
) -> None:
    """Run at startup when the last run is a day old (or there is none), then every day at `hour`
    local time. Only cancellation stops it."""
    hour = settings.estimate_calibrate_hour if hour is None else hour
    try:
        last = last_run()
    except Exception:
        log.exception("could not read the last estimate calibration")
        last = None
    if last is None or now() - last >= DAY:
        await _attempt(job)
    while True:
        t = now()
        await sleep((next_run(t, hour) - t).total_seconds())
        await _attempt(job)
