"""qBittorrent Web API v2 client: only what promote to main needs.

Two calls besides sign-in: list torrents by hash, and remove torrents by hash. Removing is only
reached from the admin-only promote action, and only for torrents in the guest category (the
caller checks the category first), so a main-library torrent is never removed from here.
"""

from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from app.config import Settings, settings

DEFAULT_TIMEOUT = 10.0


class QbitError(Exception):
    """qBittorrent could not be reached, refused the sign-in or answered with a non-2xx status."""


class Torrent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    hash: str
    name: str = ""
    category: str = ""
    content_path: str = ""  # the torrent's file or top folder, as qBittorrent sees it
    save_path: str = ""


class QbitClient:
    """Async client for one qBittorrent instance. Signs in on first use (cookie session)."""

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        base = base_url.rstrip("/")
        # qBittorrent's CSRF check wants a Referer from its own origin.
        self._http = httpx.AsyncClient(
            base_url=base + "/api/v2", headers={"Referer": base}, timeout=timeout, transport=transport
        )
        self._username = username
        self._password = password
        self._signed_in = False

    @classmethod
    def from_settings(cls, cfg: Settings = settings, **kwargs: Any) -> "QbitClient":
        return cls(cfg.qbittorrent_url, cfg.qbittorrent_username, cfg.qbittorrent_password, **kwargs)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _post(self, path: str, data: dict[str, str]) -> httpx.Response:
        try:
            response = await self._http.post(path, data=data)
        except httpx.HTTPError as exc:
            raise QbitError(f"could not reach qBittorrent ({type(exc).__name__})") from exc
        if not response.is_success:
            raise QbitError(f"POST {path} answered {response.status_code}")
        return response

    async def _sign_in(self) -> None:
        if self._signed_in:
            return
        response = await self._post("/auth/login", {"username": self._username, "password": self._password})
        if response.text.strip() != "Ok.":
            raise QbitError("qBittorrent refused the sign-in")
        self._signed_in = True

    async def torrents(self, hashes: list[str]) -> list[Torrent]:
        """The torrents with these hashes that qBittorrent has (unknown hashes are left out)."""
        if not hashes:
            return []
        await self._sign_in()
        try:
            response = await self._http.get("/torrents/info", params={"hashes": "|".join(hashes)})
        except httpx.HTTPError as exc:
            raise QbitError(f"could not reach qBittorrent ({type(exc).__name__})") from exc
        if not response.is_success:
            raise QbitError(f"GET /torrents/info answered {response.status_code}")
        try:
            data = response.json()
            if not isinstance(data, list):
                raise QbitError("expected a list of torrents")
            return [Torrent.model_validate(t) for t in data]
        except (ValueError, ValidationError) as exc:
            raise QbitError("unexpected torrent list shape") from exc

    async def delete(self, hashes: list[str], *, delete_files: bool) -> None:
        """Remove these torrents. With `delete_files`, qBittorrent deletes their downloaded data too."""
        if not hashes:
            return
        await self._sign_in()
        await self._post(
            "/torrents/delete", {"hashes": "|".join(hashes), "deleteFiles": str(delete_files).lower()}
        )
