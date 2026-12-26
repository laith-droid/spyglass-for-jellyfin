"""The Deck: who added what, gold anchors, the leaderboard and the opt-out."""

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import deck
from app.api.auth import get_jellyfin
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.jellyfin import JellyfinClient
from app.integrations.seerr import SeerrClient, get_seerr
from app.main import app

PUBLIC = "https://media.example"
MAIN_MOVIES, MAIN_TV, GUEST_MOVIES = "1" * 32, "2" * 32, "3" * 32
FOLDERS = [
    {"Name": "Movies", "ItemId": MAIN_MOVIES, "CollectionType": "movies", "Locations": ["/data/movies"]},
    {"Name": "TV Shows", "ItemId": MAIN_TV, "CollectionType": "tvshows", "Locations": ["/data/tv"]},
    {
        "Name": "Guest Movies",
        "ItemId": GUEST_MOVIES,
        "CollectionType": "movies",
        "Locations": ["/data/guest/m"],
    },
]


def ago(days: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")


def users(db):
    return {
        name: dbmod.upsert_user(db, f"{n:032x}", name, "guest")
        for n, name in enumerate(["ana", "ben", "cy"], start=1)
    }


def guest_title(db, user, media_type="movie", ext=500, title="Guest Film", days=1, state="ready"):
    rid = dbmod.record_request(
        db,
        user_id=user["id"],
        media_type=media_type,
        title=title,
        estimate_bytes=1,
        state=state,
        tmdb_id=ext if media_type == "movie" else None,
        tvdb_id=ext if media_type == "season" else None,
        season_number=1 if media_type == "season" else None,
    )
    db.execute("UPDATE requests SET listed_at = ? WHERE id = ?", (ago(days), rid))
    db.commit()
    return rid


def main_item(n, library=MAIN_MOVIES, days=2, **extra):
    return {
        "Id": f"m{n}",
        "Name": f"Main {n}",
        "Type": "Movie",
        "ProviderIds": {"Tmdb": str(7000 + n)},
        "DateCreated": ago(days),
        "ProductionYear": 2019,
        "ImageTags": {"Primary": "t"},
        "Path": f"/data/movies/{n}.mkv",
        "_library": library,
        **extra,
    }


def lib_item(n, kind="Movie", **extra):
    """A title as the viewer's library listing has it, with TMDB (movie) or TVDB (show) id `n`."""
    return {
        "Id": f"g{n}",
        "Name": f"Title {n}",
        "Type": kind,
        "ProviderIds": {"Tmdb" if kind == "Movie" else "Tvdb": str(n)},
        "ProductionYear": 2001,
        **extra,
    }


def anchor(db, user, ext, when):
    db.execute(
        "INSERT INTO deck_anchors (user_id, kind, ext_id, created_at) VALUES (?, 'movie', ?, ?)",
        (user["id"], ext, when.isoformat(timespec="seconds")),
    )
    db.commit()


def board(client, period="week"):
    r = client.get(f"/api/deck/leaderboard?period={period}")
    assert r.status_code == 200
    return r.json()


@pytest.fixture
def jf():
    state = {"items": [], "library": [], "seerr": [], "seerr_down": False, "jellyfin_down": False}

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if state["jellyfin_down"]:
            return httpx.Response(500)
        if path == "/Library/VirtualFolders":
            return httpx.Response(200, json=FOLDERS)
        if path == "/System/Info/Public":
            return httpx.Response(200, json={"Id": "srv"})
        if path == "/Items":
            p = request.url.params
            if "parentId" in p:
                found = [i for i in state["items"] if i["_library"] == p["parentId"]]
                return httpx.Response(200, json={"Items": found})
            return httpx.Response(
                200, json={"Items": state["library"], "TotalRecordCount": len(state["library"])}
            )
        return httpx.Response(404)

    def seerr_handle(request: httpx.Request) -> httpx.Response:
        if state["seerr_down"]:
            return httpx.Response(500)
        assert request.url.path == "/api/v1/request" and request.method == "GET"
        return httpx.Response(200, json={"results": state["seerr"]})

    async def jf_override():
        async with JellyfinClient("http://jf.test", "k", transport=httpx.MockTransport(handle)) as c:
            yield c

    async def seerr_override():
        c = SeerrClient("http://seerr.test", "k", transport=httpx.MockTransport(seerr_handle))
        try:
            yield c
        finally:
            await c.aclose()

    app.dependency_overrides[get_jellyfin] = jf_override
    app.dependency_overrides[get_seerr] = seerr_override
    yield state
    app.dependency_overrides.clear()


@pytest.fixture
def people(db, jf, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "jellyfin_public_url", PUBLIC)
    monkeypatch.setattr(settings, "radarr_guest_root_folder", "/data/guest/m")
    monkeypatch.setattr(settings, "sonarr_guest_root_folder", "/data/guest/t")
    monkeypatch.setattr(deck, "_seerr_read_at", None)
    return users(db)


def client_for(user):
    c = TestClient(app, base_url="https://testserver")
    c.cookies.set(SESSION_COOKIE, make_session(user["id"]))
    return c


def cards(client):
    r = client.get("/api/deck")
    assert r.status_code == 200
    return r.json()


def seerr_request(tmdb, jellyfin_id):
    return {
        "type": "movie",
        "media": {"tmdbId": tmdb, "mediaType": "movie"},
        "requestedBy": {"jellyfinUserId": jellyfin_id},
    }


def test_guest_title_names_its_request_owner(db, people, jf):
    guest_title(db, people["ben"], ext=500, title="Guest Film")
    jf["library"] = [{"Id": "g1", "Type": "Movie", "ProviderIds": {"Tmdb": "500"}, "ProductionYear": 2001}]
    [card] = cards(client_for(people["ana"]))
    assert card["title"] == "Guest Film" and card["year"] == 2001
    assert card["added_by"] == "ben" and card["own"] is False
    assert card["play_url"] == f"{PUBLIC}/web/#/details?id=g1"
    assert card["poster"] == "/api/img/jf/g1/poster"


def test_unlisted_failed_and_removed_titles_are_not_on_the_deck(db, people):
    rid = guest_title(db, people["ben"], ext=1, state="removed")
    guest_title(db, people["ben"], ext=2, state="failed")
    db.execute("UPDATE requests SET listed_at = NULL WHERE id = ?", (guest_title(db, people["ben"], ext=3),))
    db.commit()
    assert rid and cards(client_for(people["ana"])) == []


def test_removing_a_guest_title_takes_it_off_the_feed(db, people):
    rid = guest_title(db, people["ben"], ext=1)
    c = client_for(people["ana"])
    assert len(cards(c)) == 1
    db.execute("UPDATE requests SET state = 'removed' WHERE id = ?", (rid,))
    db.commit()
    assert cards(c) == []


def test_only_the_last_30_days_are_shown(db, people):
    guest_title(db, people["ben"], ext=1, days=29)
    guest_title(db, people["ben"], ext=2, days=45)
    assert [c["id"] for c in cards(client_for(people["ana"]))] == [1]


def test_a_promoted_guest_title_keeps_its_adder_in_the_main_library(db, people, jf, monkeypatch):
    guest_title(db, people["ben"], ext=7001, title="Moved", state="promoted", days=3)
    jf["items"] = [main_item(1)]  # the same title now sits in the main library
    jf["seerr"] = [seerr_request(7001, people["cy"]["jellyfin_id"])]
    out = cards(client_for(people["ana"]))
    assert [(c["title"], c["added_by"]) for c in out] == [("Moved", "ben")]


def test_main_library_title_names_the_seerr_requester(db, people, jf):
    jf["items"] = [main_item(1)]
    jf["seerr"] = [seerr_request(7001, people["cy"]["jellyfin_id"].upper())]
    [card] = cards(client_for(people["ana"]))
    assert card["title"] == "Main 1" and card["added_by"] == "cy"
    assert card["play_url"] == f"{PUBLIC}/web/#/details?id=m1"


def test_title_added_outside_any_request_has_no_name(db, people, jf):
    jf["items"] = [main_item(1), main_item(2)]
    jf["seerr"] = [seerr_request(7002, "ffffffffffffffffffffffffffffffff")]  # nobody in Spyglass
    out = cards(client_for(people["ana"]))
    assert [c["added_by"] for c in out] == [None, None]
    # They rank like any title, with no name.
    jf["library"] = [lib_item(7001)]
    client_for(people["ben"]).put("/api/deck/anchor/movie/7001")
    [row] = board(client_for(people["ana"]))
    assert row["id"] == 7001 and row["added_by"] is None


def test_default_adder_is_credited_for_unrequested_titles(db, people, jf, monkeypatch):
    # Dashed and upper case: ids are compared normalised.
    cy_id = str(uuid.UUID(people["cy"]["jellyfin_id"])).upper()
    monkeypatch.setattr(settings, "deck_default_adder", cy_id)
    jf["items"] = [main_item(1)]
    jf["library"] = [lib_item(7001)]
    client_for(people["ana"]).put("/api/deck/anchor/movie/7001")
    cy = client_for(people["cy"])
    [card] = cards(cy)
    assert card["added_by"] == "cy" and card["own"] is True
    for period in ("week", "month"):
        assert [(r["added_by"], r["anchors"]) for r in board(cy, period)] == [("cy", 1)]
    states = cy.get("/api/deck/anchors", params={"ids": "movie:7001"}).json()
    assert states["movie:7001"]["own"] is True

    # The existing opt-out takes these titles off the feed and leaderboard.
    cy.put("/api/me/deck", json={"show_name": False})
    assert cards(cy) == []
    assert board(cy) == []


def test_seerr_and_guest_adders_beat_the_default(db, people, jf, monkeypatch):
    monkeypatch.setattr(settings, "deck_default_adder", people["cy"]["jellyfin_id"])
    jf["items"] = [main_item(1)]
    jf["seerr"] = [seerr_request(7001, people["ben"]["jellyfin_id"])]
    guest_title(db, people["ana"], ext=500)
    jf["library"] = [lib_item(7001)]
    ana = client_for(people["ana"])
    assert sorted(c["added_by"] for c in cards(ana)) == ["ana", "ben"]
    ana.put("/api/deck/anchor/movie/7001")
    assert [r["added_by"] for r in board(ana)] == ["ben"]


def test_a_removed_guest_title_is_not_passed_to_the_default_adder(db, people, jf, monkeypatch):
    monkeypatch.setattr(settings, "deck_default_adder", people["cy"]["jellyfin_id"])
    rid = guest_title(db, people["ben"], ext=500)
    jf["library"] = [lib_item(500)]  # Jellyfin still lists it for a moment
    ana = client_for(people["ana"])
    ana.put("/api/deck/anchor/movie/500")
    db.execute("UPDATE requests SET state = 'removed' WHERE id = ?", (rid,))
    db.commit()
    assert [r["added_by"] for r in board(ana)] == [None]


def test_unknown_default_adder_is_ignored_with_a_warning(db, people, jf, monkeypatch, caplog):
    monkeypatch.setattr(settings, "deck_default_adder", "f" * 32)
    jf["items"] = [main_item(1)]
    assert [c["added_by"] for c in cards(client_for(people["ana"]))] == [None]
    assert "GL_DECK_DEFAULT_ADDER" in caplog.text


def test_seerr_down_leaves_main_titles_unnamed(db, people, jf):
    jf["items"] = [main_item(1)]
    jf["seerr_down"] = True
    assert [c["added_by"] for c in cards(client_for(people["ana"]))] == [None]


def test_old_main_titles_and_guest_library_items_are_left_out(db, people, jf):
    jf["items"] = [
        main_item(1, days=40),
        main_item(2, library=GUEST_MOVIES),
        main_item(3, Path="/data/guest/m/x.mkv"),
    ]
    assert cards(client_for(people["ana"])) == []


def test_your_own_title_can_be_anchored_and_counts_once(db, people, jf):
    guest_title(db, people["ben"], ext=500)
    jf["library"] = [lib_item(500)]
    ben = client_for(people["ben"])
    assert cards(ben)[0]["own"] is True
    for _ in range(2):  # again: still one
        r = ben.put("/api/deck/anchor/movie/500")
        assert r.status_code == 200
        assert r.json() == {"anchors": 1, "anchored": True, "own": True, "week": 1, "month": 1}
    assert [(r["added_by"], r["anchors"], r["anchored"]) for r in board(ben)] == [("ben", 1, True)]
    gone = {"anchors": 0, "anchored": False, "own": True, "week": 0, "month": 0}
    assert ben.delete("/api/deck/anchor/movie/500").json() == gone
    assert board(ben) == []


def test_one_anchor_per_user_and_it_toggles(db, people):
    guest_title(db, people["ben"], ext=500)
    ana = client_for(people["ana"])
    given = {"anchors": 1, "anchored": True, "own": False, "week": 1, "month": 1}
    assert ana.put("/api/deck/anchor/movie/500").json() == given
    assert ana.put("/api/deck/anchor/movie/500").json()["anchors"] == 1  # again: still one
    client_for(people["cy"]).put("/api/deck/anchor/movie/500")
    [card] = cards(ana)
    assert card["anchors"] == 2 and card["anchored"] is True
    left = {"anchors": 1, "anchored": False, "own": False, "week": 1, "month": 1}
    assert ana.delete("/api/deck/anchor/movie/500").json() == left
    assert ana.get("/api/deck/anchor/movie/500").json()["anchored"] is False


def test_leaderboard_ranks_titles_with_who_added_them(db, people, jf):
    guest_title(db, people["ben"], ext=1)
    guest_title(db, people["cy"], media_type="season", ext=2)
    jf["library"] = [lib_item(1), lib_item(2, kind="Series")]
    for who, key in [("ana", "series/2"), ("ben", "series/2"), ("cy", "movie/1")]:
        client_for(people[who]).put(f"/api/deck/anchor/{key}")
    first, second = board(client_for(people["ana"]))
    assert first == {
        "kind": "series",
        "id": 2,
        "title": "Title 2",
        "year": 2001,
        "poster": "/api/img/jf/g2/poster",
        "anchors": 2,
        "anchored": True,
        "added_by": "cy",
        "play_url": f"{PUBLIC}/web/#/details?id=g2",
        "app_url": f"swiftfin://srv/{people['ana']['jellyfin_id']}/item/g2",
    }
    assert (second["kind"], second["id"], second["added_by"], second["anchored"]) == (
        "movie",
        1,
        "ben",
        False,
    )


def test_ties_go_to_all_time_anchors_then_the_most_recent(db, people, jf):
    jf["library"] = [lib_item(n) for n in (1, 2, 3)]
    start = deck.period_start("week")
    early, late = (start + timedelta(seconds=s) for s in (1, 2))
    anchor(db, people["ana"], 1, early)
    anchor(db, people["ana"], 2, late)
    anchor(db, people["ana"], 3, early)
    anchor(db, people["ben"], 3, datetime(2020, 1, 1, tzinfo=UTC))  # counts for all time only
    out = board(client_for(people["ana"]))
    assert [(r["id"], r["anchors"]) for r in out] == [(3, 1), (2, 1), (1, 1)]


def test_a_title_older_than_the_feed_ranks_with_its_seerr_requester(db, people, jf):
    guest_title(db, people["ben"], ext=1, days=200)
    jf["library"] = [lib_item(1), lib_item(7001)]  # 7001: a main-library title, long off the feed
    jf["seerr"] = [seerr_request(7001, people["cy"]["jellyfin_id"])]
    ana = client_for(people["ana"])
    ana.put("/api/deck/anchor/movie/1")
    ana.put("/api/deck/anchor/movie/7001")
    assert sorted((r["id"], r["added_by"]) for r in board(ana)) == [(1, "ben"), (7001, "cy")]
    assert cards(ana) == []


def test_titles_no_longer_on_the_server_drop_out(db, people, jf):
    jf["library"] = [
        lib_item(1),
        lib_item(3, Path="/data/media/coming-soon/Three (2027)/Three (2027).mkv"),
    ]
    ana = client_for(people["ana"])
    for ext in (1, 2, 3):
        ana.put(f"/api/deck/anchor/movie/{ext}")
    assert [r["id"] for r in board(ana)] == [1]


def test_the_leaderboard_stops_at_twenty_titles_that_are_on_the_server(db, people, jf):
    jf["library"] = [lib_item(n) for n in range(2, 30)]  # 1 is gone and must not use up a place
    ana = client_for(people["ana"])
    for ext in range(1, 30):
        ana.put(f"/api/deck/anchor/movie/{ext}")
    out = board(ana)
    assert len(out) == 20 and 1 not in [r["id"] for r in out]


def test_a_title_that_falls_out_of_the_top_twenty_keeps_its_real_count(db, people, jf):
    jf["library"] = [lib_item(n) for n in range(1, 22)]
    ana, ben = client_for(people["ana"]), client_for(people["ben"])
    for ext in range(1, 22):
        ana.put(f"/api/deck/anchor/movie/{ext}")
        ben.put(f"/api/deck/anchor/movie/{ext}")
    shown = board(ana)[0]["id"]
    out = ana.delete(f"/api/deck/anchor/movie/{shown}").json()
    assert (out["week"], out["month"]) == (1, 1)
    assert shown not in [r["id"] for r in board(ana)]


def test_an_anchor_change_counts_the_week_and_month_apart_from_all_time(db, people):
    anchor(db, people["ben"], 1, datetime(2020, 1, 1, tzinfo=UTC))
    earlier = deck.period_start("week") - timedelta(days=1)  # last week, maybe still this month
    anchor(db, people["cy"], 1, earlier)
    out = client_for(people["ana"]).put("/api/deck/anchor/movie/1").json()
    in_month = earlier >= deck.period_start("month")
    assert (out["anchors"], out["week"], out["month"]) == (3, 1, 2 if in_month else 1)


def test_an_unreadable_library_is_an_error_not_an_empty_board(db, people, jf):
    ana = client_for(people["ana"])
    ana.put("/api/deck/anchor/movie/1")
    jf["jellyfin_down"] = True
    assert ana.get("/api/deck/leaderboard").status_code == 502


def test_period_starts_default_to_utc(monkeypatch):
    monkeypatch.setattr(deck.settings, "timezone", "UTC")
    now = datetime(2026, 12, 16, 3, 0, tzinfo=UTC)
    assert deck.period_start("week", now) == datetime(2026, 12, 14, 0, 0, tzinfo=UTC)
    assert deck.period_start("month", now) == datetime(2026, 12, 1, 0, 0, tzinfo=UTC)


def test_period_starts_are_monday_and_the_first_in_the_local_time_zone(monkeypatch):
    monkeypatch.setattr(deck.settings, "timezone", "Etc/GMT+5")  # fixed UTC-5
    # Wed 2026-12-16 03:00 UTC is still Tue 22:00 locally.
    now = datetime(2026, 12, 16, 3, 0, tzinfo=UTC)
    assert deck.period_start("week", now) == datetime(2026, 12, 14, 5, 0, tzinfo=UTC)
    assert deck.period_start("month", now) == datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
    # Mon 2026-12-14 02:00 UTC is still Sunday evening locally: the week began the Monday before.
    early = datetime(2026, 12, 14, 2, 0, tzinfo=UTC)
    assert deck.period_start("week", early) == datetime(2026, 12, 7, 5, 0, tzinfo=UTC)


def test_week_and_month_count_only_anchors_given_in_their_period(db, people, jf):
    guest_title(db, people["ben"], ext=1)
    jf["library"] = [lib_item(1)]
    for who in ("ana", "cy"):
        client_for(people[who]).put("/api/deck/anchor/movie/1")
    now = datetime.now(UTC)
    week_start = deck.period_start("week", now)
    month_start = deck.period_start("month", now)
    # cy's anchor: last week but (maybe) this month; ana's: this week.
    last_week = (week_start - timedelta(days=1)).isoformat(timespec="seconds")
    db.execute("UPDATE deck_anchors SET created_at = ? WHERE user_id = ?", (last_week, people["cy"]["id"]))
    db.commit()
    ana = client_for(people["ana"])
    assert board(ana)[0]["anchors"] == 1
    month = board(ana, "month")
    assert month[0]["anchors"] == (2 if week_start - timedelta(days=1) >= month_start else 1)
    # Before this month: only in neither.
    db.execute(
        "UPDATE deck_anchors SET created_at = ? WHERE user_id = ?",
        ("2020-01-01T00:00:00+00:00", people["cy"]["id"]),
    )
    db.commit()
    assert board(ana, "month")[0]["anchors"] == 1
    # The default is the week, and there is no all-time.
    assert ana.get("/api/deck/leaderboard").json() == ana.get("/api/deck/leaderboard?period=week").json()
    assert ana.get("/api/deck/leaderboard?period=all").status_code == 422


def test_opting_out_hides_cards_and_leaderboard_rows_but_anchors_given_still_count(db, people, jf):
    guest_title(db, people["ben"], ext=1)
    guest_title(db, people["cy"], ext=2)
    jf["library"] = [lib_item(1), lib_item(2)]
    client_for(people["ana"]).put("/api/deck/anchor/movie/1")
    client_for(people["ben"]).put("/api/deck/anchor/movie/2")  # ben's anchor given still counts for cy
    ben = client_for(people["ben"])
    assert ben.get("/api/me/deck").json() == {"show_name": True}
    assert ben.put("/api/me/deck", json={"show_name": False}).json() == {"show_name": False}
    ana = client_for(people["ana"])
    out = cards(ana)
    assert [(c["title"], c["added_by"], c["anchors"]) for c in out] == [("Guest Film", "cy", 1)]
    assert [(r["added_by"], r["anchors"]) for r in board(ana)] == [("cy", 1)]
    # Back on: everything returns.
    ben.put("/api/me/deck", json={"show_name": True})
    assert len(cards(ana)) == 2
    assert {r["added_by"] for r in board(ana)} == {"ben", "cy"}


def test_the_deck_needs_a_sign_in(db, people):
    c = TestClient(app, base_url="https://testserver")
    assert c.get("/api/deck").status_code == 401
    assert c.put("/api/deck/anchor/movie/1").status_code == 401
    assert c.get("/api/deck/anchors", params={"ids": "movie:1"}).status_code == 401


def test_anchor_states_are_read_in_one_batch(db, people):
    guest_title(db, people["ben"], ext=500)
    guest_title(db, people["ben"], media_type="season", ext=500)
    ana, ben = client_for(people["ana"]), client_for(people["ben"])
    assert ana.put("/api/deck/anchor/series/500").status_code == 200
    r = ana.get("/api/deck/anchors", params={"ids": "movie:500,series:500,movie:9,movie:500"})
    assert r.status_code == 200
    none = {"anchors": 0, "anchored": False, "own": False}
    assert r.json() == {
        "movie:500": none,
        "series:500": {"anchors": 1, "anchored": True, "own": False},
        "movie:9": none,
    }
    mine = ben.get("/api/deck/anchors", params={"ids": "series:500"}).json()
    assert mine == {"series:500": {"anchors": 1, "anchored": False, "own": True}}


@pytest.mark.parametrize(
    "ids",
    ["", "movie", "person:1", "movie:0", "movie:x", "movie:1,", ",".join(["movie:1"] * 501)],
)
def test_bad_or_oversized_anchor_batches_are_refused(db, people, ids):
    r = client_for(people["ana"]).get("/api/deck/anchors", params={"ids": ids})
    assert r.status_code == 422
