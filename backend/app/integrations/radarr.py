"""Radarr API v3 client: only the calls the app needs. Files are added, moved and deleted by Radarr.

No call uses `/command`, so nothing here can start a library- or indexer-wide search.
The client holds no main-library guard on purpose: the admin pages (approve, promote)
use the same calls with the main root folder. The guard lives in the services that call it:
- `add_movie` takes any `root_folder_path`. The guest request service always passes the
  guest root folder from settings, never a path taken from the request.
- `delete_movie` and `delete_movie_file` are only reached from Remove from My Locker,
  which first checks that the guest owns the movie (403 otherwise). Main-library movies have no
  guest owner, so they can never match.
- `move_movie` (and `download_ids`, read only) are only reached from the admin-only promote action.
"""

from collections.abc import Collection
from typing import Any

from app.config import Settings, settings
from app.integrations.arr import ArrClient, ArrError, ArrModel, QueueItem, history_download_ids

__all__ = ["ArrError", "Movie", "MovieFile", "MovieLookup", "RadarrClient"]


class MovieLookup(ArrModel):
    """A lookup hit. `id` is set when the movie is already in Radarr."""

    title: str
    tmdb_id: int
    year: int = 0
    runtime: int = 0  # minutes; 0 when unknown
    title_slug: str | None = None
    overview: str | None = None
    images: list[dict[str, Any]] = []
    id: int | None = None
    # Shown on the title page only, checked there (app.search); loose types so an odd value never
    # breaks a search.
    certification: Any = None
    genres: Any = None
    studio: Any = None
    ratings: Any = None
    you_tube_trailer_id: Any = None


class Movie(ArrModel):
    id: int
    title: str
    tmdb_id: int
    year: int = 0
    runtime: int = 0  # minutes; 0 when unknown
    path: str = ""
    root_folder_path: str | None = None
    monitored: bool = False
    has_file: bool = False
    size_on_disk: int = 0
    quality_profile_id: int = 0
    tags: list[int] = []
    images: list[dict[str, Any]] = []


class MovieFile(ArrModel):
    id: int
    movie_id: int
    relative_path: str = ""
    path: str | None = None
    size: int = 0


class RadarrClient(ArrClient):
    service = "Radarr"

    @classmethod
    def from_settings(cls, cfg: Settings = settings, **kwargs: Any) -> "RadarrClient":
        return cls(cfg.radarr_url, cfg.radarr_api_key, **kwargs)

    async def lookup(self, term: str) -> list[MovieLookup]:
        return self._parse_list(
            MovieLookup, await self._request("GET", "/movie/lookup", params={"term": term})
        )

    async def lookup_tmdb(self, tmdb_id: int) -> MovieLookup:
        data = await self._request("GET", "/movie/lookup/tmdb", params={"tmdbId": tmdb_id})
        return self._parse(MovieLookup, data)

    async def add_movie(
        self,
        movie: MovieLookup,
        *,
        root_folder_path: str,
        quality_profile_id: int,
        tags: list[int] | None = None,
        search: bool = True,
    ) -> Movie:
        """Add one movie. With `search`, Radarr searches for this movie only, once, as part of the add."""
        body = {
            "title": movie.title,
            "tmdbId": movie.tmdb_id,
            "year": movie.year,
            "titleSlug": movie.title_slug,
            "images": movie.images,
            "rootFolderPath": root_folder_path,
            "qualityProfileId": quality_profile_id,
            "tags": tags or [],
            "monitored": True,
            "minimumAvailability": "released",
            "addOptions": {"searchForMovie": search},
        }
        return self._parse(Movie, await self._request("POST", "/movie", json=body))

    async def movie(self, movie_id: int) -> Movie:
        return self._parse(Movie, await self._request("GET", f"/movie/{movie_id}"))

    async def movies(self) -> list[Movie]:
        """Every movie in Radarr (one request)."""
        return self._parse_list(Movie, await self._request("GET", "/movie"))

    async def movie_by_tmdb(self, tmdb_id: int) -> Movie | None:
        """The movie in Radarr with this TMDB id, or None when it is not in the library."""
        hits = self._parse_list(Movie, await self._request("GET", "/movie", params={"tmdbId": tmdb_id}))
        return next((m for m in hits if m.tmdb_id == tmdb_id), None)

    async def movie_files(self, movie_id: int) -> list[MovieFile]:
        return self._parse_list(
            MovieFile, await self._request("GET", "/moviefile", params={"movieId": movie_id})
        )

    async def queue(self, movie_id: int | None = None) -> list[QueueItem]:
        params = {"movieId": movie_id} if movie_id is not None else None
        return self._parse_list(QueueItem, await self._request("GET", "/queue/details", params=params))

    async def delete_movie_file(self, movie_file_id: int) -> None:
        await self._request("DELETE", f"/moviefile/{movie_file_id}")

    async def delete_movie(self, movie_id: int, *, delete_files: bool = True) -> None:
        """Remove the movie from Radarr (and by default its files). Never adds an import exclusion."""
        params = {"deleteFiles": str(delete_files).lower(), "addImportExclusion": "false"}
        await self._request("DELETE", f"/movie/{movie_id}", params=params)

    async def download_ids(self, movie_id: int) -> set[str]:
        """Download client ids (torrent hashes, lower case) in this movie's Radarr history."""
        data = await self._request("GET", "/history/movie", params={"movieId": movie_id})
        return history_download_ids(self.service, data)

    async def move_movie(
        self,
        movie_id: int,
        new_path: str,
        *,
        root_folder_path: str | None = None,
        drop_tags: Collection[int] = (),
    ) -> Movie:
        """Change the movie's folder; Radarr moves the files itself (no delete and re-download).
        `drop_tags` are taken off the movie in the same update."""
        raw = await self._request("GET", f"/movie/{movie_id}")
        if not isinstance(raw, dict):
            raise ArrError(self.service, "unexpected Movie shape")
        raw["path"] = new_path
        if root_folder_path is not None:
            raw["rootFolderPath"] = root_folder_path
        raw["tags"] = [t for t in raw.get("tags") or [] if t not in set(drop_tags)]
        data = await self._request("PUT", f"/movie/{movie_id}", params={"moveFiles": "true"}, json=raw)
        return self._parse(Movie, data)
