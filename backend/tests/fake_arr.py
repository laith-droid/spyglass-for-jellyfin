"""A tiny in-process fake of a Radarr/Sonarr v3 server for client tests (no network)."""

import json
from collections.abc import Callable
from typing import Any

import httpx

API_KEY = "test-key"
BASE_URL = "http://arr.test"

Handler = Callable[[httpx.Request], httpx.Response]


class FakeArr:
    """Routes `(method, path)` to canned JSON and records every request it receives."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Handler] = {}
        self.requests: list[httpx.Request] = []
        self.transport = httpx.MockTransport(self._handle)

    def on(self, method: str, path: str, body: Any = None, status: int = 200) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            if body is None:
                return httpx.Response(status)
            return httpx.Response(status, json=body)

        self.routes[(method, "/api/v3" + path)] = handler

    def on_call(self, method: str, path: str, handler: Handler) -> None:
        self.routes[(method, "/api/v3" + path)] = handler

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.headers.get("X-Api-Key") != API_KEY:
            return httpx.Response(401)
        handler = self.routes.get((request.method, request.url.path))
        if handler is None:
            return httpx.Response(404, json={"message": "not found"})
        return handler(request)

    @property
    def last(self) -> httpx.Request:
        return self.requests[-1]

    def last_json(self) -> Any:
        return json.loads(self.last.content)
