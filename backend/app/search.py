"""Universal search: Radarr/Sonarr lookup (TMDB/TVDB) joined with what Jellyfin already has.

Each hit gets a state:
- `play`: already in Jellyfin (main or guest library); comes with a deep link into Jellyfin.
- `added`: Radarr/Sonarr already has it but it is not playable yet (downloading or waiting).
- `request`: nobody has it; comes with the size estimate.
A title Jellyfin has is never `request`, whatever the arrs say. TV hits carry one state per season.

Only lookups and list reads: nothing here adds a title or starts a search. A search first runs the
Radarr and Sonarr lookups in parallel, then matches the TMDB/TVDB ids they returned against the
guest's Jellyfin library listing (read in pages, cached for a few minutes; Jellyfin itself ignores id
filters). Matching on ids rather than the typed text means "dune 2021", "tmdb:438631", alternate titles
and very broad terms still find what is already on the server. Estimates use the cached medians.
Cost: 2 lookups, plus one library listing per cache window. No lookup hits means no Jellyfin call.
Each lookup gets `LOOKUP_TIMEOUT`: when one fails or is slow (Sonarr's show database is down, say), the
other's hits still come back and `missing` names the half that is absent; only both failing is an error.
A missing season of a show Sonarr keeps in the main library is marked `main_library`: it is never
requested into a guest's quarters, an admin adds it and a guest asks for it (see app.season_asks), and
`asked` says the user has a waiting ask for it. Telling needs the series paths, so a search with such
a hit reads the Sonarr series list once; a search without one does not.
Play hits also carry `app_url`, a Swiftfin link; the server id it needs is read once per process.

`title` builds the title page for one movie or show the same way from a single id lookup, and adds
the facts that lookup returns (backdrop, rating, genres, ratings, trailer). Outside values are only
kept when they are short plain text or numbers in range; links are built from checked ids only.
"""

import asyncio
import logging
import re
from collections.abc import Awaitable
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, computed_field

from app.estimate import Estimator, episodes_guessed, episodes_in
from app.images import remote_image
from app.integrations.arr import ArrError
from app.integrations.jellyfin import JellyfinClient
from app.integrations.radarr import MovieLookup, RadarrClient
from app.integrations.sonarr import Season, SeriesLookup, SonarrClient
from app.requests import is_guest_series

log = logging.getLogger(__name__)

State = Literal["play", "added", "request"]
# Seconds one lookup may take before its half is given up; a working lookup answers in one or two.
LOOKUP_TIMEOUT = 5.0
# Swiftfin (iPhone/iPad) only accepts letters, digits and hyphens in each part of its link.
APP_LINK_PART = re.compile(r"[A-Za-z0-9-]+")
# Hits per kind; lookups return far more than anyone scrolls through on a phone.
MAX_PER_KIND = 20


class SeasonHit(BaseModel):
    number: int
    episodes: int
    state: State
    estimate: int | None = None  # bytes, set when state is "request"
    # Sonarr does not know the episode count yet (show not in Sonarr), so `episodes` and `estimate`
    # rest on a guessed count; shown as "about".
    guessed: bool = False
    # The show is in the main library, so the season is not requested into anyone's quarters: an
    # admin adds it, a guest asks for it (app.season_asks). The estimate is for the main profile.
    main_library: bool = False
    # The signed-in user has asked for this season and an admin has not answered yet.
    asked: bool = False


class SearchHit(BaseModel):
    kind: Literal["movie", "series"]
    title: str
    year: int
    overview: str
    poster: str | None
    tmdb_id: int | None = None
    tvdb_id: int | None = None
    state: State
    play_url: str | None = None
    app_url: str | None = None  # Swiftfin link next to play_url, None when a part is unusable
    estimate: int | None = None  # bytes, movies only, set when state is "request"
    seasons: list[SeasonHit] = []

    @computed_field
    @property
    def anchorable(self) -> bool:
        """On the server, so it can get a gold anchor: a movie that plays, or a show with any season
        there. One anchor covers the whole show. Without its id there is nothing to anchor."""
        if (self.tmdb_id if self.kind == "movie" else self.tvdb_id) is None:
            return False
        return self.state == "play" or any(s.state == "play" for s in self.seasons)


class PersonHit(BaseModel):
    """An actor or director found by a search (Seerr only); `id` is their TMDB id."""

    id: int
    name: str
    photo: str | None = None  # Spyglass image link
    known_for: str | None = None  # a few of their titles, or their field


class SearchResults(BaseModel):
    hits: list[SearchHit]
    people: list[PersonHit] = []
    # True when the query is a person's whole name: then `people` (only those) lead above the titles.
    people_first: bool = False
    # True when Seerr could not answer and a filter the Radarr/Sonarr lookup cannot apply was skipped.
    limited: bool = False
    # The half whose lookup failed or was too slow; its hits are absent, the other half's are complete.
    missing: Literal["movies", "shows"] | None = None


class LookupsDown(Exception):
    """Neither the movie nor the show lookup answered."""


def image_url(images: list[dict[str, Any]], cover_type: str) -> str | None:
    """Spyglass's own link (`/api/img/...`) for the first TMDB/TVDB https image of this type
    ("poster", "fanart"), or None."""
    kind = "backdrop" if cover_type == "fanart" else cover_type
    for image in images:
        if image.get("coverType") == cover_type:
            url = image.get("remoteUrl") or image.get("url")
            if isinstance(url, str) and (link := remote_image(url, kind)):
                return link
    return None


def poster_url(images: list[dict[str, Any]]) -> str | None:
    return image_url(images, "poster")


def play_link(public_url: str, item_id: str) -> str:
    return f"{public_url.rstrip('/')}/web/#/details?id={quote(item_id, safe='')}"


def app_link(server_id: str | None, user_id: str | None, item_id: str | None) -> str | None:
    """`swiftfin://<server>/<user>/item/<item>`, or None when a part is missing or not plain."""
    parts = (server_id, user_id, item_id)
    if not all(isinstance(p, str) and APP_LINK_PART.fullmatch(p) for p in parts):
        return None
    return f"swiftfin://{server_id}/{user_id}/item/{item_id}"


# The folder that holds the stand-in files for films that are not out yet (Jellyfin's Coming Soon library).
PLACEHOLDER_FOLDERS = ("coming-soon", "coming soon")


def is_placeholder(path: Any) -> bool:
    """True for a Jellyfin item that lives in the Coming Soon folder: it cannot be watched."""
    if not isinstance(path, str):
        return False
    parts = path.replace("\\", "/").split("/")[:-1]
    return any(part.lower() in PLACEHOLDER_FOLDERS for part in parts)


def jellyfin_index(items: list[dict]) -> tuple[dict[int, str], dict[int, str]]:
    """Jellyfin items → (TMDB id → item id for movies, TVDB id → item id for series).

    Coming Soon placeholders are left out: a title whose only copy is one is not on the server yet."""
    movies: dict[int, str] = {}
    series: dict[int, str] = {}
    for item in items:
        if is_placeholder(item.get("Path")):
            continue
        if item.get("Type") == "Movie":
            target, key = movies, "tmdb"
        elif item.get("Type") == "Series":
            target, key = series, "tvdb"
        else:
            continue
        ids = {str(k).lower(): v for k, v in (item.get("ProviderIds") or {}).items()}
        try:
            target.setdefault(int(ids[key]), str(item["Id"]))
        except (KeyError, TypeError, ValueError):
            continue
    return movies, series


def season_state(season: Season, in_jellyfin: bool, in_sonarr: bool) -> State:
    """One season's state. Jellyfin only knows the series, so Sonarr's episode files decide per season;
    when Sonarr cannot tell (series not in Sonarr, or no statistics), Jellyfin having the series wins."""
    files = season.statistics.episode_file_count if season.statistics else 0
    if in_jellyfin and (files > 0 or not in_sonarr or (season.statistics is None and season.monitored)):
        return "play"
    if in_sonarr and (season.monitored or files > 0):
        return "added"
    return "request"


async def search(
    term: str,
    *,
    user_jellyfin_id: str,
    jellyfin: JellyfinClient,
    radarr: RadarrClient,
    sonarr: SonarrClient,
    estimator: Estimator,
    movie_profile: int,
    series_profile: int,
    public_url: str,
    guest_series_root: str,
    main_series_profile: int = 0,
    asked: frozenset[tuple[int, int]] = frozenset(),
) -> SearchResults:
    """`asked`: (tvdb id, season number) of the user's waiting asks. `main_series_profile`: the
    profile main-library seasons are estimated for (the guest one when 0)."""
    found_movies, found_shows = await asyncio.gather(
        _bounded(radarr.lookup(term), radarr.service), _bounded(sonarr.lookup(term), sonarr.service)
    )
    if found_movies is None and found_shows is None:
        raise LookupsDown
    missing: Literal["movies", "shows"] | None = (
        "movies" if found_movies is None else "shows" if found_shows is None else None
    )
    movies, shows = (found_movies or [])[:MAX_PER_KIND], (found_shows or [])[:MAX_PER_KIND]
    movie_hits, series_hits = await _hits(
        movies,
        shows,
        user_jellyfin_id=user_jellyfin_id,
        jellyfin=jellyfin,
        radarr=radarr,
        sonarr=sonarr,
        estimator=estimator,
        movie_profile=movie_profile,
        profiles=(series_profile, main_series_profile or series_profile),
        public_url=public_url,
        guest_series_root=guest_series_root,
        asked=asked,
    )
    # Interleave so the best movie and the best show both sit near the top.
    merged: list[SearchHit] = []
    for i in range(max(len(movie_hits), len(series_hits))):
        merged.extend(h[i] for h in (movie_hits, series_hits) if i < len(h))
    return SearchResults(hits=merged, missing=missing)


async def _hits(
    movies: list[MovieLookup],
    shows: list[SeriesLookup],
    *,
    user_jellyfin_id: str,
    jellyfin: JellyfinClient,
    radarr: RadarrClient,
    sonarr: SonarrClient,
    estimator: Estimator,
    movie_profile: int,
    profiles: tuple[int, int],
    public_url: str,
    guest_series_root: str,
    asked: frozenset[tuple[int, int]],
) -> tuple[list[SearchHit], list[SearchHit]]:
    """Lookup hits → search hits with their states, estimates and Play links for this user."""
    tmdb_ids = sorted({m.tmdb_id for m in movies if m.tmdb_id})
    tvdb_ids = sorted({s.tvdb_id for s in shows if s.tvdb_id})
    items = await jellyfin.items_by_provider_ids(user_jellyfin_id, tmdb_ids=tmdb_ids, tvdb_ids=tvdb_ids)
    jf_movies, jf_series = jellyfin_index(items)
    main_ids = await _main_library_series_ids(shows, jf_series, sonarr, guest_series_root)
    movie_hits = [
        await _movie_hit(m, jf_movies, radarr, sonarr, estimator, movie_profile, public_url) for m in movies
    ]
    series_hits = [
        await _series_hit(s, jf_series, main_ids, asked, radarr, sonarr, estimator, profiles, public_url)
        for s in shows
    ]
    if jf_movies or jf_series:
        # Only Play links need the server id; failing to read it leaves app_url empty, nothing more.
        server_id = await jellyfin.server_id()
        for hit in movie_hits:
            if hit.state == "play":
                hit.app_url = app_link(server_id, user_jellyfin_id, jf_movies.get(hit.tmdb_id))
        for hit in series_hits:
            if hit.state == "play":
                hit.app_url = app_link(server_id, user_jellyfin_id, jf_series.get(hit.tvdb_id))
    return movie_hits, series_hits


async def _bounded[T](lookup: Awaitable[list[T]], service: str) -> list[T] | None:
    """The lookup's hits, or None when it fails or takes longer than LOOKUP_TIMEOUT."""
    try:
        return await asyncio.wait_for(lookup, LOOKUP_TIMEOUT)
    except TimeoutError:
        log.warning("%s lookup took longer than %ss; searching without it", service, LOOKUP_TIMEOUT)
    except ArrError as exc:
        log.warning("%s lookup failed (%s); searching without it", service, exc.message)
    return None


async def _main_library_series_ids(
    shows: list[SeriesLookup], jf_series: dict[int, str], sonarr: SonarrClient, guest_root: str
) -> set[int]:
    """Sonarr ids of the hits kept in the main library, by the same check the request uses.

    Reads the series list only when a hit is in Sonarr and has a season that would otherwise be "request".
    """

    def has_request(s: SeriesLookup) -> bool:
        in_jellyfin = s.tvdb_id in jf_series
        return any(season_state(x, in_jellyfin, True) == "request" for x in s.seasons if x.season_number > 0)

    if not any(s.id is not None and has_request(s) for s in shows):
        return set()
    return {x.id for x in await sonarr.all_series() if not is_guest_series(x, guest_root)}


async def _movie_hit(
    m: MovieLookup,
    jf_movies: dict[int, str],
    radarr: RadarrClient,
    sonarr: SonarrClient,
    estimator: Estimator,
    profile: int,
    public_url: str,
) -> SearchHit:
    hit = SearchHit(
        kind="movie",
        title=m.title,
        year=m.year,
        overview=m.overview or "",
        poster=poster_url(m.images),
        tmdb_id=m.tmdb_id,
        state="request",
    )
    if m.tmdb_id in jf_movies:
        hit.state, hit.play_url = "play", play_link(public_url, jf_movies[m.tmdb_id])
    elif m.id is not None:
        hit.state = "added"
    else:
        hit.estimate = await estimator.movie(radarr, sonarr, profile, m.runtime)
    return hit


async def _series_hit(
    s: SeriesLookup,
    jf_series: dict[int, str],
    main_ids: set[int],
    asked: frozenset[tuple[int, int]],
    radarr: RadarrClient,
    sonarr: SonarrClient,
    estimator: Estimator,
    profiles: tuple[int, int],
    public_url: str,
) -> SearchHit:
    """`profiles`: (guest, main) quality profile for the estimates."""
    item_id = jf_series.get(s.tvdb_id)
    in_sonarr = s.id is not None
    hit = SearchHit(
        kind="series",
        title=s.title,
        year=s.year,
        overview=s.overview or "",
        poster=poster_url(s.images),
        tvdb_id=s.tvdb_id,
        state="play" if item_id else "added" if in_sonarr else "request",
        play_url=play_link(public_url, item_id) if item_id else None,
    )
    main_library = s.id is not None and s.id in main_ids
    profile = profiles[1] if main_library else profiles[0]
    episode_bytes: int | None = None
    # Season 0 holds specials; they are not requestable on their own.
    for season in sorted((x for x in s.seasons if x.season_number > 0), key=lambda x: x.season_number):
        state = season_state(season, item_id is not None, in_sonarr)
        count = episodes_in(season)
        estimate = None
        if state == "request":
            if episode_bytes is None:
                episode_bytes = await estimator.episode(radarr, sonarr, profile, s.runtime)
            estimate = count * episode_bytes
        main = state == "request" and main_library
        hit.seasons.append(
            SeasonHit(
                number=season.season_number,
                episodes=count,
                state=state,
                estimate=estimate,
                guessed=episodes_guessed(season),
                main_library=main,
                asked=main and (s.tvdb_id, season.season_number) in asked,
            )
        )
    return hit


# The title page (Spyglass → tap a poster): one hit with everything the lookup knows about it.

TitleKind = Literal["movie", "series"]
RatingSource = Literal["imdb", "tmdb", "rottenTomatoes", "metacritic"]
# Radarr names its ratings by source; this is also the order they are shown in.
RATING_SOURCES: tuple[RatingSource, ...] = ("imdb", "tmdb", "rottenTomatoes", "metacritic")
# A YouTube video id: 11 letters, digits, '-' or '_'. Anything else gives no trailer link.
YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]{11}")
MAX_GENRES = 3
MAX_FACT = 60  # characters; anything longer does not belong on the one line of facts


class Rating(BaseModel):
    source: RatingSource
    value: float  # IMDb and TMDB out of 10; Rotten Tomatoes and Metacritic out of 100


class TitleDetails(SearchHit):
    """A search hit plus what the page shows. Anything unknown is None or empty, never a placeholder."""

    backdrop: str | None = None
    certification: str | None = None
    runtime: int | None = None  # minutes; movies only
    genres: list[str] = []
    studio: str | None = None  # the movie's studio or the show's network
    running: bool | None = None  # shows: True while still running, False once ended
    ratings: list[Rating] = []
    trailer_url: str | None = None
    added_by: str | None = None  # on the server: who added it, as the Deck says it


class TitleNotFound(Exception):
    """The lookup does not know this id."""


def fact(value: Any) -> str | None:
    """A short plain string, or None for anything else (empty, too long, not text)."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return text if 0 < len(text) <= MAX_FACT else None


def genres_of(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [g for g in (fact(x) for x in value) if g][:MAX_GENRES]


def ratings_of(value: Any) -> list[Rating]:
    """Radarr's `ratings` ({"imdb": {"value": 7.8, ...}, ...}) → the named ones above zero."""
    if not isinstance(value, dict):
        return []
    found = []
    for source in RATING_SOURCES:
        entry = value.get(source)
        number = entry.get("value") if isinstance(entry, dict) else None
        if isinstance(number, int | float) and not isinstance(number, bool):
            top = 10 if source in ("imdb", "tmdb") else 100
            if 0 < number <= top:
                found.append(Rating(source=source, value=round(float(number), 1)))
    return found


def trailer_link(video_id: Any) -> str | None:
    if isinstance(video_id, str) and YOUTUBE_ID.fullmatch(video_id):
        return f"https://www.youtube.com/watch?v={video_id}"
    return None


def running_of(status: Any) -> bool | None:
    if status == "continuing":
        return True
    if status == "ended":
        return False
    return None


async def title(
    kind: TitleKind,
    item_id: int,
    *,
    user_jellyfin_id: str,
    jellyfin: JellyfinClient,
    radarr: RadarrClient,
    sonarr: SonarrClient,
    estimator: Estimator,
    movie_profile: int,
    series_profile: int,
    public_url: str,
    guest_series_root: str,
    main_series_profile: int = 0,
    asked: frozenset[tuple[int, int]] = frozenset(),
) -> TitleDetails:
    """One movie (TMDB id) or show (TVDB id), with the same states and actions as in search.

    One lookup, plus what a search with this single hit reads. Raises TitleNotFound, ArrError
    (lookup down, or slower than LOOKUP_TIMEOUT) or JellyfinError."""
    service = radarr.service if kind == "movie" else sonarr.service
    try:
        if kind == "movie":
            movie = await asyncio.wait_for(radarr.lookup_tmdb(item_id), LOOKUP_TIMEOUT)
            show = None
        else:
            movie = None
            show = await asyncio.wait_for(sonarr.lookup_tvdb(item_id), LOOKUP_TIMEOUT)
    except TimeoutError:
        raise ArrError(service, "lookup took too long") from None
    except ArrError as exc:
        if exc.status_code == 404:
            raise TitleNotFound from None
        raise
    if (movie is None or movie.tmdb_id != item_id) and (show is None or show.tvdb_id != item_id):
        raise TitleNotFound
    movie_hits, series_hits = await _hits(
        [movie] if movie else [],
        [show] if show else [],
        user_jellyfin_id=user_jellyfin_id,
        jellyfin=jellyfin,
        radarr=radarr,
        sonarr=sonarr,
        estimator=estimator,
        movie_profile=movie_profile,
        profiles=(series_profile, main_series_profile or series_profile),
        public_url=public_url,
        guest_series_root=guest_series_root,
        asked=asked,
    )
    hit = (movie_hits or series_hits)[0].model_dump()
    if movie:
        return TitleDetails(
            **hit,
            backdrop=image_url(movie.images, "fanart"),
            certification=fact(movie.certification),
            runtime=movie.runtime if movie.runtime > 0 else None,
            genres=genres_of(movie.genres),
            studio=fact(movie.studio),
            ratings=ratings_of(movie.ratings),
            trailer_url=trailer_link(movie.you_tube_trailer_id),
        )
    assert show is not None
    return TitleDetails(
        **hit,
        backdrop=image_url(show.images, "fanart"),
        certification=fact(show.certification),
        genres=genres_of(show.genres),
        studio=fact(show.network),
        running=running_of(show.status),
    )
