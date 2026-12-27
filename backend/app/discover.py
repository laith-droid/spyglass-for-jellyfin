"""Search filters, people and Browse rows, answered from Seerr (it carries TMDB; Spyglass has no TMDB key).

Seerr is used for lookups only and never asked to request anything. Every title it names then gets the
same state and action as a search hit today (Play / Added / Request), worked out from Jellyfin and the
Radarr/Sonarr libraries: Spyglass's own request flow (budget, estimate, guest folder) is untouched.

- TMDB knows shows by TMDB id, Spyglass keys them by TVDB id: each show is resolved through Seerr's
  `/tv/{id}` (`externalIds.tvdbId`) before it gets a state. A show without a TVDB id is shown, but
  `tvdb_id` stays empty, so it has no page and no Request.
- A card does not need the season list, so shows are not looked up in Sonarr here (that is slow); the
  title page does its own full lookup. Cost per answer: 1-3 Seerr calls, one Radarr and one Sonarr
  library read, one Jellyfin listing; plus one Seerr call per new show (its TVDB id, remembered).
- When Seerr is not set up, down or slower than `SEERR_BUDGET`, typed searches fall back to the
  Radarr/Sonarr lookup (app.search), with the filters that lookup can honour; `limited` tells the page.
- Outside values are kept only as short plain text or numbers in range; images only as Spyglass links.
"""

import asyncio
import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.estimate import Estimator
from app.images import remote_image
from app.integrations.arr import ArrError
from app.integrations.jellyfin import JellyfinClient
from app.integrations.radarr import MovieLookup, RadarrClient
from app.integrations.seerr import SeerrClient, SeerrError
from app.integrations.sonarr import SeriesLookup, SonarrClient
from app.search import (
    PersonHit,
    SearchHit,
    SearchResults,
    _hits,
)

log = logging.getLogger(__name__)

# Seconds Seerr gets for a typed search (the first paint must stay fast), and for Browse and people.
SEERR_BUDGET = 2.5
SEERR_BUDGET_SLOW = 5.0
MAX_HITS = 20
MAX_PEOPLE = 3
MAX_PEOPLE_ONLY = 10  # when the type filter is Actors, people are all there is
MAX_CREDITS = 200  # a whole career; the page shows them 40 at a time
SELF_ROLE = re.compile(r"^(self|himself|herself|themselves)\b", re.IGNORECASE)
TMDB_IMAGE = "https://image.tmdb.org/t/p/w342"
IMAGE_PATH = re.compile(r"^/[A-Za-z0-9_-]{1,100}\.(jpg|png|webp)$")
DATE = re.compile(r"^(\d{4})-\d{2}-\d{2}$")
LANGUAGE = re.compile(r"^[a-z]{2,3}$")

# UI genre → (TMDB movie genre id, TMDB TV genre id). TV merges some genres; None: TV has no such genre.
GENRES: dict[str, tuple[int | None, int | None]] = {
    "action": (28, 10759),
    "adventure": (12, 10759),
    "animation": (16, 16),
    "comedy": (35, 35),
    "crime": (80, 80),
    "documentary": (99, 99),
    "drama": (18, 18),
    "family": (10751, 10751),
    "fantasy": (14, 10765),
    "history": (36, None),
    "horror": (27, None),
    "music": (10402, None),
    "mystery": (9648, 9648),
    "romance": (10749, None),
    "scifi": (878, 10765),
    "thriller": (53, None),
    "war": (10752, 10768),
    "western": (37, 37),
}

Kind = Literal["movie", "tv"]

# The streaming service rows, in page order: (row heading, Seerr `watchProviders` ids, "|" = either).
# Add or remove a service here; the page and the Popular rows follow.
SERVICES: tuple[tuple[str, str], ...] = (
    ("Netflix", "8"),
    ("Apple TV", "350"),
    ("Disney+", "337"),
    ("HBO Max", "1899"),
    ("Prime Video", "9"),
    ("Hulu", "15"),
    ("Peacock", "386"),
    ("Paramount+", "2303|2616"),
)
WATCH_REGION = "US"
# Titles with fewer ratings than this are near-unknown: left out of the Popular and service rows.
MIN_VOTES = 25
# `watchRegion` alone filters nothing, so "popular in the US" means: on one of the services above, there.
POPULAR_ONLY = {
    "watchRegion": WATCH_REGION,
    "watchProviders": "|".join(ids for _, ids in SERVICES),
    "voteCountGte": MIN_VOTES,
}
SERVICE_CACHE_SECONDS = 3600
SERVICE_TIMEOUT = 20.0  # the service rows load behind the page, so a first, uncached read may take long


class Filters(BaseModel):
    """What the filter sheet can set. Everything off means no filter."""

    type: Literal["both", "movie", "tv", "person"] = "both"
    genre: str | None = None
    year_from: int | None = Field(default=None, ge=1900, le=2100)
    year_to: int | None = Field(default=None, ge=1900, le=2100)
    min_rating: float | None = Field(default=None, ge=0, le=10)
    runtime_min: int | None = Field(default=None, ge=0, le=600)
    runtime_max: int | None = Field(default=None, ge=0, le=600)
    language: str | None = None
    availability: Literal["all", "server", "request"] = "all"

    def active(self) -> bool:
        return self != Filters()

    def kinds(self) -> list[Kind]:
        if self.type == "person":
            return []  # people only: no titles
        return ["movie", "tv"] if self.type == "both" else [self.type]

    def genre_id(self, kind: Kind) -> int | None:
        pair = GENRES.get(self.genre or "")
        return pair[0 if kind == "movie" else 1] if pair else None

    def clean(self) -> "Filters":
        """The same filters with unknown genre and language values dropped."""
        keep = self.model_copy()
        if keep.genre not in GENRES:
            keep.genre = None
        if keep.language is not None and not LANGUAGE.match(keep.language):
            keep.language = None
        return keep


def discover_params(kind: Kind, f: Filters) -> dict[str, Any] | None:
    """Filters → Seerr `/discover/movies` or `/discover/tv` query. None when this kind cannot match
    (the genre does not exist for it)."""
    params: dict[str, Any] = {"sortBy": "popularity.desc", "page": 1}
    if f.genre:
        genre = f.genre_id(kind)
        if genre is None:
            return None
        params["genre"] = genre
    gte, lte = (
        ("primaryReleaseDateGte", "primaryReleaseDateLte")
        if kind == "movie"
        else (
            "firstAirDateGte",
            "firstAirDateLte",
        )
    )
    if f.year_from:
        params[gte] = f"{f.year_from}-01-01"
    if f.year_to:
        params[lte] = f"{f.year_to}-12-31"
    if f.min_rating:
        params["voteAverageGte"] = f.min_rating
    if f.runtime_min:
        params["withRuntimeGte"] = f.runtime_min
    if f.runtime_max:
        params["withRuntimeLte"] = f.runtime_max
    if f.language:
        params["language"] = f.language
    return params


# --- reading Seerr's answers ------------------------------------------------------------------


def plain(value: Any, limit: int) -> str | None:
    """A short plain string (whitespace collapsed), or None for anything else."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return text if 0 < len(text) <= limit else None


def number(value: Any, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if low <= value <= high else None


def tmdb_id_of(value: Any) -> int | None:
    n = number(value, 1, 2**31 - 1)
    return int(n) if n is not None and n == int(n) else None


def path_of(path: Any) -> str | None:
    """A TMDB image path ("/abc.jpg") that is plain enough to build a link from, or None."""
    return path if isinstance(path, str) and IMAGE_PATH.match(path) else None


def image_of(path: Any) -> str | None:
    """Spyglass's own image link for a TMDB poster/profile path, or None."""
    safe = path_of(path)
    return remote_image(TMDB_IMAGE + safe, "poster") if safe else None


@dataclass
class Candidate:
    kind: Kind
    tmdb_id: int
    title: str
    year: int
    overview: str
    poster_path: str | None
    language: str | None
    rating: float | None
    genre_ids: list[int]
    date: str = ""  # release or first air date, "YYYY-MM-DD"


def poster_images(c: Candidate) -> list[dict[str, Any]]:
    """The poster in the shape the arr lookups use, so app.search builds the link the usual way."""
    return [{"coverType": "poster", "remoteUrl": TMDB_IMAGE + c.poster_path}] if c.poster_path else []


def candidate(item: dict[str, Any], default: Kind | None = None) -> Candidate | None:
    kind = item.get("mediaType", default)
    if kind not in ("movie", "tv"):
        return None
    tmdb = tmdb_id_of(item.get("id"))
    title = plain(item.get("title" if kind == "movie" else "name"), 200)
    if tmdb is None or title is None:
        return None
    date = DATE.match(str(item.get("releaseDate" if kind == "movie" else "firstAirDate") or ""))
    language = item.get("originalLanguage")
    genres = item.get("genreIds")
    return Candidate(
        kind=kind,
        tmdb_id=tmdb,
        title=title,
        year=int(date.group(1)) if date else 0,
        date=date.group(0) if date else "",
        overview=(plain(item.get("overview"), 2000) or "")[:600],
        poster_path=path_of(item.get("posterPath")),
        language=language if isinstance(language, str) and LANGUAGE.match(language) else None,
        rating=number(item.get("voteAverage"), 0, 10),
        genre_ids=[g for g in genres if isinstance(g, int)] if isinstance(genres, list) else [],
    )


def keep(c: Candidate, f: Filters) -> bool:
    """Filters Seerr's text search cannot apply itself (it has no query options). Runtime is not in its
    answer, so a typed search ignores the runtime fields."""
    if f.type != "both" and c.kind != f.type:
        return False
    if f.genre:
        wanted = f.genre_id(c.kind)
        if wanted is None or wanted not in c.genre_ids:
            return False
    if f.year_from and (not c.year or c.year < f.year_from):
        return False
    if f.year_to and (not c.year or c.year > f.year_to):
        return False
    if f.min_rating and (c.rating is None or c.rating < f.min_rating):
        return False
    return not (f.language and c.language != f.language)


def known_for(item: dict[str, Any]) -> str | None:
    titles = []
    for entry in item.get("knownFor") or []:
        if isinstance(entry, dict) and (t := plain(entry.get("title") or entry.get("name"), 80)):
            titles.append(t)
    if titles:
        return ", ".join(titles[:3])
    return plain(item.get("knownForDepartment"), 40)


def person_of(item: dict[str, Any]) -> PersonHit | None:
    pid, name = tmdb_id_of(item.get("id")), plain(item.get("name"), 120)
    if pid is None or name is None:
        return None
    return PersonHit(id=pid, name=name, photo=image_of(item.get("profilePath")), known_for=known_for(item))


# --- turning candidates into hits -------------------------------------------------------------


@dataclass
class Env:
    """What a hit needs to be marked for one user."""

    user_jellyfin_id: str
    jellyfin: JellyfinClient
    radarr: RadarrClient
    sonarr: SonarrClient
    seerr: SeerrClient
    estimator: Estimator
    movie_profile: int
    series_profile: int
    public_url: str
    guest_series_root: str
    main_series_profile: int = 0
    asked: frozenset[tuple[int, int]] = frozenset()


# TMDB show id → TVDB id (None: it has none). A few thousand small ints at most; cleared when full.
_tvdb_ids: dict[int, int | None] = {}
_TVDB_CACHE_MAX = 2000


async def resolve_tvdb(seerr: SeerrClient, tmdb_id: int) -> int | None:
    """The TVDB id Spyglass keys this show by, or None. Raises SeerrError when Seerr cannot say."""
    if tmdb_id in _tvdb_ids:
        return _tvdb_ids[tmdb_id]
    tvdb = await seerr.tvdb_id(tmdb_id)
    if len(_tvdb_ids) >= _TVDB_CACHE_MAX:
        _tvdb_ids.clear()
    _tvdb_ids[tmdb_id] = tvdb
    return tvdb


async def hits_for(
    candidates: list[Candidate], env: Env, availability: str = "all", limit: int = MAX_HITS
) -> list[SearchHit]:
    """Candidates → hits in the same order (at most `limit`), each with its Play / Added / Request state."""
    # With an availability filter some titles drop out afterwards, so look at twice as many to fill the list.
    seen_titles: set[tuple[str, int]] = set()
    unique = [
        c
        for c in candidates
        if (c.kind, c.tmdb_id) not in seen_titles and not seen_titles.add((c.kind, c.tmdb_id))
    ]
    candidates = unique[: limit * 2 if availability != "all" else limit]
    gate = asyncio.Semaphore(8)

    async def tvdb(c: Candidate) -> int | None:
        async with gate:
            return await resolve_tvdb(env.seerr, c.tmdb_id)

    show_candidates = [c for c in candidates if c.kind == "tv"]
    movie_candidates = [c for c in candidates if c.kind == "movie"]
    tvdb_ids = await asyncio.gather(*(tvdb(c) for c in show_candidates))
    in_radarr, in_sonarr = await _library_ids(env, bool(movie_candidates), bool(show_candidates))

    movies = [
        MovieLookup(
            title=c.title,
            tmdb_id=c.tmdb_id,
            year=c.year,
            overview=c.overview,
            images=poster_images(c),
            id=in_radarr.get(c.tmdb_id),
        )
        for c in movie_candidates
    ]
    shows, tvdb_of = [], dict(zip((c.tmdb_id for c in show_candidates), tvdb_ids, strict=True))
    for c in show_candidates:
        if (tid := tvdb_of[c.tmdb_id]) is not None:
            shows.append(
                SeriesLookup(
                    title=c.title,
                    tvdb_id=tid,
                    year=c.year,
                    overview=c.overview,
                    images=poster_images(c),
                    id=in_sonarr.get(tid),
                )
            )
    movie_hits, series_hits = await _hits(
        movies,
        shows,
        user_jellyfin_id=env.user_jellyfin_id,
        jellyfin=env.jellyfin,
        radarr=env.radarr,
        sonarr=env.sonarr,
        estimator=env.estimator,
        movie_profile=env.movie_profile,
        profiles=(env.series_profile, env.main_series_profile or env.series_profile),
        public_url=env.public_url,
        guest_series_root=env.guest_series_root,
        asked=env.asked,
    )
    by_movie = {h.tmdb_id: h for h in movie_hits}
    by_show = {h.tvdb_id: h for h in series_hits}
    ordered: list[SearchHit] = []
    for c in candidates:
        if c.kind == "movie":
            hit = by_movie.get(c.tmdb_id)
        elif (tid := tvdb_of[c.tmdb_id]) is not None:
            hit = by_show.get(tid)
        else:
            # No TVDB id: shown, but it has no page and nothing to request.
            hit = SearchHit(
                kind="series",
                title=c.title,
                year=c.year,
                overview=c.overview,
                poster=image_of(c.poster_path),
                tmdb_id=c.tmdb_id,
                state="request",
            )
        if hit is not None and available(hit, availability):
            ordered.append(hit)
    return ordered[:limit]


async def _library_ids(env: Env, movies: bool, shows: bool) -> tuple[dict[int, int], dict[int, int]]:
    """(TMDB id → Radarr id, TVDB id → Sonarr id) of what the arrs already hold. A library that cannot be
    read just leaves its titles unmarked."""

    async def radarr_ids() -> dict[int, int]:
        try:
            return {m.tmdb_id: m.id for m in await env.radarr.movies()} if movies else {}
        except ArrError:
            return {}

    async def sonarr_ids() -> dict[int, int]:
        try:
            return {s.tvdb_id: s.id for s in await env.sonarr.all_series()} if shows else {}
        except ArrError:
            return {}

    return await asyncio.gather(radarr_ids(), sonarr_ids())  # type: ignore[return-value]


def available(hit: SearchHit, availability: str) -> bool:
    """ "server": on the server (Play) only. "request": a guest can still ask for it: a movie in the
    `request` state, a show with at least one season in it. Play and Requested titles are dropped."""
    if availability == "server":
        return hit.state == "play"
    if availability == "request":
        if hit.kind == "series":
            if hit.tvdb_id is None:
                return False
            if hit.seasons:
                return any(s.state == "request" for s in hit.seasons)
        return hit.state == "request"
    return True


# --- the three things the page asks for ---------------------------------------------------------


def _words(text: str) -> set[str]:
    folded = unicodedata.normalize("NFKD", text.casefold())
    return set(re.findall(r"\w+", "".join(ch for ch in folded if not unicodedata.combining(ch))))


def strong_match(term: str, name: str) -> bool:
    """True when every word of the person's name is in the query (case and accents ignored)."""
    wanted = _words(name)
    return bool(wanted) and wanted <= _words(term)


async def find(term: str, f: Filters, env: Env, lookup: Any, **fallback: Any) -> SearchResults:
    """A typed search: people and titles from Seerr, else `lookup` (app.search.search, the Radarr/Sonarr
    lookup) called with `fallback`."""
    f = f.clean()
    try:
        async with asyncio.timeout(SEERR_BUDGET):
            items = await env.seerr.search(term)
            if f.availability != "all" and f.type != "person":
                # Titles the filter drops leave gaps: read one more page so the list is not half empty.
                items += await _more(env.seerr.search(term, 2))
            candidates = [c for item in items if (c := candidate(item)) and keep(c, f)]
            only_people = f.type == "person"
            people = (
                []
                if f.active() and not only_people
                else [p for item in items if item.get("mediaType") == "person" and (p := person_of(item))]
            )
            hits = [] if only_people else await hits_for(candidates, env, f.availability)
        if only_people:
            return SearchResults(hits=hits, people=people[:MAX_PEOPLE_ONLY], people_first=True)
        strong = [p for p in people if strong_match(term, p.name)]
        if strong:
            return SearchResults(hits=hits, people=strong[:MAX_PEOPLE], people_first=True)
        return SearchResults(hits=hits, people=people[:MAX_PEOPLE])
    except (SeerrError, TimeoutError) as exc:
        log.warning("Seerr search unavailable (%s); using Radarr and Sonarr", exc or "too slow")
    results = await lookup(term, **fallback)
    results.hits = [h for h in results.hits if fallback_keeps(h, f)]
    results.limited = bool(f.genre or f.min_rating or f.runtime_min or f.runtime_max or f.language)
    return results


def fallback_keeps(hit: SearchHit, f: Filters) -> bool:
    """The filters the arrs' lookup data can honour: type, years and availability."""
    if f.type != "both" and hit.kind != ("movie" if f.type == "movie" else "series"):
        return False
    if (f.year_from and hit.year < f.year_from) or (f.year_to and (not hit.year or hit.year > f.year_to)):
        return False
    return available(hit, f.availability)


async def browse(
    row: Literal["trending", "movies", "shows", "filtered"], f: Filters, env: Env
) -> SearchResults:
    """One Browse row (trending, popular movies, popular shows) or, with filters set, the filtered list.
    Raises SeerrError when Seerr cannot answer; the page then shows no row."""
    f = f.clean()
    try:
        async with asyncio.timeout(SEERR_BUDGET_SLOW):
            candidates: list[Candidate] = []
            fill = f.availability != "all"
            if row == "trending":
                items = await env.seerr.trending()
                if fill:
                    items += await _more(env.seerr.trending(2))
                candidates = [c for item in items if (c := candidate(item))]
            else:
                kinds: list[Kind] = {"movies": ["movie"], "shows": ["tv"]}.get(row) or f.kinds()  # type: ignore[assignment]
                extra = None if row == "filtered" else POPULAR_ONLY
                lists = await asyncio.gather(*(_discover(k, f, env.seerr, fill, extra) for k in kinds))
                for kind, items in zip(kinds, lists, strict=True):
                    candidates += [c for item in items if (c := candidate(item, kind)) and keep(c, f)]
                candidates = _interleave(candidates)
            return SearchResults(hits=await hits_for(candidates, env, f.availability))
    except TimeoutError:
        raise SeerrError("took too long") from None


def _interleave(candidates: list[Candidate]) -> list[Candidate]:
    movies = [c for c in candidates if c.kind == "movie"]
    shows = [c for c in candidates if c.kind == "tv"]
    merged: list[Candidate] = []
    for i in range(max(len(movies), len(shows))):
        merged.extend(x[i] for x in (movies, shows) if i < len(x))
    return merged


async def _more(page: Any) -> list[dict[str, Any]]:
    """The extra page used to fill a list the availability filter thinned out; none when it cannot be read."""
    try:
        return await page
    except SeerrError:
        return []


async def _discover(
    kind: Kind, f: Filters, seerr: SeerrClient, fill: bool = False, extra: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    params = discover_params(kind, f)
    if params is None:
        return []
    params |= extra or {}
    path = "movies" if kind == "movie" else "tv"
    items = await seerr.discover(path, params)
    if fill:
        items += await _more(seerr.discover(path, {**params, "page": 2}))
    return items


# --- the streaming service rows -----------------------------------------------------------------


class ServiceRow(BaseModel):
    name: str
    hits: list[SearchHit]


# Provider ids → (monotonic time read, the row's titles). One short list per service, the same for everyone.
_service_cache: dict[str, tuple[float, list[Candidate]]] = {}


async def _newest(providers: str, seerr: SeerrClient, gate: asyncio.Semaphore) -> list[Candidate]:
    """One service's movies and shows that are already out, merged newest first. Cached for an hour."""
    cached = _service_cache.get(providers)
    if cached is not None and time.monotonic() - cached[0] < SERVICE_CACHE_SECONDS:
        return cached[1]
    today = datetime.now(UTC).date().isoformat()

    async def read(kind: Kind) -> list[Candidate]:
        path, sort, latest = (
            ("movies", "primary_release_date.desc", "primaryReleaseDateLte")
            if kind == "movie"
            else ("tv", "first_air_date.desc", "firstAirDateLte")
        )
        params = {
            "watchProviders": providers,
            "watchRegion": WATCH_REGION,
            "sortBy": sort,
            latest: today,
            "voteCountGte": MIN_VOTES,
        }
        async with gate:
            items = await seerr.discover(path, params)
        return [c for item in items if (c := candidate(item, kind)) and "" < c.date <= today]

    movies, shows = await asyncio.gather(read("movie"), read("tv"))
    found = sorted(movies + shows, key=lambda c: c.date, reverse=True)[:MAX_HITS]
    _service_cache[providers] = (time.monotonic(), found)
    return found


async def service_rows(env: Env) -> list[ServiceRow]:
    """A row per streaming service, newest first. A row Seerr cannot answer is left out; a show whose
    TVDB id cannot be read is left out of its row. The libraries are read once for all rows. A title is in a
    row once, even when two TMDB shows share its TVDB id."""
    gate = asyncio.Semaphore(8)
    # (kind, TMDB id) → what the title's hit is found by.
    keys: dict[tuple[str, int], tuple[str, int | None]] = {}

    async def key(c: Candidate) -> None:
        if c.kind == "movie":
            keys[c.kind, c.tmdb_id] = ("movie", c.tmdb_id)
            return
        try:
            async with gate:
                tvdb = await resolve_tvdb(env.seerr, c.tmdb_id)
        except SeerrError:
            return
        keys[c.kind, c.tmdb_id] = ("series", tvdb) if tvdb is not None else ("no-tvdb", c.tmdb_id)

    async def read(name: str, providers: str) -> list[Candidate]:
        try:
            async with asyncio.timeout(SERVICE_TIMEOUT):
                found = await _newest(providers, env.seerr, gate)
                await asyncio.gather(*(key(c) for c in found))
        except (SeerrError, TimeoutError) as exc:
            log.warning("No %s row (%s)", name, exc or "too slow")
            return []
        return [c for c in found if (c.kind, c.tmdb_id) in keys]

    lists = await asyncio.gather(*(read(name, providers) for name, providers in SERVICES))
    every = [c for found in lists for c in found]
    hits: dict[tuple[str, int | None], SearchHit] = {}
    for hit in await hits_for(every, env, limit=len(every)):
        if hit.kind == "movie":
            hits["movie", hit.tmdb_id] = hit
        elif hit.tvdb_id is not None:
            hits["series", hit.tvdb_id] = hit
        else:
            hits["no-tvdb", hit.tmdb_id] = hit
    rows = []
    for (name, _), found in zip(SERVICES, lists, strict=True):
        in_row = dict.fromkeys(keys[c.kind, c.tmdb_id] for c in found)  # first (newest) occurrence only
        row = [hits[k] for k in in_row if k in hits]
        if row:
            rows.append(ServiceRow(name=name, hits=row))
    return rows


class PersonPage(BaseModel):
    person: PersonHit
    hits: list[SearchHit]


async def person_page(person_id: int, env: Env) -> PersonPage:
    """An actor's or director's films and shows, newest first, each with its usual state and action.
    Raises SeerrError when Seerr cannot answer."""
    try:
        async with asyncio.timeout(SEERR_BUDGET_SLOW):
            info, credits = await asyncio.gather(
                env.seerr.person(person_id), env.seerr.person_credits(person_id)
            )
            person = PersonHit(
                id=person_id,
                name=plain(info.get("name"), 120) or "Unknown",
                photo=image_of(info.get("profilePath")),
                known_for=plain(info.get("knownForDepartment"), 40),
            )
            candidates = credit_candidates(credits)
            return PersonPage(person=person, hits=await hits_for(candidates, env, limit=MAX_CREDITS))
    except TimeoutError:
        raise SeerrError("took too long") from None


def credit_candidates(credits: dict[str, Any]) -> list[Candidate]:
    """Cast and director credits → distinct titles, newest first, at most MAX_CREDITS. Talk-show and
    "Self" appearances, and credits with neither a poster nor a year, are left out."""
    seen: set[tuple[str, int]] = set()
    found: list[Candidate] = []
    entries = [e for e in credits.get("cast") or [] if isinstance(e, dict)]
    entries += [e for e in credits.get("crew") or [] if isinstance(e, dict) and e.get("job") == "Director"]
    for entry in entries:
        if SELF_ROLE.match(str(entry.get("character") or "").strip()):
            continue
        c = candidate(entry)
        if c and (c.poster_path or c.year) and (c.kind, c.tmdb_id) not in seen:
            seen.add((c.kind, c.tmdb_id))
            found.append(c)
    found.sort(key=lambda c: c.year or 0, reverse=True)
    return found[:MAX_CREDITS]
