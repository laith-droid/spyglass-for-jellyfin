"""Private "My Movies" / "My TV" playlists, against a fake Jellyfin that keeps playlist state."""

import itertools
import json

import httpx
import pytest

from app import db as dbmod
from app import playlists
from app.config import settings
from app.integrations import jellyfin as jellyfin_mod
from app.integrations.jellyfin import JellyfinClient, JellyfinError
from tests.fake_jellyfin import items_response

ANA, BEN = "jf-ana", "jf-ben"

LIBRARY = [
    {"Id": "m-dune", "Type": "Movie", "ProviderIds": {"Tmdb": "10"}},
    {"Id": "m-alien", "Type": "Movie", "ProviderIds": {"Tmdb": "20"}},
    {"Id": "m-heat", "Type": "Movie", "ProviderIds": {"Tmdb": "30"}},
    {"Id": "s-shared", "Type": "Series", "ProviderIds": {"Tvdb": "100"}},
    {"Id": "s-solo", "Type": "Series", "ProviderIds": {"Tvdb": "200"}},
]
EPISODES = {
    "s-shared": [
        {"Id": "e-sh-1-1", "Type": "Episode", "ParentIndexNumber": 1},
        {"Id": "e-sh-1-2", "Type": "Episode", "ParentIndexNumber": 1},
        {"Id": "e-sh-2-1", "Type": "Episode", "ParentIndexNumber": 2},
    ],
    "s-solo": [{"Id": "e-so-1-1", "Type": "Episode", "ParentIndexNumber": 1}],
}


class FakeJellyfin:
    """Items, episodes and playlists, as far as the playlist sync uses them."""

    def __init__(self):
        self.library = list(LIBRARY)
        self.playlists: dict[str, dict] = {}  # id -> {"owner", "name", "public", "entries": [(entry, item)]}
        self.calls: list[httpx.Request] = []
        self._ids = itertools.count(1)

    def _entry(self, item_id: str) -> tuple[str, str]:
        return (f"entry-{next(self._ids)}", item_id)

    def items(self, owner: str, name: str) -> list[str]:
        [pl] = [p for p in self.playlists.values() if p["owner"] == owner and p["name"] == name]
        return [item for _, item in pl["entries"]]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        q = request.url.params
        path = request.url.path
        if request.method == "GET" and path == "/Items" and q.get("includeItemTypes") == "Episode":
            return httpx.Response(200, json={"Items": EPISODES.get(q["parentId"], [])})
        if request.method == "GET" and path == "/Items":
            return items_response(self.library, q)
        if request.method == "POST" and path == "/Playlists":
            body = json.loads(request.content)
            pid = f"pl-{next(self._ids)}"
            self.playlists[pid] = {
                "owner": body["UserId"],
                "name": body["Name"],
                "public": body["IsPublic"],
                "users": body["Users"],
                "entries": [self._entry(i) for i in body["Ids"]],
            }
            return httpx.Response(200, json={"Id": pid})
        if path.startswith("/Playlists/") and path.endswith("/Items"):
            pid = path.split("/")[2]
            pl = self.playlists.get(pid)
            if pl is None:
                return httpx.Response(404)
            if request.method == "GET":
                items = [{"Id": item, "PlaylistItemId": entry} for entry, item in pl["entries"]]
                return httpx.Response(200, json={"Items": items})
            if request.method == "POST":
                pl["entries"] += [self._entry(i) for i in q["ids"].split(",")]
                return httpx.Response(204)
            if request.method == "DELETE":
                gone = set(q["entryIds"].split(","))
                pl["entries"] = [(e, i) for e, i in pl["entries"] if e not in gone]
                return httpx.Response(204)
        return httpx.Response(500)


@pytest.fixture
def jellyfin():
    return FakeJellyfin()


@pytest.fixture
async def jf(jellyfin):
    async with JellyfinClient(
        "http://jellyfin.test", "jf-key", transport=httpx.MockTransport(jellyfin.handler)
    ) as c:
        yield c


@pytest.fixture
def users(db):
    ana = dbmod.upsert_user(db, ANA, "ana", "guest")["id"]
    ben = dbmod.upsert_user(db, BEN, "ben", "guest")["id"]
    return ana, ben


def own_movie(db, user_id, tmdb_id):
    rid = dbmod.record_request(
        db, user_id=user_id, media_type="movie", title="t", estimate_bytes=0, state="ready", tmdb_id=tmdb_id
    )
    dbmod.add_movie_owner(db, user_id, tmdb_id, rid)
    db.commit()


def own_season(db, user_id, tvdb_id, season):
    rid = dbmod.record_request(
        db,
        user_id=user_id,
        media_type="season",
        title="t",
        estimate_bytes=0,
        state="ready",
        tvdb_id=tvdb_id,
        season_number=season,
    )
    dbmod.add_season_owner(db, user_id, tvdb_id, season, rid)
    db.commit()


@pytest.mark.anyio
async def test_playlists_hold_exactly_each_users_items(db, jf, jellyfin, users):
    ana, ben = users
    own_movie(db, ana, 10)
    own_movie(db, ben, 20)
    own_movie(db, ana, 999)  # not in Jellyfin yet: left out
    own_season(db, ana, 100, 1)
    own_season(db, ben, 100, 2)  # another season of the same series belongs to someone else
    own_season(db, ben, 200, 1)

    await playlists.sync_all(db, jf)

    assert jellyfin.items(ANA, "My Movies") == ["m-dune"]
    assert jellyfin.items(ANA, "My TV") == ["e-sh-1-1", "e-sh-1-2"]
    assert jellyfin.items(BEN, "My Movies") == ["m-alien"]
    assert sorted(jellyfin.items(BEN, "My TV")) == ["e-sh-2-1", "e-so-1-1"]
    assert all(not p["public"] and p["users"] == [] for p in jellyfin.playlists.values())


def library_listings(jellyfin: FakeJellyfin) -> list[httpx.Request]:
    return [
        c
        for c in jellyfin.calls
        if c.url.path == "/Items" and c.url.params.get("includeItemTypes") == "Movie,Series"
    ]


@pytest.mark.anyio
async def test_owned_titles_are_found_in_a_big_paged_library(db, jf, jellyfin, users, monkeypatch):
    # The real server returns its whole library whatever id filter is sent; owned titles sit past page one.
    monkeypatch.setattr(jellyfin_mod, "LIBRARY_PAGE", 4)
    ana, _ = users
    jellyfin.library[:0] = [
        {"Id": f"m-other-{n}", "Type": "Movie", "ProviderIds": {"Tmdb": str(9000 + n)}} for n in range(10)
    ]
    own_movie(db, ana, 30)
    own_season(db, ana, 200, 1)
    await playlists.sync_user(db, jf, ana)
    assert jellyfin.items(ANA, "My Movies") == ["m-heat"]
    assert jellyfin.items(ANA, "My TV") == ["e-so-1-1"]
    starts = [c.url.params["startIndex"] for c in library_listings(jellyfin)]
    assert starts == ["0", "4", "8", "12"]  # 15 titles: one listing, four pages


@pytest.mark.anyio
async def test_one_library_listing_per_sync_not_per_title(db, jf, jellyfin, users):
    ana, _ = users
    for tmdb in (10, 20, 30):
        own_movie(db, ana, tmdb)
    own_season(db, ana, 100, 1)
    own_season(db, ana, 200, 1)
    await playlists.sync_user(db, jf, ana)
    assert len(library_listings(jellyfin)) == 1
    # The next sync reads it fresh (a title imported in between must show up), again once.
    jellyfin.library.append({"Id": "m-new", "Type": "Movie", "ProviderIds": {"Tmdb": "40"}})
    own_movie(db, ana, 40)
    await playlists.sync_user(db, jf, ana)
    assert len(library_listings(jellyfin)) == 2
    assert jellyfin.items(ANA, "My Movies") == ["m-dune", "m-alien", "m-heat", "m-new"]


@pytest.mark.anyio
async def test_sync_adds_and_removes_to_match_ownership(db, jf, jellyfin, users):
    ana, _ = users
    own_movie(db, ana, 10)
    own_season(db, ana, 100, 1)
    await playlists.sync_user(db, jf, ana)
    movies_id = dbmod.playlist_id(db, ana, "movies")

    # Removal: the movie and season go; a new movie arrives.
    db.execute("DELETE FROM ownership WHERE user_id = ?", (ana,))
    own_movie(db, ana, 30)
    await playlists.sync_user(db, jf, ana)

    assert dbmod.playlist_id(db, ana, "movies") == movies_id  # same playlist, edited in place
    assert jellyfin.items(ANA, "My Movies") == ["m-heat"]
    assert jellyfin.items(ANA, "My TV") == []
    assert len(jellyfin.playlists) == 2


@pytest.mark.anyio
async def test_sync_is_idempotent(db, jf, jellyfin, users):
    ana, _ = users
    own_movie(db, ana, 10)
    await playlists.sync_user(db, jf, ana)
    jellyfin.calls.clear()
    await playlists.sync_user(db, jf, ana)
    writes = [c for c in jellyfin.calls if c.method != "GET"]
    assert writes == []
    assert jellyfin.items(ANA, "My Movies") == ["m-dune"]


@pytest.mark.anyio
async def test_no_empty_playlist_is_created(db, jf, jellyfin, users):
    ana, _ = users
    own_movie(db, ana, 999)  # owned, but not in Jellyfin yet
    await playlists.sync_user(db, jf, ana)
    assert jellyfin.playlists == {}


@pytest.mark.anyio
async def test_deleted_playlist_is_made_again(db, jf, jellyfin, users):
    ana, _ = users
    own_movie(db, ana, 10)
    await playlists.sync_user(db, jf, ana)
    jellyfin.playlists.clear()  # someone deleted it in Jellyfin
    await playlists.sync_user(db, jf, ana)
    assert jellyfin.items(ANA, "My Movies") == ["m-dune"]


@pytest.mark.anyio
async def test_other_playlists_with_the_same_name_are_never_touched(db, jf, jellyfin, users):
    ana, _ = users
    jellyfin.playlists["theirs"] = {
        "owner": BEN, "name": "My Movies", "public": True, "users": [], "entries": [("x", "m-alien")]
    }  # fmt: skip
    own_movie(db, ana, 10)
    await playlists.sync_user(db, jf, ana)
    assert jellyfin.playlists["theirs"]["entries"] == [("x", "m-alien")]
    assert jellyfin.items(ANA, "My Movies") == ["m-dune"]


@pytest.mark.anyio
async def test_duplicate_entries_are_dropped(db, jf, jellyfin, users):
    ana, _ = users
    own_movie(db, ana, 10)
    await playlists.sync_user(db, jf, ana)
    pid = dbmod.playlist_id(db, ana, "movies")
    jellyfin.playlists[pid]["entries"].append(("dup", "m-dune"))
    await playlists.sync_user(db, jf, ana)
    assert jellyfin.items(ANA, "My Movies") == ["m-dune"]


@pytest.mark.anyio
async def test_one_users_failure_does_not_stop_the_others(db, jf, jellyfin, users, monkeypatch):
    ana, ben = users
    own_movie(db, ana, 10)
    own_movie(db, ben, 20)
    real = jf.items_by_provider_ids

    async def flaky(user_id, *args, **kwargs):
        if user_id == ANA:
            raise JellyfinError("down")
        return await real(user_id, *args, **kwargs)

    monkeypatch.setattr(jf, "items_by_provider_ids", flaky)
    await playlists.sync_all(db, jf)
    assert jellyfin.items(BEN, "My Movies") == ["m-alien"]


@pytest.mark.anyio
async def test_sync_from_settings_does_nothing_without_jellyfin(db, users, monkeypatch):
    monkeypatch.setattr(settings, "jellyfin_url", "")
    await playlists.sync_user_from_settings(users[0])  # no client, no error


@pytest.mark.anyio
async def test_periodic_waits_at_least_15_minutes(db, monkeypatch):
    monkeypatch.setattr(settings, "jellyfin_url", "http://jellyfin.test")
    waits = []

    async def fake_sync_all(conn, jf):
        pass

    async def fake_sleep(seconds):
        waits.append(seconds)
        raise RuntimeError("stop")

    monkeypatch.setattr(playlists, "sync_all", fake_sync_all)
    with pytest.raises(RuntimeError):
        await playlists.run_periodic(interval=1, sleep=fake_sleep)
    assert waits == [15 * 60]
