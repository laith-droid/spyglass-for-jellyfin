"""Semantic "On the server" search and the "Picked for you" row."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import semantic
from app.api.auth import get_jellyfin
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.jellyfin import JellyfinClient
from app.main import app

PUBLIC = "https://media.example"
JF_USER = "a0000000000000000000000000000001"


def item(n: int, kind: str = "Movie", name: str | None = None, **extra) -> dict:
    key = "Tmdb" if kind == "Movie" else "Tvdb"
    return {
        "Id": f"i{n}",
        "Name": name or f"Title {n}",
        "Type": kind,
        "ProviderIds": {key: str(100 + n)},
        "ProductionYear": 1999,
        "ImageTags": {"Primary": "t"},
        **extra,
    }


@pytest.fixture
def jf():
    """Fake server. `found`: answer to a searchTerm; `recs`: type -> ids; `items`: by id; `delay`: seconds
    the search takes; `down`: refuse everything."""
    state = {"found": [], "recs": {}, "items": {}, "delay": 0.0, "down": False, "requests": []}

    async def handle(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        if state["down"]:
            raise httpx.ConnectError("refused")
        p = request.url.params
        path = request.url.path
        if path == "/System/Info/Public":
            return httpx.Response(200, json={"Id": "server1"})
        if path == "/meilisearch/recommendations":
            assert p["userId"] == JF_USER and p["stable"] == "true"
            assert request.headers["Authorization"].endswith('Token="jf-key"')
            if p["type"] in state.get("rows", {}):
                return httpx.Response(200, json=state["rows"][p["type"]])
            return httpx.Response(200, json=[{"Id": i} for i in state["recs"].get(p["type"], [])])
        if path == "/Items" and p.get("searchTerm"):
            assert p["userId"] == JF_USER  # as the user, so library permissions apply
            await asyncio.sleep(state["delay"])
            return httpx.Response(200, json={"Items": state["found"]})
        if path == "/Items" and p.get("ids"):
            wanted = p["ids"].split(",")
            return httpx.Response(
                200, json={"Items": [state["items"][i] for i in wanted if i in state["items"]]}
            )
        return httpx.Response(404)

    async def override():
        async with JellyfinClient("http://jf.test", "jf-key", transport=httpx.MockTransport(handle)) as c:
            yield c

    app.dependency_overrides[get_jellyfin] = override
    yield state
    app.dependency_overrides.clear()


@pytest.fixture
def client(db, jf, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "jellyfin_public_url", PUBLIC)
    semantic._picked_cache.clear()
    c = TestClient(app, base_url="https://testserver")
    user = dbmod.upsert_user(db, JF_USER, "ana", "guest")
    c.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    return c


# The description heuristic


@pytest.mark.parametrize(
    ("term", "names", "expected"),
    [
        ("90s heist movie", ["Ocean's Eleven"], True),  # more than two words
        ("cozy british mystery", [], True),
        ("a heist", ["Ocean's Eleven"], True),  # short, and no name has it
        ("heist", ["The Heist of the Century"], False),  # a title match: keyword search covers it
        ("  DUNE ", ["Dune: Part Two"], False),  # case and spaces do not matter
        ("dune", [], True),  # nothing matched at all
    ],
)
def test_reads_as_description(term, names, expected):
    assert semantic.reads_as_description(term, names) is expected


# On the server


def test_a_description_gives_play_hits(client, jf):
    jf["found"] = [item(1, name="Ocean's Eleven"), item(2, name="Now You See Me")]
    r = client.get("/api/search/server", params={"q": "a heist"})
    assert r.status_code == 200
    hits = r.json()
    assert [h["title"] for h in hits] == ["Ocean's Eleven", "Now You See Me"]
    assert hits[0]["state"] == "play" and hits[0]["play_url"] == f"{PUBLIC}/web/#/details?id=i1"
    assert hits[0]["tmdb_id"] == 101


def test_a_title_search_gives_nothing(client, jf):
    jf["found"] = [item(1, name="Dune")]
    assert client.get("/api/search/server", params={"q": "dune"}).json() == []


def test_a_long_term_is_a_description_even_if_a_name_matches(client, jf):
    jf["found"] = [item(1, name="Heist Night in the City")]
    hits = client.get("/api/search/server", params={"q": "heist night in the city"}).json()
    assert len(hits) == 1


def test_a_slow_server_is_not_waited_for(client, jf, monkeypatch):
    monkeypatch.setattr(semantic, "SEMANTIC_TIMEOUT", 0.05)
    jf["found"] = [item(1)]
    jf["delay"] = 0.5
    r = client.get("/api/search/server", params={"q": "a slow heist movie"})
    assert r.status_code == 200 and r.json() == []


def test_jellyfin_down_gives_nothing(client, jf):
    jf["down"] = True
    r = client.get("/api/search/server", params={"q": "cozy british mystery"})
    assert r.status_code == 200 and r.json() == []


def test_server_search_needs_sign_in(db, jf):
    assert TestClient(app, base_url="https://testserver").get("/api/search/server?q=ab").status_code == 401


# Picked for you


def played(n: int, **extra) -> dict:
    return item(n, **extra)


def test_picked_skips_watched_and_started_titles(client, jf):
    jf["recs"] = {"Movie": ["i1", "i2", "i3"], "Series": ["i4", "i5", "i6"]}
    jf["items"] = {
        "i1": item(1),
        "i2": item(2, UserData={"Played": True}),  # watched movie
        "i3": item(3, UserData={"Played": False, "PlaybackPositionTicks": 5}),  # stopped part-way
        "i4": item(4, "Series", UserData={"UnplayedItemCount": 10}, RecursiveItemCount=10),  # untouched
        "i5": item(5, "Series", UserData={"UnplayedItemCount": 9}, RecursiveItemCount=10),  # started
        "i6": item(6, "Series", UserData={"Played": True, "UnplayedItemCount": 0}, RecursiveItemCount=10),
    }
    hits = client.get("/api/picked").json()
    assert [h["title"] for h in hits] == ["Title 1", "Title 4"]
    assert all(h["state"] == "play" and h["play_url"] for h in hits)


def test_picked_follows_the_engine_order_alternating_kinds(client, jf):
    jf["recs"] = {"Movie": ["i1", "i2"], "Series": ["i3"]}
    jf["items"] = {"i1": item(1), "i2": item(2), "i3": item(3, "Series")}
    assert [h["title"] for h in client.get("/api/picked").json()] == ["Title 1", "Title 3", "Title 2"]


def test_picked_reads_the_plugin_rows_round_robin(client, jf):
    def row(base: str, *ids: str) -> dict:
        return {
            "baselineId": "b",
            "baselineName": base,
            "recommendationType": "SimilarToRecentlyPlayed",
            "items": [{"id": i, "name": i} for i in ids],
        }

    jf["rows"] = {"Movie": [row("Margin Call", "i1", "i2", "i3"), row("Heat", "i4", "i1", "i5")]}
    jf["items"] = {f"i{n}": item(n) for n in range(1, 6)}
    titles = [h["title"] for h in client.get("/api/picked").json()]
    assert titles == ["Title 1", "Title 4", "Title 2", "Title 3", "Title 5"]


def test_no_history_hides_the_row(client, jf):
    assert client.get("/api/picked").json() == []


def test_picked_is_kept_between_visits(client, jf):
    jf["recs"] = {"Movie": ["i1"]}
    jf["items"] = {"i1": item(1)}
    client.get("/api/picked")
    seen = len(jf["requests"])
    assert len(client.get("/api/picked").json()) == 1
    assert len(jf["requests"]) == seen


def test_picked_without_the_plugin_or_jellyfin_is_empty(client, jf):
    jf["down"] = True
    r = client.get("/api/picked")
    assert r.status_code == 200 and r.json() == []


# More like this (TV title page)


def test_similar_keeps_the_order_and_drops_placeholders(client, jf, monkeypatch):
    jf["items"] = {f"i{n}": item(n) for n in range(1, 5)}
    jf["items"]["i3"]["Path"] = "/data/media/coming-soon/x.mkv"

    async def similar_ids(self, user_id, item_id, limit):
        assert (user_id, item_id, limit) == (JF_USER, "i1", 24)
        return ["i4", "i3", "i2"]

    async def by_provider(self, user_id, tmdb_ids, tvdb_ids, max_age=0):
        assert tmdb_ids == [101] and tvdb_ids == []
        return [item(1)]

    monkeypatch.setattr(JellyfinClient, "similar_ids", similar_ids)
    monkeypatch.setattr(JellyfinClient, "items_by_provider_ids", by_provider)
    hits = client.get("/api/similar/movie/101").json()
    assert [h["title"] for h in hits] == ["Title 4", "Title 2"]
    assert all(h["state"] == "play" and h["play_url"] for h in hits)


def test_similar_for_a_title_not_on_the_server_is_empty(client, jf, monkeypatch):
    async def by_provider(self, user_id, tmdb_ids, tvdb_ids, max_age=0):
        return []

    monkeypatch.setattr(JellyfinClient, "items_by_provider_ids", by_provider)
    assert client.get("/api/similar/series/555").json() == []


@pytest.mark.parametrize(
    "body",
    [
        {"Items": [{"Id": "i2"}, {"Id": "i1"}, {"Id": "i2"}], "TotalRecordCount": 3},  # standard Jellyfin
        {"items": [{"id": "i2"}, {"id": "i1"}]},  # lower-case, like the plugin's rows
        [{"Id": "i2"}, "i1"],  # a flat list
    ],
)
def test_similar_ids_reads_each_shape(body):
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/Items/i1/Similar"
        assert request.url.params["userId"] == JF_USER and request.url.params["limit"] == "12"
        return httpx.Response(200, json=body)

    async def run():
        async with JellyfinClient("http://jf.test", "k", transport=httpx.MockTransport(handle)) as c:
            return await c.similar_ids(JF_USER, "i1", 12)

    assert asyncio.run(run()) == ["i2"]  # the item itself and repeats are dropped


def test_similar_when_jellyfin_is_down_is_empty(client, jf):
    jf["down"] = True
    assert client.get("/api/similar/movie/101").json() == []
