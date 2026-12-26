"""Seerr API client, lookups only: it carries TMDB's search, discover, trending and people data, so
Spyglass needs no TMDB key of its own. Every call is a GET; nothing here can create a Seerr request
(the one `/request` call only lists who requested what, for the Deck) or touch Seerr's own library.
Server side only: the key never reaches a browser."""

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx

from app.config import Settings, settings

DEFAULT_TIMEOUT = 3.0


class SeerrError(Exception):
    """Seerr is not set up, could not be reached, timed out or answered with an error or odd shape."""


class SeerrClient:
    service = "Seerr"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.configured = bool(base_url and api_key)
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/api/v1",
            headers={"X-Api-Key": api_key},
            timeout=timeout,
            transport=transport,
        )

    @classmethod
    def from_settings(cls, cfg: Settings = settings, **kwargs: Any) -> "SeerrClient":
        return cls(cfg.seerr_url, cfg.seerr_api_key, **kwargs)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.configured:
            raise SeerrError("not configured")
        try:
            # Seerr answers 400 to a `+` for a space, so the query string is built here with `%20`.
            if params:
                path += "?" + "&".join(
                    f"{quote(str(k), safe='')}={quote(str(v), safe='')}" for k, v in params.items()
                )
            response = await self._http.get(path)
        except httpx.HTTPError as exc:
            raise SeerrError(f"could not reach server ({type(exc).__name__})") from exc
        if not response.is_success:
            raise SeerrError(f"GET {path} answered {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise SeerrError(f"GET {path} returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise SeerrError(f"GET {path} returned an unexpected shape")
        return data

    @staticmethod
    def _results(data: dict[str, Any]) -> list[dict[str, Any]]:
        results = data.get("results")
        if not isinstance(results, list):
            raise SeerrError("expected a list of results")
        return [r for r in results if isinstance(r, dict)]

    async def check_key(self) -> None:
        """Raises SeerrError unless Seerr answers and accepts the API key (used by the setup wizard)."""
        await self._get("/auth/me")

    async def search(self, query: str, page: int = 1) -> list[dict[str, Any]]:
        """Movies, shows and people matching the text (`mediaType` movie / tv / person)."""
        return self._results(await self._get("/search", {"query": query, "page": page}))

    async def discover(self, kind: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """`kind` is "movies" or "tv"; params come from app.discover.discover_params."""
        return self._results(await self._get(f"/discover/{kind}", params))

    async def trending(self, page: int = 1) -> list[dict[str, Any]]:
        return self._results(await self._get("/discover/trending", {"page": page}))

    async def person(self, person_id: int) -> dict[str, Any]:
        return await self._get(f"/person/{int(person_id)}")

    async def person_credits(self, person_id: int) -> dict[str, Any]:
        return await self._get(f"/person/{int(person_id)}/combined_credits")

    async def tvdb_id(self, tmdb_id: int) -> int | None:
        """The TVDB id of a show by TMDB id (`externalIds.tvdbId`), None when it has none."""
        data = await self._get(f"/tv/{int(tmdb_id)}")
        external = data.get("externalIds")
        value = external.get("tvdbId") if isinstance(external, dict) else None
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None

    async def available_requests(self, take: int = 100) -> list[dict[str, Any]]:
        """Available requests, most recently modified first, as {"kind": "movie"|"series",
        "ext_id": TMDB/TVDB id, "jellyfin_id": the requester's Jellyfin id} (read for the Deck)."""
        data = await self._get("/request", {"filter": "available", "sort": "modified", "take": str(take)})
        out = []
        for item in self._results(data):
            media = item.get("media") if isinstance(item.get("media"), dict) else {}
            by = item.get("requestedBy") if isinstance(item.get("requestedBy"), dict) else {}
            kind = {"movie": "movie", "tv": "series"}.get(str(item.get("type") or media.get("mediaType")))
            ext = media.get("tmdbId") if kind == "movie" else media.get("tvdbId")
            jf = by.get("jellyfinUserId")
            if kind and isinstance(ext, int) and ext > 0 and isinstance(jf, str) and jf:
                out.append({"kind": kind, "ext_id": ext, "jellyfin_id": jf})
        return out


async def get_seerr() -> AsyncIterator[SeerrClient]:
    async with SeerrClient.from_settings() as seerr:
        yield seerr
