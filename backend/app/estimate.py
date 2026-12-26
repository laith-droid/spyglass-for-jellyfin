"""Size estimates for a request before it is made, from our own Radarr/Sonarr library.

An estimate comes from a `Model`:
- Movies: bytes per minute of runtime in the guest quality profile (the weighted median over the
  library's movies) times the movie's runtime. When the runtime or the rate is unknown, the median
  movie size in the profile; with no data for the profile, the fallbacks below.
- TV: the same per episode (bytes per episode-minute times the series' episode runtime, else the
  median episode size), times the season's episode count.
- Either is then multiplied by a learned correction (1.0 until guest downloads have taught it
  otherwise), see `app.calibrate`.

The daily calibration job (`app.calibrate`) fits the model and hands the adopted one to the
`Estimator` with `use()`. Until a model has been adopted the estimator works as it always did:
medians only, recomputed at most once an hour, lazily when an estimate is asked for (two list
requests: Radarr `/movie`, Sonarr `/series`). Every number is a few integers kept in memory.
"""

import asyncio
import json
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace

from app.integrations.radarr import Movie, RadarrClient
from app.integrations.sonarr import Season, Series, SonarrClient

GB = 1024**3
MOVIE_FALLBACK_BYTES = 12 * GB
EPISODE_FALLBACK_BYTES = int(2.5 * GB)
# Used when Sonarr does not know how many episodes a season has (e.g. a series not in Sonarr yet).
DEFAULT_EPISODES_PER_SEASON = 10
# Medians are recomputed at most this often (only while no calibrated model has been adopted).
REFRESH_SECONDS = 60 * 60
# Profile key for "the whole library", used when no guest quality profile is configured.
ANY_PROFILE = 0


def weighted_median(samples: Iterable[tuple[int, int]]) -> int | None:
    """Median of `(value, weight)` pairs (lower middle on a tie). None when there is nothing to weigh."""
    pairs = sorted((v, w) for v, w in samples if w > 0)
    total = sum(w for _, w in pairs)
    if total == 0:
        return None
    seen = 0
    for value, weight in pairs:
        seen += weight
        if 2 * seen >= total:
            return value
    raise AssertionError("unreachable")


def _by_profile(samples: list[tuple[int, int, int]]) -> dict[int, int]:
    """`(profile id, value, weight)` samples → median per profile, plus `ANY_PROFILE` over all."""
    groups: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for profile, value, weight in samples:
        groups[profile].append((value, weight))
        groups[ANY_PROFILE].append((value, weight))
    medians = {profile: weighted_median(pairs) for profile, pairs in groups.items()}
    return {profile: m for profile, m in medians.items() if m is not None}


@dataclass(frozen=True)
class Model:
    """Everything an estimate needs. Dicts are keyed by quality profile id (`ANY_PROFILE` = all)."""

    movie: dict[int, int]  # median movie size, bytes
    episode: dict[int, int]  # median episode size, bytes
    movie_rate: dict[int, int] = field(default_factory=dict)  # bytes per minute of runtime
    episode_rate: dict[int, int] = field(default_factory=dict)  # bytes per episode-minute
    # Learned factor per media type ("movie", "season") and per type and profile ("movie:4").
    correction: dict[str, float] = field(default_factory=dict)

    def medians_only(self) -> "Model":
        """The model as it was before calibration: medians, no rates, no correction."""
        return replace(self, movie_rate={}, episode_rate={}, correction={})

    def factor(self, media_type: str, profile_id: int) -> float:
        return self.correction.get(f"{media_type}:{profile_id}", self.correction.get(media_type, 1.0))

    def base_movie(self, profile_id: int, runtime: int = 0) -> int:
        """Uncorrected bytes of one movie: rate × runtime, else the median, else the fallback."""
        rate = self.movie_rate.get(profile_id) if runtime > 0 else None
        if rate:
            return rate * runtime
        return self.movie.get(profile_id, MOVIE_FALLBACK_BYTES)

    def base_episode(self, profile_id: int, runtime: int = 0) -> int:
        """Uncorrected bytes of one episode: rate × runtime, else the median, else the fallback."""
        rate = self.episode_rate.get(profile_id) if runtime > 0 else None
        if rate:
            return rate * runtime
        return self.episode.get(profile_id, EPISODE_FALLBACK_BYTES)

    def base(self, media_type: str, profile_id: int, runtime: int = 0, episodes: int = 1) -> int:
        """Uncorrected bytes of a movie, or of a season of `episodes` episodes."""
        if media_type == "movie":
            return self.base_movie(profile_id, runtime)
        return episodes * self.base_episode(profile_id, runtime)

    def predict(self, media_type: str, profile_id: int, runtime: int = 0, episodes: int = 1) -> int:
        """Bytes of a movie or a season, corrected."""
        return round(
            self.base(media_type, profile_id, runtime, episodes) * self.factor(media_type, profile_id)
        )

    def movie_bytes(self, profile_id: int, runtime: int = 0) -> int:
        return self.predict("movie", profile_id, runtime)

    def episode_bytes(self, profile_id: int, runtime: int = 0) -> int:
        """Bytes of one episode, corrected (the season correction applies per episode too)."""
        return round(self.base_episode(profile_id, runtime) * self.factor("season", profile_id))

    def to_json(self) -> str:
        return json.dumps(
            {
                "movie": self.movie,
                "episode": self.episode,
                "movie_rate": self.movie_rate,
                "episode_rate": self.episode_rate,
                "correction": self.correction,
            },
            sort_keys=True,
        )

    @classmethod
    def from_json(cls, text: str) -> "Model":
        data = json.loads(text)

        def ints(key: str) -> dict[int, int]:
            return {int(k): int(v) for k, v in data.get(key, {}).items()}

        return cls(
            movie=ints("movie"),
            episode=ints("episode"),
            movie_rate=ints("movie_rate"),
            episode_rate=ints("episode_rate"),
            correction={str(k): float(v) for k, v in data.get("correction", {}).items()},
        )


def fit_library(movies: Iterable[Movie], series: Iterable[Series]) -> Model:
    """Medians and per-minute rates per quality profile over the whole library (no correction)."""
    sizes, rates = [], []
    for m in movies:
        if m.size_on_disk > 0:
            sizes.append((m.quality_profile_id, m.size_on_disk, 1))
            if m.runtime > 0:
                rates.append((m.quality_profile_id, m.size_on_disk // m.runtime, 1))
    # Sonarr's series list carries totals per series; each series contributes its mean episode size,
    # weighted by its number of episode files, so the result is the median over episodes.
    episodes, episode_rates = [], []
    for s in series:
        stats = s.statistics
        if stats and stats.episode_file_count > 0 and stats.size_on_disk > 0:
            mean = stats.size_on_disk // stats.episode_file_count
            episodes.append((s.quality_profile_id, mean, stats.episode_file_count))
            if s.runtime > 0:
                episode_rates.append((s.quality_profile_id, mean // s.runtime, stats.episode_file_count))
    return Model(
        movie=_by_profile(sizes),
        episode=_by_profile(episodes),
        movie_rate=_by_profile(rates),
        episode_rate=_by_profile(episode_rates),
    )


async def compute_medians(radarr: RadarrClient, sonarr: SonarrClient) -> Model:
    """The medians-only model from the current library (two list requests)."""
    return fit_library(await radarr.movies(), await sonarr.all_series()).medians_only()


async def season_info(sonarr: SonarrClient, tvdb_id: int, season_number: int) -> tuple[int, int] | None:
    """(episodes in this season, episode runtime in minutes or 0), or None when the series or the
    season does not exist."""
    source = await sonarr.series_by_tvdb(tvdb_id) or await sonarr.lookup_tvdb(tvdb_id)
    if source is None:
        return None
    season = next((s for s in source.seasons if s.season_number == season_number), None)
    return None if season is None else (episodes_in(season), source.runtime)


def episodes_in(season: Season) -> int:
    """The season's episode count as Sonarr knows it, or the default when it does not say."""
    return DEFAULT_EPISODES_PER_SEASON if episodes_guessed(season) else season.statistics.total_episode_count


def episodes_guessed(season: Season) -> bool:
    """True when Sonarr does not know the season's episode count (its lookup has no statistics),
    so `episodes_in` falls back to the default."""
    return not (season.statistics and season.statistics.total_episode_count > 0)


class Estimator:
    """Holds the adopted model, or (until one is adopted) medians recomputed hourly."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._adopted: Model | None = None
        self._medians: Model | None = None
        self._computed_at = 0.0
        self._lock = asyncio.Lock()

    def use(self, model: Model | None) -> None:
        """Estimate with `model` from now on (None: back to the hourly medians)."""
        self._adopted = model

    async def model(self, radarr: RadarrClient, sonarr: SonarrClient) -> Model:
        if self._adopted is not None:
            return self._adopted
        async with self._lock:
            if self._medians is None or self._clock() - self._computed_at >= REFRESH_SECONDS:
                self._medians = await compute_medians(radarr, sonarr)
                self._computed_at = self._clock()
            return self._medians

    async def movie(
        self, radarr: RadarrClient, sonarr: SonarrClient, profile_id: int, runtime: int = 0
    ) -> int:
        """Bytes for one movie; `runtime` in minutes (0 when unknown)."""
        return (await self.model(radarr, sonarr)).movie_bytes(profile_id, runtime)

    async def season(
        self, radarr: RadarrClient, sonarr: SonarrClient, profile_id: int, tvdb_id: int, season_number: int
    ) -> int | None:
        """Bytes for one season, or None when the series or season does not exist."""
        info = await season_info(sonarr, tvdb_id, season_number)
        if info is None:
            return None
        count, runtime = info
        return count * await self.episode(radarr, sonarr, profile_id, runtime)

    async def episode(
        self, radarr: RadarrClient, sonarr: SonarrClient, profile_id: int, runtime: int = 0
    ) -> int:
        """Bytes of one episode; times `episodes_in(season)` it estimates a season."""
        return (await self.model(radarr, sonarr)).episode_bytes(profile_id, runtime)


estimator = Estimator()
