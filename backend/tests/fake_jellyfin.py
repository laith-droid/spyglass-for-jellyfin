"""`GET /Items` as the real Jellyfin answers it, for the fakes in the tests.

Honours only what the real server is known to honour here: `includeItemTypes`, `searchTerm`,
`startIndex` and `limit`. Every other query parameter is ignored, like an unknown one on the real
server (Jellyfin 10.x drops `anyProviderIdEquals` silently), so code that relies on a filter the
server does not apply fails its tests.
"""

import httpx


def items_response(library: list[dict], params: httpx.QueryParams) -> httpx.Response:
    found = list(library)
    types = params.get("includeItemTypes")
    if types:
        wanted = {t.strip().lower() for t in types.split(",")}
        found = [i for i in found if str(i.get("Type", "")).lower() in wanted]
    term = params.get("searchTerm")
    if term:
        found = [i for i in found if term.lower() in str(i.get("Name", "")).lower()]
    total = len(found)
    start = int(params.get("startIndex") or 0)
    found = found[start:]
    if params.get("limit"):
        found = found[: int(params["limit"])]
    return httpx.Response(200, json={"Items": found, "TotalRecordCount": total, "StartIndex": start})


class FakeJellyfin:
    """A Jellyfin server with a fixed library (movies, series and seasons): `/Items` answers as above,
    `/System/Info/Public` gives `SERVER_ID`. `down = True` refuses every connection. `requests` keeps
    every call, to count them."""

    SERVER_ID = "server1"

    def __init__(self, library: list[dict]) -> None:
        self.library = library
        self.down = False
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("refused")
        if request.url.path == "/System/Info/Public":
            return httpx.Response(200, json={"Id": self.SERVER_ID})
        if request.method == "GET" and request.url.path == "/Items":
            return items_response(self.library, request.url.params)
        return httpx.Response(404)

    def item_listings(self) -> list[str]:
        """The item types asked for, one entry per `/Items` call."""
        return [r.url.params.get("includeItemTypes", "") for r in self.requests if r.url.path == "/Items"]

    def override(self):
        """A `get_jellyfin` dependency override talking to this fake."""
        from app.integrations.jellyfin import JellyfinClient

        async def jellyfin_override():
            transport = httpx.MockTransport(self.handle)
            async with JellyfinClient("http://jellyfin.test", "jf-key", transport=transport) as jf:
                yield jf

        return jellyfin_override
