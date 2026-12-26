"""Shared HTTP plumbing for the Radarr and Sonarr v3 clients.

The clients only wrap API calls; they hold no business rules (budgets, ownership) and never send
`/command` requests other than Sonarr's one-season `SeasonSearch`, so nothing here can start a
library-wide or indexer-wide search.
"""

from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic.alias_generators import to_camel

DEFAULT_TIMEOUT = 10.0


class ArrError(Exception):
    """Radarr or Sonarr could not be reached, timed out or answered with a non-2xx status.

    `status_code` is None when there was no HTTP answer at all (timeout, connection refused).
    """

    def __init__(self, service: str, message: str, status_code: int | None = None):
        super().__init__(f"{service}: {message}")
        self.service = service
        self.message = message
        self.status_code = status_code


class ArrModel(BaseModel):
    """Typed view of an *arr JSON object: camelCase on the wire, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class RootFolder(ArrModel):
    id: int
    path: str
    accessible: bool = True
    free_space: int | None = None


class QualityProfile(ArrModel):
    id: int
    name: str = ""


class SystemStatus(ArrModel):
    app_name: str = ""
    version: str = ""


class Tag(ArrModel):
    id: int
    label: str


class QueueItem(ArrModel):
    id: int
    title: str = ""
    status: str = ""
    size: float = 0
    sizeleft: float = 0
    timeleft: str | None = None
    tracked_download_state: str | None = None
    download_id: str | None = None
    movie_id: int | None = None
    series_id: int | None = None
    episode_id: int | None = None
    season_number: int | None = None


class ArrClient:
    """Async client for one *arr instance. Use as `async with Client(...) as c:` or call `aclose()`."""

    service = "arr"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/api/v3",
            headers={"X-Api-Key": api_key},
            timeout=timeout,
            transport=transport,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        try:
            response = await self._http.request(method, path, params=params, json=json)
        except httpx.TimeoutException as exc:
            raise ArrError(self.service, f"timed out on {method} {path}") from exc
        except httpx.HTTPError as exc:
            raise ArrError(self.service, f"could not reach server ({type(exc).__name__})") from exc
        if not response.is_success:
            raise ArrError(
                self.service,
                f"{method} {path} answered {response.status_code}",
                status_code=response.status_code,
            )
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise ArrError(self.service, f"{method} {path} returned invalid JSON") from exc

    def _parse[M: BaseModel](self, model: type[M], data: Any) -> M:
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            raise ArrError(self.service, f"unexpected {model.__name__} shape") from exc

    def _parse_list[M: BaseModel](self, model: type[M], data: Any) -> list[M]:
        if not isinstance(data, list):
            raise ArrError(self.service, f"expected a list of {model.__name__}")
        return [self._parse(model, item) for item in data]

    # Calls that are identical in Radarr and Sonarr v3.

    async def root_folders(self) -> list[RootFolder]:
        return self._parse_list(RootFolder, await self._request("GET", "/rootfolder"))

    async def quality_profiles(self) -> list[QualityProfile]:
        return self._parse_list(QualityProfile, await self._request("GET", "/qualityprofile"))

    async def system_status(self) -> SystemStatus:
        return self._parse(SystemStatus, await self._request("GET", "/system/status"))

    async def tags(self) -> list[Tag]:
        return self._parse_list(Tag, await self._request("GET", "/tag"))

    async def create_tag(self, label: str) -> Tag:
        return self._parse(Tag, await self._request("POST", "/tag", json={"label": label}))


def history_download_ids(service: str, data: Any) -> set[str]:
    """Distinct `downloadId`s (lower case) of a Radarr/Sonarr history list; rows without one are skipped."""
    if isinstance(data, dict):  # some versions wrap history in a page object
        data = data.get("records")
    if not isinstance(data, list):
        raise ArrError(service, "expected a list of history records")
    return {
        row["downloadId"].lower()
        for row in data
        if isinstance(row, dict) and isinstance(row.get("downloadId"), str) and row["downloadId"]
    }
