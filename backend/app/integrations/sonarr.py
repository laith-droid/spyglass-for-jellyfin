"""Sonarr API v3 client: only the calls the app needs. Files are added, moved and deleted by Sonarr.

The only `/command` sent is `SeasonSearch` for one series and one season (`search_season`), so
nothing here can start a library- or indexer-wide search.
The client holds no main-library guard on purpose: the admin pages (approve, promote)
use the same calls with the main root folder. The guard lives in the services that call it:
- `add_series` takes any `root_folder_path`. The guest season request service always
  passes the guest root folder from settings and refuses seasons already in the main library.
- `monitor_season` and `search_season` are reached from that service, for a series it has
  checked is under the guest root folder, once per approved request; and from app.season_asks,
  only for an admin's add or approve of a missing season of a main-library series (no tag
  added), once per season. A guest's ask never reaches them.
- `delete_episode_file`, `unmonitor_season` and `delete_series` are only reached from Remove from
  My Locker, which first checks that the guest owns the season (403 otherwise) and that the
  series is under the guest root folder. Main-library seasons have no guest owner.
  `delete_series` (keeping files) is also reached from the guest season request service, for a
  series that same request has just added to the guest root folder and not searched, when the
  season's real estimate does not fit the budget.
- `move_series` (and `download_ids`, read only) are only reached from the admin-only promote action.
"""

from collections.abc import Collection, Sequence
from typing import Any

from app.config import Settings, settings
from app.integrations.arr import ArrClient, ArrError, ArrModel, QueueItem, history_download_ids

__all__ = [
    "ArrError",
    "EpisodeFile",
    "Season",
    "SeasonStatistics",
    "Series",
    "SeriesStatistics",
    "SeriesLookup",
    "SonarrClient",
]


class SeasonStatistics(ArrModel):
    total_episode_count: int = 0  # includes episodes that have not aired yet
    episode_count: int | None = None  # aired (or already downloaded) monitored episodes
    episode_file_count: int = 0
    size_on_disk: int = 0

    @property
    def aired_complete(self) -> bool:
        """Every aired, monitored episode has its file (a season still airing can be complete).

        Falls back to `total_episode_count` when Sonarr leaves out `episodeCount`.
        """
        aired = self.episode_count if self.episode_count is not None else self.total_episode_count
        return aired > 0 and self.episode_file_count >= aired


class Season(ArrModel):
    season_number: int
    monitored: bool = False
    statistics: SeasonStatistics | None = None


class SeriesStatistics(ArrModel):
    episode_file_count: int = 0
    size_on_disk: int = 0


class SeriesLookup(ArrModel):
    """A lookup hit. `id` is set when the series is already in Sonarr."""

    title: str
    tvdb_id: int
    year: int = 0
    runtime: int = 0  # minutes per episode; 0 when unknown
    title_slug: str | None = None
    overview: str | None = None
    images: list[dict[str, Any]] = []
    seasons: list[Season] = []
    id: int | None = None
    # Shown on the title page only, checked there (app.search); loose types so an odd value never
    # breaks a search. Sonarr's single rating does not say whose it is, so it is not read.
    certification: Any = None
    genres: Any = None
    network: Any = None
    status: Any = None


class Series(ArrModel):
    id: int
    title: str
    tvdb_id: int
    year: int = 0
    runtime: int = 0  # minutes per episode; 0 when unknown
    path: str = ""
    root_folder_path: str | None = None
    monitored: bool = False
    seasons: list[Season] = []
    quality_profile_id: int = 0
    statistics: SeriesStatistics | None = None
    tags: list[int] = []
    images: list[dict[str, Any]] = []


class EpisodeFile(ArrModel):
    id: int
    series_id: int
    season_number: int
    relative_path: str = ""
    path: str | None = None
    size: int = 0


class SonarrClient(ArrClient):
    service = "Sonarr"

    @classmethod
    def from_settings(cls, cfg: Settings = settings, **kwargs: Any) -> "SonarrClient":
        return cls(cfg.sonarr_url, cfg.sonarr_api_key, **kwargs)

    async def lookup(self, term: str) -> list[SeriesLookup]:
        return self._parse_list(
            SeriesLookup, await self._request("GET", "/series/lookup", params={"term": term})
        )

    async def lookup_tvdb(self, tvdb_id: int) -> SeriesLookup | None:
        """Sonarr has no dedicated id endpoint; `tvdb:<id>` as the term returns at most one hit."""
        hits = await self.lookup(f"tvdb:{tvdb_id}")
        return next((h for h in hits if h.tvdb_id == tvdb_id), None)

    async def add_series(
        self,
        series: SeriesLookup,
        *,
        root_folder_path: str,
        quality_profile_id: int,
        monitored_seasons: list[int],
        tags: list[int] | None = None,
        search: bool = True,
    ) -> Series:
        """Add a series with only `monitored_seasons` monitored.

        With `search`, Sonarr searches once for the missing episodes of the monitored seasons only.
        Raises `ArrError` before any request if a requested season is not in `series.seasons`.
        """
        known = {s.season_number for s in series.seasons}
        unknown = sorted(set(monitored_seasons) - known)
        if unknown:
            raise ArrError(self.service, f"season(s) {unknown} not in series {series.tvdb_id}")
        seasons = [
            {"seasonNumber": s.season_number, "monitored": s.season_number in monitored_seasons}
            for s in series.seasons
        ]
        body = {
            "title": series.title,
            "tvdbId": series.tvdb_id,
            "year": series.year,
            "titleSlug": series.title_slug,
            "images": series.images,
            "seasons": seasons,
            "rootFolderPath": root_folder_path,
            "qualityProfileId": quality_profile_id,
            "tags": tags or [],
            "monitored": True,
            "seasonFolder": True,
            "addOptions": {
                # "unknown" tells Sonarr to keep the per-season flags above as sent; any other
                # value (e.g. "all") would override them and widen the search on add.
                "monitor": "unknown",
                "searchForMissingEpisodes": search,
                "searchForCutoffUnmetEpisodes": False,
                "ignoreEpisodesWithFiles": True,
            },
        }
        return self._parse(Series, await self._request("POST", "/series", json=body))

    async def series(self, series_id: int) -> Series:
        return self._parse(Series, await self._request("GET", f"/series/{series_id}"))

    async def all_series(self) -> list[Series]:
        """Every series in Sonarr, with statistics (one request)."""
        return self._parse_list(Series, await self._request("GET", "/series"))

    async def series_by_tvdb(self, tvdb_id: int) -> Series | None:
        """The series in Sonarr with this TVDB id, or None when it is not in the library."""
        hits = self._parse_list(Series, await self._request("GET", "/series", params={"tvdbId": tvdb_id}))
        return next((s for s in hits if s.tvdb_id == tvdb_id), None)

    async def episode_files(self, series_id: int) -> list[EpisodeFile]:
        data = await self._request("GET", "/episodefile", params={"seriesId": series_id})
        return self._parse_list(EpisodeFile, data)

    async def queue(self, series_id: int | None = None) -> list[QueueItem]:
        params = {"seriesId": series_id} if series_id is not None else None
        return self._parse_list(QueueItem, await self._request("GET", "/queue/details", params=params))

    async def delete_episode_file(self, episode_file_id: int) -> None:
        await self._request("DELETE", f"/episodefile/{episode_file_id}")

    async def monitor_season(
        self, series_id: int, season_number: int, *, add_tags: Sequence[int] = ()
    ) -> Series:
        """Turn monitoring on for one season (and add `add_tags`), leaving every other season as it is."""
        raw = await self._request("GET", f"/series/{series_id}")
        if not isinstance(raw, dict) or not isinstance(raw.get("seasons"), list):
            raise ArrError(self.service, "unexpected Series shape")
        season = next((s for s in raw["seasons"] if s.get("seasonNumber") == season_number), None)
        if season is None:
            raise ArrError(self.service, f"season {season_number} not in series {series_id}")
        season["monitored"] = True
        raw["monitored"] = True
        raw["tags"] = sorted(set(raw.get("tags") or []) | set(add_tags))
        return self._parse(Series, await self._request("PUT", f"/series/{series_id}", json=raw))

    async def unmonitor_season(self, series_id: int, season_number: int) -> Series:
        """Turn monitoring off for one season, leaving every other season and the tags as they are."""
        raw = await self._request("GET", f"/series/{series_id}")
        if not isinstance(raw, dict) or not isinstance(raw.get("seasons"), list):
            raise ArrError(self.service, "unexpected Series shape")
        season = next((s for s in raw["seasons"] if s.get("seasonNumber") == season_number), None)
        if season is None:
            raise ArrError(self.service, f"season {season_number} not in series {series_id}")
        season["monitored"] = False
        return self._parse(Series, await self._request("PUT", f"/series/{series_id}", json=raw))

    async def delete_series(self, series_id: int, *, delete_files: bool = True) -> None:
        """Remove the series from Sonarr (and by default its files). Never adds an import exclusion."""
        params = {"deleteFiles": str(delete_files).lower(), "addImportListExclusion": "false"}
        await self._request("DELETE", f"/series/{series_id}", params=params)

    async def search_season(self, series_id: int, season_number: int) -> None:
        """Ask Sonarr to search for the missing episodes of this one season, once."""
        body = {"name": "SeasonSearch", "seriesId": series_id, "seasonNumber": season_number}
        await self._request("POST", "/command", json=body)

    async def download_ids(self, series_id: int) -> set[str]:
        """Download client ids (torrent hashes, lower case) in this series' Sonarr history."""
        data = await self._request("GET", "/history/series", params={"seriesId": series_id})
        return history_download_ids(self.service, data)

    async def move_series(
        self,
        series_id: int,
        new_path: str,
        *,
        root_folder_path: str | None = None,
        drop_tags: Collection[int] = (),
    ) -> Series:
        """Change the series folder; Sonarr moves the files itself (no delete and re-download).
        `drop_tags` are taken off the series in the same update."""
        raw = await self._request("GET", f"/series/{series_id}")
        if not isinstance(raw, dict):
            raise ArrError(self.service, "unexpected Series shape")
        raw["path"] = new_path
        if root_folder_path is not None:
            raw["rootFolderPath"] = root_folder_path
        raw["tags"] = [t for t in raw.get("tags") or [] if t not in set(drop_tags)]
        data = await self._request("PUT", f"/series/{series_id}", params={"moveFiles": "true"}, json=raw)
        return self._parse(Series, data)
