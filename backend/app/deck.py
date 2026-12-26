"""The Deck: what was added to the server and by whom, gold anchors, and the leaderboard.

Only additions, never watch activity. A card is one title that became playable in Jellyfin:
- a guest title: the request owner, read from the ledger (`requests.listed_at` is when Jellyfin first
  listed it). A title later promoted to the main library keeps that adder (the ledger row stays, as
  "promoted"); one its owner removed leaves the feed;
- a main-library title: the Seerr requester (read only, remembered in `deck_adders`, first answer wins),
  or nobody ("New on the server"), whose anchors count for no one. With GL_DECK_DEFAULT_ADDER set to a
  Spyglass user's Jellyfin id, such a title is credited to that user instead (the server owner), except one
  a guest requested and then removed.

A title is a movie by TMDB id or a show by TVDB id. One gold anchor per user per title, your own titles
included. The leaderboard ranks titles, not people. Counts are public, who anchored is not. A user who turned
off "Show my name on the Deck" (`users.deck_hidden`) has everything they added left out of the feed and the
leaderboard; anchors they gave still count, as counts only.

The Jellyfin and Seerr reads happen only when someone opens the Deck; Seerr's answer is kept for a few
minutes. Nothing here adds, searches for or changes anything.
"""

import logging
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app import db
from app.config import normalise_id, settings
from app.images import jellyfin_image
from app.integrations.jellyfin import JellyfinClient, JellyfinError
from app.integrations.seerr import SeerrClient, SeerrError
from app.library_access import guest_roots
from app.recent import _hit, _in_guest_root, main_library_ids
from app.search import app_link, jellyfin_index, play_link

log = logging.getLogger(__name__)

WINDOW_DAYS = 30
MAX_CARDS = 60
LEADERBOARD_SIZE = 20
SEERR_CACHE_SECONDS = 300.0
Key = tuple[str, int]  # ("movie", tmdb id) or ("series", tvdb id)
_seerr_read_at: float | None = None


@dataclass
class Card:
    kind: str
    ext_id: int
    title: str
    year: int
    added_at: str
    adder_id: int | None
    source: str  # "guest" or "main"
    item_id: str | None = None  # Jellyfin item, when the viewer can see it


def _when(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _cutoff() -> datetime:
    return datetime.now(UTC) - timedelta(days=WINDOW_DAYS)


def guest_titles(conn: sqlite3.Connection) -> dict[Key, Card]:
    """Guest titles Jellyfin lists (or that were promoted after it did): the earliest listed request
    of each title names the adder. Removed, failed and still-downloading titles are not here."""
    rows = conn.execute(
        """
        SELECT * FROM requests
        WHERE main = 0 AND listed_at IS NOT NULL AND state IN ('ready', 'promoted')
        ORDER BY listed_at, id
        """
    ).fetchall()
    cards: dict[Key, Card] = {}
    for row in rows:
        key: Key = ("movie", row["tmdb_id"]) if row["media_type"] == "movie" else ("series", row["tvdb_id"])
        if key not in cards:
            kind, ext = key
            cards[key] = Card(kind, ext, row["title"], 0, row["listed_at"], row["user_id"], "guest")
    return cards


def adders(conn: sqlite3.Connection) -> dict[Key, int]:
    """Who added each title we know an adder for: the guest ledger first, then Seerr's answers."""
    known: dict[Key, int] = {
        (r["kind"], r["ext_id"]): r["user_id"] for r in conn.execute("SELECT * FROM deck_adders")
    }
    known.update({key: card.adder_id for key, card in guest_titles(conn).items()})
    return known


def default_adder(conn: sqlite3.Connection) -> int | None:
    """The GL_DECK_DEFAULT_ADDER user, if set and known to Spyglass."""
    wanted = normalise_id(settings.deck_default_adder)
    if not wanted:
        return None
    for r in db.all_users(conn):
        if normalise_id(r["jellyfin_id"]) == wanted:
            return r["id"]
    log.warning("GL_DECK_DEFAULT_ADDER matches no Spyglass user; ignored")
    return None


def adder_lookup(conn: sqlite3.Connection) -> Callable[[Key], int | None]:
    """Who is credited for a title: its known adder, else the default adder. A title whose guest
    removed it gets no default, so the anchors it collected do not move to someone else."""
    known, fallback = adders(conn), default_adder(conn)
    removed: set[Key] = set()
    if fallback is not None:
        rows = conn.execute("SELECT * FROM requests WHERE main = 0 AND state = 'removed'")
        removed = {
            ("movie", r["tmdb_id"]) if r["media_type"] == "movie" else ("series", r["tvdb_id"]) for r in rows
        }
    return lambda key: known.get(key, None if key in removed else fallback)


def hidden_users(conn: sqlite3.Connection) -> set[int]:
    return {r["id"] for r in conn.execute("SELECT id FROM users WHERE deck_hidden = 1")}


def added_by(conn: sqlite3.Connection, key: Key) -> str | None:
    """The name of who is credited for a title on the server, as the cards show it: None when nobody is,
    or they turned "Show my name on the Deck" off."""
    adder = adder_lookup(conn)(key)
    if adder is None or adder in hidden_users(conn):
        return None
    user = db.get_user(conn, adder)
    return user["name"] if user else None


def show_name(conn: sqlite3.Connection, user_id: int) -> bool:
    row = db.get_user(conn, user_id)
    return not (row and row["deck_hidden"])


def set_show_name(conn: sqlite3.Connection, user_id: int, show: bool) -> None:
    conn.execute("UPDATE users SET deck_hidden = ? WHERE id = ?", (0 if show else 1, user_id))
    conn.commit()


def anchor_counts(conn: sqlite3.Connection) -> dict[Key, int]:
    rows = conn.execute("SELECT kind, ext_id, COUNT(*) AS n FROM deck_anchors GROUP BY kind, ext_id")
    return {(r["kind"], r["ext_id"]): r["n"] for r in rows}


def my_anchors(conn: sqlite3.Connection, user_id: int) -> set[Key]:
    rows = conn.execute("SELECT kind, ext_id FROM deck_anchors WHERE user_id = ?", (user_id,))
    return {(r["kind"], r["ext_id"]) for r in rows}


def set_anchor(conn: sqlite3.Connection, user_id: int, key: Key, on: bool) -> None:
    """Give or take back this user's one anchor on a title."""
    if on:
        conn.execute(
            "INSERT OR IGNORE INTO deck_anchors (user_id, kind, ext_id, created_at) VALUES (?, ?, ?, ?)",
            (user_id, key[0], key[1], db.utcnow()),
        )
    else:
        conn.execute(
            "DELETE FROM deck_anchors WHERE user_id = ? AND kind = ? AND ext_id = ?", (user_id, *key)
        )
    conn.commit()


def anchor_states(conn: sqlite3.Connection, user_id: int, keys: list[Key]) -> dict[Key, dict]:
    """The anchor state of each title, from one read of the adders, counts and the user's anchors."""
    owner_of, counts, mine = adder_lookup(conn), anchor_counts(conn), my_anchors(conn, user_id)
    return {
        key: {"anchors": counts.get(key, 0), "anchored": key in mine, "own": owner_of(key) == user_id}
        for key in keys
    }


def anchor_state(conn: sqlite3.Connection, user_id: int, key: Key) -> dict:
    return anchor_states(conn, user_id, [key])[key]


def period_start(period: str, now: datetime | None = None) -> datetime:
    """Start (UTC) of the current calendar week (Monday) or month, in the GL_TIMEZONE time zone."""
    local = (now or datetime.now(UTC)).astimezone(ZoneInfo(settings.timezone))
    if period == "week":
        local = local - timedelta(days=local.weekday())
    elif period == "month":
        local = local.replace(day=1)
    else:
        raise ValueError(period)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def period_counts(conn: sqlite3.Connection, key: Key, now: datetime | None = None) -> dict[str, int]:
    """The anchors one title got this week and this month, whether or not it is in the top of the board."""
    since = [period_start(p, now).isoformat(timespec="seconds") for p in ("week", "month")]
    row = conn.execute(
        """
        SELECT COALESCE(SUM(created_at >= ?), 0) AS week, COALESCE(SUM(created_at >= ?), 0) AS month
        FROM deck_anchors WHERE kind = ? AND ext_id = ?
        """,
        (*since, *key),
    ).fetchone()
    return {"week": row["week"], "month": row["month"]}


async def leaderboard(
    conn: sqlite3.Connection,
    user,
    jellyfin: JellyfinClient,
    seerr: SeerrClient | None,
    public_url: str,
    period: str,
    now: datetime | None = None,
) -> list[dict]:
    """Titles ranked by gold anchors given this calendar week (from Monday) or month, in GL_TIMEZONE;
    ties go to more all-time anchors, then the most recent anchor. Any title the viewer's Jellyfin lists
    can rank, however long ago it was added. Titles from hidden adders are left out.

    Raises JellyfinError (or ValueError and the like on a bad answer) when the library cannot be read."""
    since = period_start(period, now).isoformat(timespec="seconds")
    ranked = conn.execute(
        """
        SELECT kind, ext_id, SUM(created_at >= ?) AS n FROM deck_anchors
        GROUP BY kind, ext_id HAVING n > 0
        ORDER BY n DESC, COUNT(*) DESC, MAX(created_at) DESC, kind, ext_id
        """,
        (since,),
    ).fetchall()
    if not ranked:
        return []
    found = await jellyfin.items_by_provider_ids(
        user.jellyfin_id,
        tmdb_ids=[r["ext_id"] for r in ranked if r["kind"] == "movie"],
        tvdb_ids=[r["ext_id"] for r in ranked if r["kind"] == "series"],
    )
    movies, series = jellyfin_index(found)  # without Coming Soon placeholders
    items = {i.get("Id"): i for i in found}
    await read_seerr(conn, seerr)
    owner_of, hidden = adder_lookup(conn), hidden_users(conn)
    mine = my_anchors(conn, user.id)
    names = {r["id"]: r["name"] for r in db.all_users(conn)}
    server_id = await jellyfin.server_id()
    out: list[dict] = []
    for r in ranked:
        key: Key = (r["kind"], r["ext_id"])
        item_id = (movies if r["kind"] == "movie" else series).get(r["ext_id"])
        adder = owner_of(key)
        if not item_id or adder in hidden:
            continue
        item = items.get(item_id, {})
        year = item.get("ProductionYear")
        out.append(
            {
                "kind": r["kind"],
                "id": r["ext_id"],
                "title": str(item.get("Name") or ""),
                "year": year if isinstance(year, int) else 0,
                "poster": jellyfin_image(item_id, "poster"),
                "anchors": r["n"],
                "anchored": key in mine,
                "added_by": names.get(adder) if adder is not None else None,
                "play_url": play_link(public_url, item_id),
                "app_url": app_link(server_id, user.jellyfin_id, item_id),
            }
        )
        if len(out) == LEADERBOARD_SIZE:
            break
    return out


def _remember_seerr_adders(conn: sqlite3.Connection, answers: list[dict]) -> None:
    by_jf = {normalise_id(r["jellyfin_id"]): r["id"] for r in db.all_users(conn)}
    now = db.utcnow()
    for a in answers:
        uid = by_jf.get(normalise_id(a["jellyfin_id"]))
        if uid is not None:
            conn.execute(
                "INSERT OR IGNORE INTO deck_adders (kind, ext_id, user_id, added_at) VALUES (?, ?, ?, ?)",
                (a["kind"], a["ext_id"], uid, now),
            )
    conn.commit()


async def read_seerr(conn: sqlite3.Connection, seerr: SeerrClient | None) -> None:
    """Remember Seerr's requesters (at most every few minutes). A Seerr that is down changes nothing."""
    global _seerr_read_at
    if seerr is None or not seerr.configured:
        return
    now = time.monotonic()
    if _seerr_read_at is not None and now - _seerr_read_at < SEERR_CACHE_SECONDS:
        return
    _seerr_read_at = now
    try:
        _remember_seerr_adders(conn, await seerr.available_requests())
    except SeerrError as exc:
        log.warning("Seerr requesters could not be read: %s", exc)


async def _main_titles(conn: sqlite3.Connection, user, jellyfin: JellyfinClient, public_url: str):
    """Main-library titles added in the window, as (card, jellyfin item id, poster, play, app) tuples."""
    roots = guest_roots()
    libraries = main_library_ids(await jellyfin.virtual_folders(), roots)
    items: list[dict] = []
    for library_id in libraries:
        items += await jellyfin.newest_in_library(user.jellyfin_id, library_id, MAX_CARDS)
    server_id = await jellyfin.server_id() if items else None
    cutoff = _cutoff()
    out = []
    for item in items:
        when = _when(str(item.get("DateCreated") or ""))
        if when is None or when < cutoff or _in_guest_root(item, roots):
            continue
        hit = _hit(item, public_url, server_id, user.jellyfin_id)
        if hit is None:
            continue
        kind = hit.kind
        ext = hit.tmdb_id if kind == "movie" else hit.tvdb_id
        card = Card(
            kind, ext, hit.title, hit.year, when.isoformat(timespec="seconds"), None, "main", item["Id"]
        )
        out.append((card, hit))
    return out


async def feed(
    conn: sqlite3.Connection,
    user,
    jellyfin: JellyfinClient,
    seerr: SeerrClient | None,
    public_url: str,
) -> list[dict]:
    """The cards, newest first, as the viewer sees them."""
    hidden = hidden_users(conn)
    cutoff = _cutoff()
    cards: dict[Key, Card] = {
        key: c
        for key, c in guest_titles(conn).items()
        if (w := _when(c.added_at)) is not None and w >= cutoff
    }
    links: dict[Key, tuple[str | None, str | None, str | None]] = {}  # poster, play, app
    server_id: str | None = None
    try:
        mains = await _main_titles(conn, user, jellyfin, public_url)
        if mains:
            await read_seerr(conn, seerr)
        owner_of = adder_lookup(conn)
        for card, hit in mains:
            key = (card.kind, card.ext_id)
            if key in cards:
                continue  # a promoted guest title keeps its guest card and adder
            card.adder_id = owner_of(key)
            cards[key] = card
            links[key] = (hit.poster, hit.play_url, hit.app_url)
        # Guest cards: poster, year and play link from the viewer's own library listing.
        wanted = [c for k, c in cards.items() if k not in links]
        if wanted:
            found = await jellyfin.items_by_provider_ids(
                user.jellyfin_id,
                tmdb_ids=[c.ext_id for c in wanted if c.kind == "movie"],
                tvdb_ids=[c.ext_id for c in wanted if c.kind == "series"],
            )
            movies, series = jellyfin_index(found)
            years = {i.get("Id"): i.get("ProductionYear") for i in found}
            for c in wanted:
                item_id = (movies if c.kind == "movie" else series).get(c.ext_id)
                if not item_id:
                    continue
                if server_id is None:
                    server_id = await jellyfin.server_id() or ""
                if isinstance(years.get(item_id), int):
                    c.year = years[item_id]
                links[(c.kind, c.ext_id)] = (
                    jellyfin_image(item_id, "poster"),
                    play_link(public_url, item_id),
                    app_link(server_id, user.jellyfin_id, item_id),
                )
    except (JellyfinError, ValueError, TypeError, AttributeError) as exc:
        log.warning("The Deck could not read Jellyfin: %s", type(exc).__name__)
    counts = anchor_counts(conn)
    mine = my_anchors(conn, user.id)
    names = {r["id"]: r["name"] for r in db.all_users(conn)}
    out = []
    for key, c in sorted(cards.items(), key=lambda kv: kv[1].added_at, reverse=True):
        if c.adder_id in hidden:
            continue
        poster, play, app = links.get(key, (None, None, None))
        out.append(
            {
                "kind": c.kind,
                "id": c.ext_id,
                "title": c.title,
                "year": c.year,
                "poster": poster,
                "added_at": c.added_at,
                "added_by": names.get(c.adder_id) if c.adder_id is not None else None,
                "own": c.adder_id == user.id,
                "anchors": counts.get(key, 0),
                "anchored": key in mine,
                "play_url": play,
                "app_url": app,
            }
        )
        if len(out) == MAX_CARDS:
            break
    return out
