"""Jellyfin HTTP client: sign-in, user lookup and library search. Never logs passwords or tokens."""

import logging
import time
from itertools import zip_longest

import httpx

log = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(10.0)
CLIENT_VERSION = "0.1.0"
# A rejected API key is logged at most this often, so a wrong key does not flood the log.
KEY_WARNING_INTERVAL = 300.0
_last_key_warning: float | None = None

# What a tile needs from an item: ids for the title page, year and path (poster tags come by default).
ITEM_FIELDS = "ProviderIds,ProductionYear,Path"
# The library listing behind id lookups: pages of this size, kept this long, never more pages than this.
LIBRARY_PAGE = 500
LIBRARY_CACHE_SECONDS = 300.0
LIBRARY_MAX_PAGES = 100
# (server, user id) -> (monotonic time read, items). Only the fields `library_items` lists are kept.
_library_cache: dict[tuple[str, str], tuple[float, list[dict]]] = {}
# The same for seasons: only Id, SeriesId and IndexNumber are kept.
_season_cache: dict[tuple[str, str], tuple[float, list[dict]]] = {}
# server base URL -> Jellyfin server id. It never changes for a server, so it is read once.
_server_id_cache: dict[str, str] = {}


class JellyfinError(Exception):
    """Jellyfin could not be reached or answered with an unexpected error."""


class JellyfinAuthError(JellyfinError):
    """Jellyfin rejected the username or password."""


class JellyfinKeyError(JellyfinError):
    """Jellyfin is up but rejected the server API key (401/403)."""


def _warn_key_rejected(status: int) -> None:
    global _last_key_warning
    now = time.monotonic()
    if _last_key_warning is None or now - _last_key_warning >= KEY_WARNING_INTERVAL:
        _last_key_warning = now
        # Only the fact and the status code, never the key.
        log.warning("Jellyfin rejected the API key (HTTP %s); check GL_JELLYFIN_API_KEY", status)


class JellyfinQuickConnectOff(JellyfinError):
    """Quick Connect is switched off on the server."""


def _auth_header(
    token: str = "",
    client: str = "Spyglass",
    device: str = "Spyglass",
    device_id: str = "spyglass",
) -> str:
    # Jellyfin identifies API clients by this header; the token part is optional.
    value = (
        f'MediaBrowser Client="{client}", Device="{device}", DeviceId="{device_id}", '
        f'Version="{CLIENT_VERSION}"'
    )
    if token:
        value += f', Token="{token}"'
    return value


class JellyfinClient:
    def __init__(self, base_url: str, api_key: str, transport: httpx.AsyncBaseTransport | None = None):
        self._api_key = api_key
        self._http = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=TIMEOUT, transport=transport)

    async def __aenter__(self) -> "JellyfinClient":
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(
        self, method: str, path: str, token: str, authorization: str = "", **kwargs
    ) -> httpx.Response:
        try:
            r = await self._http.request(
                method, path, headers={"Authorization": authorization or _auth_header(token)}, **kwargs
            )
        except httpx.HTTPError as exc:
            # Deliberately no request details: the body may hold a password.
            raise JellyfinError(f"Jellyfin request failed: {type(exc).__name__}") from None
        # Only calls made with the server API key; a guest's own sign-in sends no token.
        if token and token == self._api_key and r.status_code in (401, 403):
            _warn_key_rejected(r.status_code)
            raise JellyfinKeyError(f"Jellyfin rejected the API key ({r.status_code})")
        return r

    async def authenticate_by_name(self, username: str, password: str) -> dict:
        """Check a guest's own Jellyfin login. Returns the Jellyfin user object (Id, Name, ...)."""
        r = await self._request(
            "POST", "/Users/AuthenticateByName", "", json={"Username": username, "Pw": password}
        )
        if r.status_code in (400, 401, 403):
            raise JellyfinAuthError("invalid username or password")
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin sign-in returned {r.status_code}")
        user = r.json().get("User") or {}
        if not user.get("Id"):
            raise JellyfinError("Jellyfin sign-in response had no user")
        return user

    # First-time setup only (app.api.setup): an administrator signs in once so Spyglass can make its own key.

    async def server_info(self) -> tuple[str, str]:
        """(server name, version) from Jellyfin's public endpoint. Proves the address is a Jellyfin."""
        r = await self._request("GET", "/System/Info/Public", "")
        try:
            body = r.json() if r.status_code == 200 else None
        except ValueError:
            body = None
        if not isinstance(body, dict) or "jellyfin" not in str(body.get("ProductName", "")).lower():
            raise JellyfinError("not a Jellyfin server")
        return str(body.get("ServerName") or "Jellyfin"), str(body.get("Version") or "")

    async def open_session(self, username: str, password: str) -> tuple[dict, str]:
        """Sign in and keep the session: (user with Policy, access token). `close_session` ends it."""
        r = await self._request(
            "POST", "/Users/AuthenticateByName", "", json={"Username": username, "Pw": password}
        )
        if r.status_code in (400, 401, 403):
            raise JellyfinAuthError("invalid username or password")
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin sign-in returned {r.status_code}")
        body = r.json()
        user, token = body.get("User") or {}, body.get("AccessToken")
        if not user.get("Id") or not token:
            raise JellyfinError("Jellyfin sign-in response had no session")
        return user, str(token)

    async def close_session(self, token: str) -> None:
        await self._request("POST", "/Sessions/Logout", token)

    async def create_api_key(self, token: str, name: str) -> str:
        """Make an API key called `name` with an administrator's session and return it."""
        before = await self._api_keys(token)
        r = await self._request("POST", "/Auth/Keys", token, params={"app": name})
        if r.status_code not in (200, 204):
            raise JellyfinError(f"Jellyfin answered {r.status_code} to making an API key")
        # Jellyfin does not return the new key; it is the one that was not in the list before.
        made = [k for k, app in (await self._api_keys(token)).items() if k not in before and app == name]
        if not made:
            raise JellyfinError("Jellyfin did not list the new API key")
        return made[0]

    async def delete_api_key(self, token: str, key: str) -> None:
        r = await self._request("DELETE", f"/Auth/Keys/{key}", token)
        if r.status_code not in (200, 204):
            raise JellyfinError(f"Jellyfin answered {r.status_code} to deleting an API key")

    async def _api_keys(self, token: str) -> dict[str, str]:
        r = await self._request("GET", "/Auth/Keys", token)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin answered {r.status_code} to listing API keys")
        items = r.json().get("Items") or []
        return {str(i["AccessToken"]): str(i.get("AppName") or "") for i in items if i.get("AccessToken")}

    # Quick Connect (sign-in by a code typed on a signed-in phone). All three calls carry the same
    # client header: Jellyfin issues the session to the device that started it.

    async def _quick_connect(self, method: str, path: str, device_id: str, **kwargs) -> httpx.Response:
        header = _auth_header(client="Spyglass", device="Spyglass TV", device_id=device_id)
        return await self._request(method, path, "", authorization=header, **kwargs)

    async def quick_connect_initiate(self, device_id: str) -> tuple[str, str]:
        """Start a Quick Connect. Returns (code to show, secret to keep on the server)."""
        r = await self._quick_connect("POST", "/QuickConnect/Initiate", device_id)
        if r.status_code in (401, 403):
            raise JellyfinQuickConnectOff("Quick Connect is off")
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin Quick Connect start returned {r.status_code}")
        body = r.json()
        code, secret = body.get("Code"), body.get("Secret")
        if not code or not secret:
            raise JellyfinError("Jellyfin Quick Connect start had no code")
        return str(code), str(secret)

    async def quick_connect_authorized(self, secret: str, device_id: str) -> bool | None:
        """Whether the code has been entered; None when Jellyfin no longer knows the request."""
        r = await self._quick_connect("GET", "/QuickConnect/Connect", device_id, params={"secret": secret})
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin Quick Connect check returned {r.status_code}")
        return r.json().get("Authenticated") is True

    async def authenticate_with_quick_connect(self, secret: str, device_id: str) -> dict:
        """Sign in with an authorized Quick Connect. Returns the Jellyfin user object."""
        r = await self._quick_connect(
            "POST", "/Users/AuthenticateWithQuickConnect", device_id, json={"Secret": secret}
        )
        if r.status_code in (400, 401, 403, 404):
            raise JellyfinAuthError("Quick Connect sign-in was refused")
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin Quick Connect sign-in returned {r.status_code}")
        user = r.json().get("User") or {}
        if not user.get("Id"):
            raise JellyfinError("Jellyfin sign-in response had no user")
        return user

    async def user_image(self, user_id: str) -> httpx.Response:
        """A user's profile picture (404 when they have none). The caller checks the answer."""
        return await self._request("GET", "/UserImage", self._api_key, params={"userId": user_id})

    async def get_user(self, user_id: str) -> dict:
        r = await self._request("GET", f"/Users/{user_id}", self._api_key)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin user lookup returned {r.status_code}")
        return r.json()

    async def list_users(self) -> list[dict]:
        """Every account on the Jellyfin server."""
        r = await self._request("GET", "/Users", self._api_key)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin user list returned {r.status_code}")
        users = r.json()
        return users if isinstance(users, list) else []

    async def find_user(self, user_id: str) -> dict | None:
        """One Jellyfin account by id, or None when there is no such account. Jellyfin accepts an id
        with or without dashes; use the `Id` in the answer, which has the form sign-in returns."""
        r = await self._request("GET", f"/Users/{user_id}", self._api_key)
        if r.status_code in (400, 404):
            return None
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin user lookup returned {r.status_code}")
        user = r.json()
        return user if isinstance(user, dict) and user.get("Id") else None

    async def virtual_folders(self) -> list[dict]:
        """The server's libraries (Name, ItemId, Locations, ...)."""
        r = await self._request("GET", "/Library/VirtualFolders", self._api_key)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin library list returned {r.status_code}")
        folders = r.json()
        return [f for f in folders if isinstance(f, dict)] if isinstance(folders, list) else []

    async def set_user_policy(self, user_id: str, policy: dict) -> None:
        """Replace a user's whole policy: send every field, or the missing ones fall back to defaults."""
        r = await self._request("POST", f"/Users/{user_id}/Policy", self._api_key, json=policy)
        if r.status_code not in (200, 204):
            raise JellyfinError(f"Jellyfin policy update returned {r.status_code}")

    async def set_user_configuration(self, user_id: str, configuration: dict) -> None:
        """Replace a user's whole display configuration: send every field."""
        r = await self._request("POST", f"/Users/{user_id}/Configuration", self._api_key, json=configuration)
        if r.status_code not in (200, 204):
            raise JellyfinError(f"Jellyfin configuration update returned {r.status_code}")

    async def item_image(self, item_id: str, width: int) -> httpx.Response:
        """A library item's primary image, scaled by Jellyfin to this width. The caller checks the answer."""
        return await self._request(
            "GET", f"/Items/{item_id}/Images/Primary", self._api_key, params={"maxWidth": width}
        )

    async def server_id(self) -> str | None:
        """The server's `Id` from the public System/Info, read once per process and kept.
        None when it cannot be read (nothing is cached then, so a later call tries again)."""
        key = str(self._http.base_url)
        if key in _server_id_cache:
            return _server_id_cache[key]
        try:
            r = await self._request("GET", "/System/Info/Public", "")
            body = r.json() if r.status_code == 200 else {}
        except (JellyfinError, ValueError):
            return None
        server = body.get("Id") if isinstance(body, dict) else None
        if not isinstance(server, str) or not server:
            return None
        _server_id_cache[key] = server
        return server

    async def search_items(self, user_id: str, term: str, limit: int = 20) -> list[dict]:
        """Movies and series visible to `user_id` whose name matches `term`."""
        params = {
            "userId": user_id,
            "searchTerm": term,
            "includeItemTypes": "Movie,Series",
            "recursive": "true",
            "limit": str(limit),
            "fields": "ProviderIds",
        }
        r = await self._request("GET", "/Items", self._api_key, params=params)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin search returned {r.status_code}")
        return r.json().get("Items", [])

    async def semantic_items(self, user_id: str, term: str, limit: int, timeout: float) -> list[dict]:
        """Movies and series visible to `user_id` that the server's search finds for a description.

        The same `searchTerm` call as `search_items`: the server's search plugin runs keyword and
        meaning-based search there. Asked as the user, so library permissions apply. Gives up after
        `timeout` seconds (httpx per-phase timeout; the caller also bounds the whole call)."""
        params = {
            "userId": user_id,
            "searchTerm": term,
            "includeItemTypes": "Movie,Series",
            "recursive": "true",
            "limit": str(limit),
            "fields": ITEM_FIELDS,
            "enableUserData": "false",
        }
        r = await self._request("GET", "/Items", self._api_key, params=params, timeout=timeout)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin search returned {r.status_code}")
        return [i for i in r.json().get("Items") or [] if isinstance(i, dict)]

    async def recommendations(self, user_id: str, kind: str) -> list[str]:
        """Item ids the search plugin recommends to this user for `kind` ("Movie" or "Series"), in its
        order. `stable=true` keeps the answer from reshuffling on every call. The plugin may answer with
        item objects or bare ids; both are read. A server without the plugin (404) gives no ids."""
        params = {"userId": user_id, "type": kind, "stable": "true"}
        r = await self._request("GET", "/meilisearch/recommendations", self._api_key, params=params)
        if r.status_code == 404:
            return []
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin recommendations returned {r.status_code}")
        body = r.json()
        entries = body.get("Items") if isinstance(body, dict) else body
        if not isinstance(entries, list):
            entries = []
        # The plugin answers rows ({"items": [{"id": ...}]}); older shapes are flat lists of items or ids.
        # Rows are interleaved so one baseline title does not fill the whole shelf.
        lists: list[list] = []
        flat: list = []
        for entry in entries:
            rows = entry.get("items") if isinstance(entry, dict) else None
            if isinstance(rows, list):
                lists.append(rows)
            else:
                flat.append(entry)
        lists.append(flat)
        ordered = [e for group in zip_longest(*lists) for e in group if e is not None]
        ids: list[str] = []
        for entry in ordered:
            item_id = (entry.get("id") or entry.get("Id")) if isinstance(entry, dict) else entry
            if isinstance(item_id, str) and item_id and item_id not in ids:
                ids.append(item_id)
        return ids

    async def similar_ids(self, user_id: str, item_id: str, limit: int) -> list[str]:
        """Item ids Jellyfin calls similar to `item_id`, best first. Standard Jellyfin answers
        `{"Items": [{"Id": ...}]}`; the search plugin's fork may use lower-case keys or bare ids, so all
        are read. An unknown item (404) gives no ids."""
        params = {"userId": user_id, "limit": str(limit)}
        r = await self._request("GET", f"/Items/{item_id}/Similar", self._api_key, params=params)
        if r.status_code in (400, 404):
            return []
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin similar items returned {r.status_code}")
        body = r.json()
        entries = (body.get("Items") or body.get("items")) if isinstance(body, dict) else body
        ids: list[str] = []
        for entry in entries if isinstance(entries, list) else []:
            found = (entry.get("Id") or entry.get("id")) if isinstance(entry, dict) else entry
            if isinstance(found, str) and found and found != item_id and found not in ids:
                ids.append(found)
        return ids

    async def items_by_ids(self, user_id: str, item_ids: list[str]) -> list[dict]:
        """These items as `user_id` sees them, with their play state (ones the user cannot see are absent)."""
        if not item_ids:
            return []
        params = {
            "userId": user_id,
            "ids": ",".join(item_ids),
            "includeItemTypes": "Movie,Series",
            "recursive": "true",
            "fields": ITEM_FIELDS + ",RecursiveItemCount",
            "enableUserData": "true",
        }
        r = await self._request("GET", "/Items", self._api_key, params=params)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin item lookup returned {r.status_code}")
        return [i for i in r.json().get("Items") or [] if isinstance(i, dict)]

    async def library_items(self, user_id: str, max_age: float = LIBRARY_CACHE_SECONDS) -> list[dict]:
        """Every movie and series visible to `user_id`: only the id, name, type, provider ids, year
        and path of each.

        Read in pages and kept for `max_age` seconds, so many lookups in a row cost one listing.
        Pass `max_age=0` to read it fresh (the fresh copy is cached too)."""
        key = (str(self._http.base_url), user_id)
        now = time.monotonic()
        cached = _library_cache.get(key)
        if cached is not None and now - cached[0] < max_age:
            return cached[1]
        items: list[dict] = []
        for page_number in range(LIBRARY_MAX_PAGES):
            params = {
                "userId": user_id,
                "includeItemTypes": "Movie,Series",
                "recursive": "true",
                "fields": "ProviderIds,ProductionYear,Path",
                "sortBy": "SortName",
                "startIndex": str(page_number * LIBRARY_PAGE),
                "limit": str(LIBRARY_PAGE),
                "enableImages": "false",
                "enableUserData": "false",
            }
            r = await self._request("GET", "/Items", self._api_key, params=params)
            if r.status_code != 200:
                raise JellyfinError(f"Jellyfin library listing returned {r.status_code}")
            body = r.json()
            page = body.get("Items") or []
            items += [
                {
                    "Id": i.get("Id"),
                    "Name": i.get("Name"),
                    "Type": i.get("Type"),
                    "ProviderIds": i.get("ProviderIds") or {},
                    "ProductionYear": i.get("ProductionYear"),
                    "Path": i.get("Path"),
                }
                for i in page
            ]
            total = body.get("TotalRecordCount")
            if len(page) < LIBRARY_PAGE or (isinstance(total, int) and len(items) >= total):
                break
        for stale in [k for k, (at, _) in _library_cache.items() if now - at >= LIBRARY_CACHE_SECONDS]:
            del _library_cache[stale]
        _library_cache[key] = (now, items)
        return items

    async def newest_in_library(self, user_id: str, library_id: str, limit: int) -> list[dict]:
        """The newest movies and series (never episodes) of one library as `user_id` sees it."""
        params = {
            "userId": user_id,
            "parentId": library_id,
            "includeItemTypes": "Movie,Series",
            "recursive": "true",
            "sortBy": "DateCreated",
            "sortOrder": "Descending",
            "limit": str(limit),
            "fields": "ProviderIds,Path,DateCreated,ProductionYear",
            "enableUserData": "false",
        }
        r = await self._request("GET", "/Items", self._api_key, params=params)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin recent listing returned {r.status_code}")
        items = r.json().get("Items") or []
        return [i for i in items if isinstance(i, dict)]

    async def seasons(self, user_id: str) -> list[dict]:
        """Every season visible to `user_id`, as {"Id", "SeriesId", "IndexNumber"} only. Read in pages
        and kept like `library_items`, so Quarters polling its requests costs one listing per window."""
        key = (str(self._http.base_url), user_id)
        now = time.monotonic()
        cached = _season_cache.get(key)
        if cached is not None and now - cached[0] < LIBRARY_CACHE_SECONDS:
            return cached[1]
        seasons: list[dict] = []
        for page_number in range(LIBRARY_MAX_PAGES):
            params = {
                "userId": user_id,
                "includeItemTypes": "Season",
                "recursive": "true",
                "startIndex": str(page_number * LIBRARY_PAGE),
                "limit": str(LIBRARY_PAGE),
                "enableImages": "false",
                "enableUserData": "false",
            }
            r = await self._request("GET", "/Items", self._api_key, params=params)
            if r.status_code != 200:
                raise JellyfinError(f"Jellyfin season listing returned {r.status_code}")
            body = r.json()
            page = body.get("Items") or []
            seasons += [
                {"Id": i.get("Id"), "SeriesId": i.get("SeriesId"), "IndexNumber": i.get("IndexNumber")}
                for i in page
            ]
            total = body.get("TotalRecordCount")
            if len(page) < LIBRARY_PAGE or (isinstance(total, int) and len(seasons) >= total):
                break
        for stale in [k for k, (at, _) in _season_cache.items() if now - at >= LIBRARY_CACHE_SECONDS]:
            del _season_cache[stale]
        _season_cache[key] = (now, seasons)
        return seasons

    async def items_by_provider_ids(
        self,
        user_id: str,
        tmdb_ids: list[int],
        tvdb_ids: list[int],
        max_age: float = LIBRARY_CACHE_SECONDS,
    ) -> list[dict]:
        """Movies and series visible to `user_id` that carry any of the given TMDB/TVDB ids.

        Jellyfin ignores id filters on /Items (anyProviderIdEquals does nothing), so this joins the
        user's library listing (see `library_items`) on ProviderIds here instead."""
        wanted = {("tmdb", str(i)) for i in tmdb_ids} | {("tvdb", str(i)) for i in tvdb_ids}
        if not wanted:
            return []
        found = []
        for item in await self.library_items(user_id, max_age=max_age):
            ids = {(str(k).lower(), str(v)) for k, v in item["ProviderIds"].items()}
            if ids & wanted:
                found.append(item)
        return found

    # Playlists. The API key acts on behalf of the given user; every playlist made here is private.

    async def create_playlist(self, user_id: str, name: str, media_type: str, item_ids: list[str]) -> str:
        """Create a private playlist owned by `user_id` and return its id."""
        body = {
            "Name": name,
            "UserId": user_id,
            "MediaType": media_type,
            "Ids": item_ids,
            "Users": [],
            "IsPublic": False,
        }
        r = await self._request("POST", "/Playlists", self._api_key, json=body)
        if r.status_code not in (200, 201):
            raise JellyfinError(f"Jellyfin playlist create returned {r.status_code}")
        playlist_id = r.json().get("Id")
        if not playlist_id:
            raise JellyfinError("Jellyfin playlist create response had no id")
        return playlist_id

    async def playlist_items(self, playlist_id: str, user_id: str) -> list[dict] | None:
        """Entries of a playlist (the item `Id` plus the `PlaylistItemId` that removes the entry),
        or None when the playlist no longer exists."""
        params = {"userId": user_id}
        r = await self._request("GET", f"/Playlists/{playlist_id}/Items", self._api_key, params=params)
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin playlist items returned {r.status_code}")
        return r.json().get("Items", [])

    async def add_to_playlist(self, playlist_id: str, user_id: str, item_ids: list[str]) -> None:
        params = {"ids": ",".join(item_ids), "userId": user_id}
        r = await self._request("POST", f"/Playlists/{playlist_id}/Items", self._api_key, params=params)
        if r.status_code not in (200, 204):
            raise JellyfinError(f"Jellyfin playlist add returned {r.status_code}")

    async def remove_from_playlist(self, playlist_id: str, entry_ids: list[str]) -> None:
        params = {"entryIds": ",".join(entry_ids)}
        r = await self._request("DELETE", f"/Playlists/{playlist_id}/Items", self._api_key, params=params)
        if r.status_code not in (200, 204):
            raise JellyfinError(f"Jellyfin playlist remove returned {r.status_code}")

    async def get_item(self, user_id: str, item_id: str) -> dict | None:
        """One library item visible to `user_id` (any type), or None when there is no such item."""
        params = {"userId": user_id, "ids": item_id, "recursive": "true"}
        r = await self._request("GET", "/Items", self._api_key, params=params)
        if r.status_code in (400, 404):
            return None
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin item lookup returned {r.status_code}")
        # Only an exact id match counts; never trust that the server filtered.
        return next((i for i in r.json().get("Items", []) if i.get("Id") == item_id), None)

    async def scheduled_task(self, key: str) -> dict | None:
        """The scheduled task with this `Key` (Id, State, ...), or None when the server has none."""
        r = await self._request("GET", "/ScheduledTasks", self._api_key)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin task list returned {r.status_code}")
        tasks = r.json()
        if not isinstance(tasks, list):
            return None
        return next((t for t in tasks if isinstance(t, dict) and t.get("Key") == key and t.get("Id")), None)

    async def start_scheduled_task(self, task_id: str) -> None:
        r = await self._request("POST", f"/ScheduledTasks/Running/{task_id}", self._api_key)
        if r.status_code not in (200, 204):
            raise JellyfinError(f"Jellyfin task start returned {r.status_code}")

    async def series_episodes(self, user_id: str, series_id: str) -> list[dict]:
        """Every episode of a series visible to `user_id`, with its season in `ParentIndexNumber`."""
        params = {
            "userId": user_id,
            "parentId": series_id,
            "includeItemTypes": "Episode",
            "recursive": "true",
        }
        r = await self._request("GET", "/Items", self._api_key, params=params)
        if r.status_code != 200:
            raise JellyfinError(f"Jellyfin episode lookup returned {r.status_code}")
        return r.json().get("Items", [])
