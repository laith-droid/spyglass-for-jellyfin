"""/api/img: images served from Spyglass's own origin, from allowed sources only."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.api import img as img_mod
from app.api.auth import get_jellyfin
from app.api.img import get_fetcher
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.images import remote_image
from app.integrations.jellyfin import JellyfinClient
from app.main import app

JPEG = b"\xff\xd8\xff-fake-image"


@pytest.fixture
def seen():
    return {"jf": [], "remote": []}


@pytest.fixture
def client(db, seen, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    img_mod._cache.clear()
    monkeypatch.setattr(img_mod, "_cache_bytes", 0)

    def jf_handle(request: httpx.Request) -> httpx.Response:
        seen["jf"].append(request.url)
        if request.url.path == "/Items/gone/Images/Primary":
            return httpx.Response(404)
        return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})

    def remote_handle(request: httpx.Request) -> httpx.Response:
        seen["remote"].append(str(request.url))
        if request.url.path.endswith("missing.jpg"):
            return httpx.Response(404)
        if request.url.path.endswith("html.jpg"):
            return httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"})
        return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})

    async def jf_override():
        async with JellyfinClient("http://jf.test", "k", transport=httpx.MockTransport(jf_handle)) as c:
            yield c

    async def fetcher_override():
        return httpx.AsyncClient(transport=httpx.MockTransport(remote_handle))

    app.dependency_overrides[get_jellyfin] = jf_override
    app.dependency_overrides[get_fetcher] = fetcher_override
    c = TestClient(app, base_url="https://testserver")
    user = dbmod.upsert_user(db, "a0000000000000000000000000000001", "ana", "guest")
    c.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    yield c
    app.dependency_overrides.clear()


def test_signed_in_users_only(client):
    client.cookies.clear()
    assert client.get("/api/img/tmdb/poster/p.jpg").status_code == 401


def test_own_profile_picture_needs_a_session_and_is_the_signed_in_account(client, seen):
    r = client.get("/api/img/me?u=someone-else")  # the query only keeps browser caches apart
    assert r.status_code == 200 and r.content == JPEG
    assert seen["jf"][0].path.startswith("/")
    assert "a0000000000000000000000000000001" in str(seen["jf"][0])
    assert "someone-else" not in str(seen["jf"][0])
    client.cookies.clear()
    assert client.get("/api/img/me").status_code == 401


def test_jellyfin_image_is_scaled_by_kind_and_cached(client, seen):
    r = client.get("/api/img/jf/abc123/poster")
    assert r.status_code == 200 and r.content == JPEG
    assert r.headers["content-type"] == "image/jpeg"
    assert "max-age=" in r.headers["cache-control"]
    assert dict(seen["jf"][0].params) == {"maxWidth": "342"}
    client.get("/api/img/jf/abc123/thumb")
    assert dict(seen["jf"][1].params) == {"maxWidth": "120"}
    client.get("/api/img/jf/abc123/poster")  # served from the small cache
    assert len(seen["jf"]) == 2


def test_cache_stays_within_its_byte_budget(monkeypatch):
    monkeypatch.setattr(img_mod, "_cache", img_mod.OrderedDict())
    monkeypatch.setattr(img_mod, "_cache_bytes", 0)
    monkeypatch.setattr(img_mod, "CACHE_BUDGET", 1000)
    monkeypatch.setattr(img_mod, "CACHE_MAX_BODY", 400)
    for i in range(10):
        img_mod._remember(f"k{i}", b"x" * 300, "image/jpeg")
    assert img_mod._cache_bytes <= 1000
    assert img_mod._cache_bytes == sum(len(b) for b, _ in img_mod._cache.values())
    assert "k9" in img_mod._cache and "k0" not in img_mod._cache
    # Too big to keep: still served, never stored.
    r = img_mod._remember("big", b"x" * 401, "image/jpeg")
    assert r.status_code == 200 and "big" not in img_mod._cache


def test_jellyfin_image_refuses_odd_ids_and_missing_images(client, seen):
    assert client.get("/api/img/jf/gone/poster").status_code == 404
    assert client.get("/api/img/jf/abc/huge").status_code == 422
    assert client.get("/api/img/jf/..%2Fx/poster").status_code in (404, 422)
    assert client.get("/api/img/jf/a b/poster").status_code in (404, 422)


def test_tmdb_sizes_are_mapped_and_never_original(client, seen):
    assert client.get("/api/img/tmdb/poster/p.jpg").status_code == 200
    assert client.get("/api/img/tmdb/backdrop/b.jpg").status_code == 200
    assert seen["remote"] == [
        "https://image.tmdb.org/t/p/w342/p.jpg",
        "https://image.tmdb.org/t/p/w1280/b.jpg",
    ]
    r = client.get("/api/img/tmdb/poster/p.jpg")
    assert "max-age=" in r.headers["cache-control"]


def test_tvdb_path_is_fetched_from_the_tvdb_host_only(client, seen):
    r = client.get("/api/img/tvdb/poster/banners/v4/series/1/posters/a.jpg")
    assert r.status_code == 200
    assert seen["remote"] == ["https://artworks.thetvdb.com/banners/v4/series/1/posters/a.jpg"]


@pytest.mark.parametrize(
    "path",
    [
        "/api/img/tmdb/poster/http://evil.example/x.jpg",
        "/api/img/tmdb/poster/..%2F..%2Fx.jpg",
        "/api/img/tmdb/poster/p.svg",
        "/api/img/tmdb/original/p.jpg",
        "/api/img/tvdb/poster/..%2Fsecret",
        "/api/img/tvdb/poster/banners/../../x.jpg",
        "/api/img/tvdb/poster/%2F%2Fevil.example/x.jpg",
        "/api/img/tvdb/poster/https://evil.example/x.jpg",
        "/api/img/other/poster/x.jpg",
    ],
)
def test_foreign_hosts_and_full_urls_are_refused(client, seen, path):
    assert client.get(path).status_code in (404, 422)
    assert seen["remote"] == []


def test_failures_are_404(client):
    assert client.get("/api/img/tmdb/poster/missing.jpg").status_code == 404
    assert client.get("/api/img/tmdb/poster/html.jpg").status_code == 404


def test_remote_image_maps_only_allowed_https_sources():
    assert remote_image("https://image.tmdb.org/t/p/original/p.jpg", "poster") == "/api/img/tmdb/poster/p.jpg"
    assert (
        remote_image("https://image.tmdb.org/t/p/original/f.jpg", "backdrop")
        == "/api/img/tmdb/backdrop/f.jpg"
    )
    assert (
        remote_image("https://artworks.thetvdb.com/banners/posters/1-1.jpg", "poster")
        == "/api/img/tvdb/poster/banners/posters/1-1.jpg"
    )
    assert remote_image("http://image.tmdb.org/t/p/original/p.jpg", "poster") is None
    assert remote_image("https://evil.example/t/p/original/p.jpg", "poster") is None
    assert remote_image("https://artworks.thetvdb.com/../x.jpg", "poster") is None
    assert remote_image(None, "poster") is None
