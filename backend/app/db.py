"""SQLite database: schema, migrations and (later) every query, in one module.

Only state the app owns lives here (budgets, request ledger, season ownership, recommendations,
tickets, announcements, audit log). Jellyfin and Radarr/Sonarr remain the source of truth for the
library. Times are stored as UTC ISO-8601 strings (see `utcnow()`).
"""

import re
import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

# Numbered migrations. Append new ones; never edit or reorder an applied one.
MIGRATIONS: list[str] = [
    # 1: initial schema
    """
    CREATE TABLE users (
        id            INTEGER PRIMARY KEY,
        jellyfin_id   TEXT NOT NULL UNIQUE,
        name          TEXT NOT NULL DEFAULT '',
        role          TEXT NOT NULL DEFAULT 'guest' CHECK (role IN ('guest', 'admin')),
        budget_bytes  INTEGER NOT NULL DEFAULT 0 CHECK (budget_bytes >= 0),
        created_at    TEXT NOT NULL
    );

    CREATE TABLE requests (
        id              INTEGER PRIMARY KEY,
        user_id         INTEGER NOT NULL REFERENCES users(id),
        media_type      TEXT NOT NULL CHECK (media_type IN ('movie', 'season')),
        tmdb_id         INTEGER,
        tvdb_id         INTEGER,
        season_number   INTEGER,
        title           TEXT NOT NULL DEFAULT '',
        estimate_bytes  INTEGER NOT NULL DEFAULT 0,
        state           TEXT NOT NULL DEFAULT 'pending',
        created_at      TEXT NOT NULL,
        updated_at      TEXT NOT NULL,
        CHECK ((media_type = 'movie' AND tmdb_id IS NOT NULL AND season_number IS NULL)
            OR (media_type = 'season' AND tvdb_id IS NOT NULL AND season_number IS NOT NULL))
    );
    CREATE INDEX requests_user ON requests(user_id);

    -- One owner per movie or per series season; first requester wins.
    CREATE TABLE ownership (
        id             INTEGER PRIMARY KEY,
        user_id        INTEGER NOT NULL REFERENCES users(id),
        media_type     TEXT NOT NULL CHECK (media_type IN ('movie', 'season')),
        tmdb_id        INTEGER,
        tvdb_id        INTEGER,
        season_number  INTEGER,
        request_id     INTEGER REFERENCES requests(id),
        created_at     TEXT NOT NULL,
        CHECK ((media_type = 'movie' AND tmdb_id IS NOT NULL AND season_number IS NULL)
            OR (media_type = 'season' AND tvdb_id IS NOT NULL AND season_number IS NOT NULL))
    );
    CREATE UNIQUE INDEX ownership_movie ON ownership(tmdb_id) WHERE media_type = 'movie';
    CREATE UNIQUE INDEX ownership_season ON ownership(tvdb_id, season_number) WHERE media_type = 'season';
    CREATE INDEX ownership_user ON ownership(user_id);

    CREATE TABLE recommendations (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER NOT NULL REFERENCES users(id),
        media_type  TEXT NOT NULL CHECK (media_type IN ('movie', 'series')),
        tmdb_id     INTEGER,
        tvdb_id     INTEGER,
        title       TEXT NOT NULL DEFAULT '',
        state       TEXT NOT NULL DEFAULT 'pending',
        created_at  TEXT NOT NULL,
        decided_at  TEXT
    );

    -- Guest notes are data, never instructions.
    CREATE TABLE tickets (
        id              INTEGER PRIMARY KEY,
        user_id         INTEGER NOT NULL REFERENCES users(id),
        media_type      TEXT NOT NULL CHECK (media_type IN ('movie', 'episode')),
        jellyfin_item_id TEXT NOT NULL,
        title           TEXT NOT NULL DEFAULT '',
        issue           TEXT NOT NULL CHECK (issue IN ('missing_subtitles', 'dubbed_edition', 'other')),
        note            TEXT NOT NULL DEFAULT '',
        status          TEXT NOT NULL DEFAULT 'open',
        created_at      TEXT NOT NULL,
        updated_at      TEXT NOT NULL
    );

    -- user_id NULL = server-wide, otherwise visible only to that user.
    CREATE TABLE announcements (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER REFERENCES users(id),
        title       TEXT NOT NULL,
        body        TEXT NOT NULL DEFAULT '',
        created_at  TEXT NOT NULL
    );

    CREATE TABLE announcement_reads (
        announcement_id  INTEGER NOT NULL REFERENCES announcements(id) ON DELETE CASCADE,
        user_id          INTEGER NOT NULL REFERENCES users(id),
        read_at          TEXT NOT NULL,
        PRIMARY KEY (announcement_id, user_id)
    );

    CREATE TABLE events (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER REFERENCES users(id),
        kind        TEXT NOT NULL,
        detail      TEXT NOT NULL DEFAULT '',
        created_at  TEXT NOT NULL
    );
    CREATE INDEX events_created ON events(created_at);
    """,
    # 2: a guest's optional note on a recommendation
    """
    ALTER TABLE recommendations ADD COLUMN note TEXT NOT NULL DEFAULT '';
    CREATE INDEX recommendations_user ON recommendations(user_id);
    """,
    # 3: the private Jellyfin playlists ("My Movies", "My TV") the app keeps for each user
    """
    CREATE TABLE playlists (
        user_id      INTEGER NOT NULL REFERENCES users(id),
        kind         TEXT NOT NULL CHECK (kind IN ('movies', 'tv')),
        jellyfin_id  TEXT NOT NULL,
        PRIMARY KEY (user_id, kind)
    );
    """,
    # 4: Web Push subscriptions, one per browser/device; the endpoint belongs to one user at a time
    """
    CREATE TABLE push_subscriptions (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER NOT NULL REFERENCES users(id),
        endpoint    TEXT NOT NULL UNIQUE,
        p256dh      TEXT NOT NULL,
        auth        TEXT NOT NULL,
        created_at  TEXT NOT NULL
    );
    CREATE INDEX push_subscriptions_user ON push_subscriptions(user_id);
    """,
    # 5: what kind of Log entry an announcement is ('' = a plain notice; 'rescued' / 'lost' = the
    # verdict on a guest's flare), so the Log can show the right tagline
    """
    ALTER TABLE announcements ADD COLUMN kind TEXT NOT NULL DEFAULT '';
    CREATE INDEX tickets_user_status ON tickets(user_id, status);
    """,
    # 6: size-estimate calibration: what each ready request really took, and each daily model run
    """
    CREATE TABLE estimate_outcomes (
        id                  INTEGER PRIMARY KEY,
        request_id          INTEGER NOT NULL UNIQUE REFERENCES requests(id),
        media_type          TEXT NOT NULL CHECK (media_type IN ('movie', 'season')),
        quality_profile_id  INTEGER NOT NULL DEFAULT 0,
        estimate_bytes      INTEGER NOT NULL,
        actual_bytes        INTEGER NOT NULL,
        episodes            INTEGER,
        runtime_minutes     INTEGER,
        year                INTEGER,
        recorded_at         TEXT NOT NULL
    );
    CREATE INDEX estimate_outcomes_recorded ON estimate_outcomes(recorded_at);

    CREATE TABLE estimate_models (
        id            INTEGER PRIMARY KEY,
        created_at    TEXT NOT NULL,
        params        TEXT NOT NULL,
        n             INTEGER NOT NULL,
        mdape_before  REAL,
        mdape_after   REAL,
        adopted       INTEGER NOT NULL CHECK (adopted IN (0, 1))
    );
    """,
    # 7: a guest asking for more space. Not a ticket: it names no title, and the helper must not see it.
    # bytes NULL = no amount given. At most one waiting request per user.
    """
    CREATE TABLE space_requests (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER NOT NULL REFERENCES users(id),
        bytes       INTEGER CHECK (bytes IS NULL OR bytes > 0),
        note        TEXT NOT NULL DEFAULT '',
        status      TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'granted', 'declined')),
        created_at  TEXT NOT NULL,
        decided_at  TEXT
    );
    CREATE UNIQUE INDEX space_requests_waiting ON space_requests(user_id) WHERE status = 'waiting';
    """,
    # 8: the real size of a season's download once it is in Sonarr's queue (0 = not known yet).
    # While it is on its way, the larger of this and the estimate is reserved.
    """
    ALTER TABLE requests ADD COLUMN download_bytes INTEGER NOT NULL DEFAULT 0;
    """,
    # 9: when Jellyfin first listed a "ready" request for its guest (it is only announced as ready
    # then), and when Jellyfin's search was refreshed for it (see app.arrival). Requests that were
    # ready before this were already announced, so they count as listed and searchable.
    """
    ALTER TABLE requests ADD COLUMN listed_at TEXT;
    ALTER TABLE requests ADD COLUMN searchable_at TEXT;
    UPDATE requests SET listed_at = updated_at, searchable_at = updated_at WHERE state = 'ready';
    """,
    # 10: asks for a missing season of a main-library show. A guest only asks; an admin decides.
    # At most one waiting ask per season; later askers join it (season_askers). Notes are guest
    # text, plain data. `main` marks ledger rows of such a season once approved: they never hold
    # budget, are never owned and are only tracked to tell the askers when it is ready.
    """
    CREATE TABLE season_asks (
        id              INTEGER PRIMARY KEY,
        tvdb_id         INTEGER NOT NULL,
        season_number   INTEGER NOT NULL,
        title           TEXT NOT NULL DEFAULT '',
        estimate_bytes  INTEGER NOT NULL DEFAULT 0,
        status          TEXT NOT NULL DEFAULT 'waiting'
                        CHECK (status IN ('waiting', 'approved', 'declined')),
        error           TEXT NOT NULL DEFAULT '',
        message         TEXT NOT NULL DEFAULT '',
        created_at      TEXT NOT NULL,
        decided_at      TEXT,
        decided_by      INTEGER REFERENCES users(id)
    );
    CREATE UNIQUE INDEX season_asks_waiting ON season_asks(tvdb_id, season_number)
        WHERE status = 'waiting';

    CREATE TABLE season_askers (
        ask_id      INTEGER NOT NULL REFERENCES season_asks(id),
        user_id     INTEGER NOT NULL REFERENCES users(id),
        note        TEXT NOT NULL DEFAULT '',
        created_at  TEXT NOT NULL,
        PRIMARY KEY (ask_id, user_id)
    );
    CREATE INDEX season_askers_user ON season_askers(user_id);

    ALTER TABLE requests ADD COLUMN main INTEGER NOT NULL DEFAULT 0;
    """,
    # Hiding things for one user only: a ticket row is the user's own, so a column is enough; an
    # announcement can be server-wide, so each user's dismissals get their own table. Nothing is deleted.
    """
    ALTER TABLE tickets ADD COLUMN dismissed_at TEXT;

    CREATE TABLE announcement_dismissals (
        announcement_id  INTEGER NOT NULL REFERENCES announcements(id) ON DELETE CASCADE,
        user_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        dismissed_at     TEXT NOT NULL,
        PRIMARY KEY (announcement_id, user_id)
    );
    """,
    # Jellyfin accounts the new-account watcher has already looked at. `user_watch` has a row once
    # the first run has recorded the accounts that existed then; those are never added automatically.
    """
    CREATE TABLE seen_jellyfin_users (
        jellyfin_id  TEXT PRIMARY KEY,
        seen_at      TEXT NOT NULL
    );

    CREATE TABLE user_watch (
        id          INTEGER PRIMARY KEY CHECK (id = 1),
        started_at  TEXT NOT NULL
    );
    """,
    # The Deck: gold anchors (one per user per title; a title is a movie by TMDB id or a show by TVDB
    # id), who added a main-library title (first answer from Seerr wins) and the opt-out.
    """
    CREATE TABLE deck_anchors (
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind        TEXT NOT NULL CHECK (kind IN ('movie', 'series')),
        ext_id      INTEGER NOT NULL,
        created_at  TEXT NOT NULL,
        PRIMARY KEY (user_id, kind, ext_id)
    );
    CREATE INDEX deck_anchors_title ON deck_anchors(kind, ext_id);

    CREATE TABLE deck_adders (
        kind      TEXT NOT NULL CHECK (kind IN ('movie', 'series')),
        ext_id    INTEGER NOT NULL,
        user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        added_at  TEXT NOT NULL,
        PRIMARY KEY (kind, ext_id)
    );

    ALTER TABLE users ADD COLUMN deck_hidden INTEGER NOT NULL DEFAULT 0;
    """,
    # Accounts saved on one TV ("Who's watching?"). `device_id` is a hash of the TV's device cookie.
    """
    CREATE TABLE device_accounts (
        device_id  TEXT NOT NULL,
        user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        added_at   TEXT NOT NULL,
        last_used  TEXT NOT NULL,
        PRIMARY KEY (device_id, user_id)
    );
    """,
    # A notice may open a title page in the app (an in-app hash path); NULL = no link.
    """
    ALTER TABLE announcements ADD COLUMN link TEXT;
    """,
    # Flares on a whole show or season, with more than one problem. SQLite cannot change a CHECK in
    # place, so the table is rebuilt with every row and id. `issues` is comma-separated; `issue` stays
    # as the first of them.
    """
    CREATE TABLE tickets_new (
        id              INTEGER PRIMARY KEY,
        user_id         INTEGER NOT NULL REFERENCES users(id),
        media_type      TEXT NOT NULL CHECK (media_type IN ('movie', 'series', 'season', 'episode')),
        jellyfin_item_id TEXT NOT NULL,
        title           TEXT NOT NULL DEFAULT '',
        issue           TEXT NOT NULL
                        CHECK (issue IN ('missing_subtitles', 'dubbed_edition', 'wont_play', 'other')),
        issues          TEXT NOT NULL,
        note            TEXT NOT NULL DEFAULT '',
        status          TEXT NOT NULL DEFAULT 'open',
        created_at      TEXT NOT NULL,
        updated_at      TEXT NOT NULL,
        dismissed_at    TEXT
    );
    INSERT INTO tickets_new (id, user_id, media_type, jellyfin_item_id, title, issue, issues, note,
                             status, created_at, updated_at, dismissed_at)
        SELECT id, user_id, media_type, jellyfin_item_id, title, issue, issue, note,
               status, created_at, updated_at, dismissed_at FROM tickets;
    DROP TABLE tickets;
    ALTER TABLE tickets_new RENAME TO tickets;
    CREATE INDEX tickets_user_status ON tickets(user_id, status);
    """,
]


def utcnow() -> str:
    """Current time as a UTC ISO-8601 string, the format every timestamp column uses."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: Path, *, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open the database, creating its parent folder if missing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return row[0] or 0


def migrate(conn: sqlite3.Connection) -> int:
    """Apply every migration not yet recorded in `schema_version`. Safe to run repeatedly."""
    current = schema_version(conn)
    conn.commit()
    for number, sql in enumerate(MIGRATIONS, start=1):
        if number <= current:
            continue
        # One transaction per migration, so a failure leaves the previous version intact.
        conn.executescript(f"BEGIN;\n{sql}\nINSERT INTO schema_version (version) VALUES ({number});\nCOMMIT;")
        current = number
    return current


def init_db(path: Path) -> None:
    """Create or upgrade the database at `path`."""
    conn = connect(path)
    try:
        migrate(conn)
    finally:
        conn.close()


def upsert_user(conn: sqlite3.Connection, jellyfin_id: str, name: str, role: str) -> sqlite3.Row:
    """Create the user on first sign-in; afterwards keep name and role in step with Jellyfin and config."""
    conn.execute(
        """
        INSERT INTO users (jellyfin_id, name, role, created_at) VALUES (?, ?, ?, ?)
        ON CONFLICT (jellyfin_id) DO UPDATE SET name = excluded.name, role = excluded.role
        """,
        (jellyfin_id, name, role, utcnow()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM users WHERE jellyfin_id = ?", (jellyfin_id,)).fetchone()


def get_user(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def user_by_jellyfin_id(conn: sqlite3.Connection, jellyfin_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE jellyfin_id = ?", (jellyfin_id,)).fetchone()


# Accounts saved on a TV (see app.api.device). Each function commits.


def save_device_account(conn: sqlite3.Connection, device_id: str, user_id: int) -> None:
    """Save the account on the device, or note that it was just used."""
    now = utcnow()
    conn.execute(
        """
        INSERT INTO device_accounts (device_id, user_id, added_at, last_used) VALUES (?, ?, ?, ?)
        ON CONFLICT (device_id, user_id) DO UPDATE SET last_used = excluded.last_used
        """,
        (device_id, user_id, now, now),
    )
    conn.commit()


def device_accounts(conn: sqlite3.Connection, device_id: str) -> list[sqlite3.Row]:
    """The users saved on this device, first added first."""
    return conn.execute(
        """
        SELECT u.* FROM device_accounts d JOIN users u ON u.id = d.user_id
        WHERE d.device_id = ? ORDER BY d.added_at, d.rowid
        """,
        (device_id,),
    ).fetchall()


def device_account(conn: sqlite3.Connection, device_id: str, user_id: int) -> sqlite3.Row | None:
    """The user's row, only if the account is saved on this device."""
    return conn.execute(
        "SELECT u.* FROM device_accounts d JOIN users u ON u.id = d.user_id"
        " WHERE d.device_id = ? AND d.user_id = ?",
        (device_id, user_id),
    ).fetchone()


def remove_device_account(conn: sqlite3.Connection, device_id: str, user_id: int) -> None:
    conn.execute("DELETE FROM device_accounts WHERE device_id = ? AND user_id = ?", (device_id, user_id))
    conn.commit()


def expire_device_accounts(conn: sqlite3.Connection, unused_since: str) -> None:
    """Forget saved accounts (on every device) not used since this time."""
    conn.execute("DELETE FROM device_accounts WHERE last_used < ?", (unused_since,))
    conn.commit()


# Request ledger and ownership.
# Ledger states: "added" (in Radarr/Sonarr, its estimate still reserved against the budget),
# "ready" (imported: its files count on disk instead, see app.status; shown and announced as ready
# only once `listed_at` says Jellyfin lists it, see app.arrival), "failed" (the add itself
# failed, or the title left Radarr/Sonarr before it was ready), "refused_<reason>" (nothing
# was added), "removed" (the guest removed it from their locker, see app.locker) and "promoted"
# (an admin moved it to the main library, see app.promote).
# Rows with `main` = 1 are main-library seasons an admin added or approved for the people who
# asked (see app.season_asks): "main_added" while on their way (never reserved), then "ready".
RESERVED_STATES = ("added",)


def record_request(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    media_type: str,
    title: str,
    estimate_bytes: int,
    state: str,
    tmdb_id: int | None = None,
    tvdb_id: int | None = None,
    season_number: int | None = None,
    main: bool = False,
) -> int:
    """Append one ledger row (who, what, estimate, result) and return its id. Does not commit."""
    now = utcnow()
    cur = conn.execute(
        """
        INSERT INTO requests (user_id, media_type, tmdb_id, tvdb_id, season_number, title,
                              estimate_bytes, state, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, media_type, tmdb_id, tvdb_id, season_number, title, estimate_bytes, state, now, now),
    )
    if main:
        conn.execute("UPDATE requests SET main = 1 WHERE id = ?", (cur.lastrowid,))
    return cur.lastrowid


def add_movie_owner(conn: sqlite3.Connection, user_id: int, tmdb_id: int, request_id: int) -> None:
    """Make `user_id` the owner of the movie. Does not commit."""
    conn.execute(
        """
        INSERT INTO ownership (user_id, media_type, tmdb_id, request_id, created_at)
        VALUES (?, 'movie', ?, ?, ?)
        """,
        (user_id, tmdb_id, request_id, utcnow()),
    )


def movie_owner(conn: sqlite3.Connection, tmdb_id: int) -> int | None:
    row = conn.execute(
        "SELECT user_id FROM ownership WHERE media_type = 'movie' AND tmdb_id = ?", (tmdb_id,)
    ).fetchone()
    return row["user_id"] if row else None


def add_season_owner(
    conn: sqlite3.Connection, user_id: int, tvdb_id: int, season_number: int, request_id: int
) -> None:
    """Make `user_id` the owner of one season of a series. Does not commit."""
    conn.execute(
        """
        INSERT INTO ownership (user_id, media_type, tvdb_id, season_number, request_id, created_at)
        VALUES (?, 'season', ?, ?, ?, ?)
        """,
        (user_id, tvdb_id, season_number, request_id, utcnow()),
    )


def season_owner(conn: sqlite3.Connection, tvdb_id: int, season_number: int) -> int | None:
    row = conn.execute(
        "SELECT user_id FROM ownership WHERE media_type = 'season' AND tvdb_id = ? AND season_number = ?",
        (tvdb_id, season_number),
    ).fetchone()
    return row["user_id"] if row else None


def owned_items(conn: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    """The user's movies and seasons (ownership rows with the title from the ledger), oldest first."""
    return conn.execute(
        """
        SELECT o.*, COALESCE(r.title, '') AS title FROM ownership o
        LEFT JOIN requests r ON r.id = o.request_id
        WHERE o.user_id = ? ORDER BY o.id
        """,
        (user_id,),
    ).fetchall()


def ownership(conn: sqlite3.Connection, ownership_id: int) -> sqlite3.Row | None:
    """One ownership row with the title from the ledger, or None."""
    return conn.execute(
        """
        SELECT o.*, COALESCE(r.title, '') AS title FROM ownership o
        LEFT JOIN requests r ON r.id = o.request_id
        WHERE o.id = ?
        """,
        (ownership_id,),
    ).fetchone()


def other_owned_seasons(conn: sqlite3.Connection, tvdb_id: int, season_number: int) -> int:
    """How many seasons of this series are owned (by anyone) besides `season_number`."""
    row = conn.execute(
        """
        SELECT COUNT(*) FROM ownership
        WHERE media_type = 'season' AND tvdb_id = ? AND season_number != ?
        """,
        (tvdb_id, season_number),
    ).fetchone()
    return row[0]


def drop_ownership(conn: sqlite3.Connection, ownership_id: int, state: str = "removed") -> None:
    """Delete the ownership row and mark its ledger row `state` ("removed", or "promoted" when an
    admin moved it to the main library), so its estimate is no longer reserved. Does not commit."""
    row = conn.execute("SELECT request_id FROM ownership WHERE id = ?", (ownership_id,)).fetchone()
    conn.execute("DELETE FROM ownership WHERE id = ?", (ownership_id,))
    if row and row["request_id"] is not None:
        conn.execute(
            "UPDATE requests SET state = ?, updated_at = ? WHERE id = ?",
            (state, utcnow(), row["request_id"]),
        )


def all_owned(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every ownership row with the title from the ledger and the owner's name, by title."""
    return conn.execute(
        """
        SELECT o.*, COALESCE(r.title, '') AS title, u.name AS user_name FROM ownership o
        LEFT JOIN requests r ON r.id = o.request_id
        JOIN users u ON u.id = o.user_id
        ORDER BY title COLLATE NOCASE, o.season_number, o.id
        """
    ).fetchall()


def owners_of_title(
    conn: sqlite3.Connection, *, tmdb_id: int | None = None, tvdb_id: int | None = None
) -> list[sqlite3.Row]:
    """Ownership rows of one movie (`tmdb_id`) or of every season of one series (`tvdb_id`)."""
    if tmdb_id is not None:
        where, arg = "o.media_type = 'movie' AND o.tmdb_id = ?", tmdb_id
    else:
        where, arg = "o.media_type = 'season' AND o.tvdb_id = ?", tvdb_id
    return conn.execute(
        f"""
        SELECT o.*, COALESCE(r.title, '') AS title FROM ownership o
        LEFT JOIN requests r ON r.id = o.request_id
        WHERE {where} ORDER BY o.id
        """,
        (arg,),
    ).fetchall()


def mark_ready(
    conn: sqlite3.Connection,
    *,
    tmdb_ids: Iterable[int] = (),
    seasons: Iterable[tuple[int, int]] = (),
) -> int:
    """Move "added" requests whose movie (tmdb id) or season ((tvdb id, season number)) now has its
    files to "ready", ending their reservation. Returns the rows that changed (as they were before,
    for the "ready" push notification). Does not commit."""
    now = utcnow()
    changed: list[sqlite3.Row] = []
    wheres = [("media_type = 'movie' AND tmdb_id = ?", (tmdb_id,)) for tmdb_id in tmdb_ids]
    wheres += [("media_type = 'season' AND tvdb_id = ? AND season_number = ?", s) for s in seasons]
    for where, args in wheres:
        rows = conn.execute(f"SELECT * FROM requests WHERE state = 'added' AND {where}", args).fetchall()
        for row in rows:
            conn.execute("UPDATE requests SET state = 'ready', updated_at = ? WHERE id = ?", (now, row["id"]))
        changed += rows
    return changed


_UNLISTED = "state = 'ready' AND listed_at IS NULL"
_UNSEARCHABLE = "state = 'ready' AND listed_at IS NOT NULL AND searchable_at IS NULL"


def unlisted_requests(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """ "Ready" requests (files on disk) Jellyfin has not listed for their guest yet, with the
    guest's Jellyfin id as `jellyfin_id`."""
    return conn.execute(
        f"SELECT r.*, u.jellyfin_id FROM requests r JOIN users u ON u.id = r.user_id WHERE r.{_UNLISTED}"
        " ORDER BY r.id"
    ).fetchall()


def unsearchable_requests(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Listed "ready" requests whose title Jellyfin's search has not been refreshed for yet."""
    return conn.execute(f"SELECT * FROM requests WHERE {_UNSEARCHABLE} ORDER BY id").fetchall()


def awaiting_jellyfin(conn: sqlite3.Connection) -> bool:
    """True while any request waits to be listed by Jellyfin or for its search refresh."""
    row = conn.execute(f"SELECT 1 FROM requests WHERE ({_UNLISTED}) OR ({_UNSEARCHABLE}) LIMIT 1").fetchone()
    return row is not None


def mark_listed(conn: sqlite3.Connection, request_ids: Iterable[int]) -> None:
    """Jellyfin lists these requests now. Does not commit."""
    now = utcnow()
    conn.executemany(
        f"UPDATE requests SET listed_at = ? WHERE id = ? AND {_UNLISTED}", [(now, i) for i in request_ids]
    )


def mark_searchable(conn: sqlite3.Connection, request_ids: Iterable[int]) -> None:
    """Jellyfin's search was refreshed for these requests (or will not be). Does not commit."""
    now = utcnow()
    conn.executemany(
        "UPDATE requests SET searchable_at = ? WHERE id = ? AND searchable_at IS NULL",
        [(now, i) for i in request_ids],
    )


def unlisted_since(conn: sqlite3.Connection, before: str) -> dict[int, int]:
    """Per user: how many of their "ready" requests turned ready before `before` (UTC ISO) and are
    still not listed by Jellyfin."""
    rows = conn.execute(
        f"SELECT user_id, COUNT(*) AS n FROM requests WHERE {_UNLISTED} AND updated_at < ? GROUP BY user_id",
        (before,),
    )
    return {r["user_id"]: r["n"] for r in rows}


def set_download_bytes(conn: sqlite3.Connection, tvdb_id: int, season_number: int, size: int) -> None:
    """Record the real download size of an "added" season request (from Sonarr's queue). Does not commit."""
    conn.execute(
        "UPDATE requests SET download_bytes = ? WHERE state = 'added' AND media_type = 'season'"
        " AND tvdb_id = ? AND season_number = ?",
        (size, tvdb_id, season_number),
    )


def added_seasons(conn: sqlite3.Connection) -> set[tuple[int, int]]:
    """(tvdb id, season number) of every season request still on its way."""
    rows = conn.execute(
        "SELECT tvdb_id, season_number FROM requests WHERE state = 'added' AND media_type = 'season'"
    )
    return {(r["tvdb_id"], r["season_number"]) for r in rows}


def main_added_seasons(conn: sqlite3.Connection) -> set[tuple[int, int]]:
    """(tvdb id, season number) of every approved main-library season still on its way."""
    rows = conn.execute("SELECT tvdb_id, season_number FROM requests WHERE state = 'main_added'")
    return {(r["tvdb_id"], r["season_number"]) for r in rows}


def mark_main_ready(conn: sqlite3.Connection, seasons: Iterable[tuple[int, int]]) -> int:
    """Move "main_added" rows of these seasons to "ready", so app.arrival tells their askers once
    Jellyfin lists them. Returns how many changed. Does not commit."""
    changed = 0
    for tvdb_id, number in seasons:
        changed += conn.execute(
            "UPDATE requests SET state = 'ready', updated_at = ? WHERE state = 'main_added'"
            " AND media_type = 'season' AND tvdb_id = ? AND season_number = ?",
            (utcnow(), tvdb_id, number),
        ).rowcount
    return changed


# Asks for a missing season of a main-library show (see app.season_asks). Statuses: "waiting",
# "approved", "declined". Notes are guest text and the message is an admin's: plain data.


def waiting_ask(conn: sqlite3.Connection, tvdb_id: int, season_number: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM season_asks WHERE tvdb_id = ? AND season_number = ? AND status = 'waiting'",
        (tvdb_id, season_number),
    ).fetchone()


def get_ask(conn: sqlite3.Connection, ask_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM season_asks WHERE id = ?", (ask_id,)).fetchone()


def add_ask(
    conn: sqlite3.Connection, *, tvdb_id: int, season_number: int, title: str, estimate_bytes: int
) -> int:
    """Open a waiting ask for the season and return its id. Does not commit."""
    cur = conn.execute(
        """
        INSERT INTO season_asks (tvdb_id, season_number, title, estimate_bytes, status, created_at)
        VALUES (?, ?, ?, ?, 'waiting', ?)
        """,
        (tvdb_id, season_number, title, estimate_bytes, utcnow()),
    )
    return cur.lastrowid


def join_ask(conn: sqlite3.Connection, ask_id: int, user_id: int, note: str = "") -> bool:
    """Add `user_id` to the people who asked. False when they already had. Does not commit."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO season_askers (ask_id, user_id, note, created_at) VALUES (?, ?, ?, ?)",
        (ask_id, user_id, note, utcnow()),
    )
    return cur.rowcount == 1


def askers(conn: sqlite3.Connection, ask_id: int) -> list[sqlite3.Row]:
    """The people who asked, first one first, with their name and note."""
    return conn.execute(
        """
        SELECT k.*, u.name AS user_name FROM season_askers k JOIN users u ON u.id = k.user_id
        WHERE k.ask_id = ? ORDER BY k.created_at, k.user_id
        """,
        (ask_id,),
    ).fetchall()


def waiting_asks(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every waiting ask, oldest first."""
    return conn.execute("SELECT * FROM season_asks WHERE status = 'waiting' ORDER BY id").fetchall()


def waiting_asks_of(conn: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    """The waiting asks `user_id` is among the askers of."""
    return conn.execute(
        """
        SELECT a.* FROM season_asks a JOIN season_askers k ON k.ask_id = a.id
        WHERE k.user_id = ? AND a.status = 'waiting' ORDER BY a.id
        """,
        (user_id,),
    ).fetchall()


def set_ask_error(conn: sqlite3.Connection, ask_id: int, error: str) -> None:
    """Remember why the last approve failed (shown to admins). Does not commit."""
    conn.execute("UPDATE season_asks SET error = ? WHERE id = ?", (error, ask_id))


def decide_ask(conn: sqlite3.Connection, ask_id: int, status: str, admin_id: int, message: str = "") -> bool:
    """Move a waiting ask to "approved" or "declined". False when it was not waiting. Does not commit."""
    changed = conn.execute(
        """
        UPDATE season_asks SET status = ?, decided_at = ?, decided_by = ?, message = ?, error = ''
        WHERE id = ? AND status = 'waiting'
        """,
        (status, utcnow(), admin_id, message, ask_id),
    ).rowcount
    return changed == 1


def playlist_id(conn: sqlite3.Connection, user_id: int, kind: str) -> str | None:
    """The Jellyfin id of the user's "movies" or "tv" playlist made by the app, or None."""
    row = conn.execute(
        "SELECT jellyfin_id FROM playlists WHERE user_id = ? AND kind = ?", (user_id, kind)
    ).fetchone()
    return row["jellyfin_id"] if row else None


def set_playlist_id(conn: sqlite3.Connection, user_id: int, kind: str, jellyfin_id: str | None) -> None:
    """Remember (or, with None, forget) the user's playlist. Commits."""
    if jellyfin_id is None:
        conn.execute("DELETE FROM playlists WHERE user_id = ? AND kind = ?", (user_id, kind))
    else:
        conn.execute(
            "INSERT INTO playlists (user_id, kind, jellyfin_id) VALUES (?, ?, ?)"
            " ON CONFLICT (user_id, kind) DO UPDATE SET jellyfin_id = excluded.jellyfin_id",
            (user_id, kind, jellyfin_id),
        )
    conn.commit()


def playlist_users(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Users whose playlists need syncing: those who own something or already have a playlist."""
    return conn.execute(
        """
        SELECT id, jellyfin_id FROM users
        WHERE id IN (SELECT user_id FROM ownership UNION SELECT user_id FROM playlists)
        ORDER BY id
        """
    ).fetchall()


def reserved_bytes(conn: sqlite3.Connection, user_id: int) -> int:
    """Bytes held for the user's requests that are added but not yet counted from files on disk:
    each one's estimate, or its real download size when that is larger."""
    marks = ",".join("?" * len(RESERVED_STATES))
    row = conn.execute(
        "SELECT COALESCE(SUM(MAX(estimate_bytes, download_bytes)), 0) FROM requests"
        f" WHERE user_id = ? AND state IN ({marks})",
        (user_id, *RESERVED_STATES),
    ).fetchone()
    return row[0]


# Recommendations for the main library. They never hold budget; the owner or an admin decides.
# States: "pending", "approved", "declined".


def add_recommendation(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    media_type: str,
    title: str,
    note: str = "",
    tmdb_id: int | None = None,
    tvdb_id: int | None = None,
) -> sqlite3.Row:
    """Store a pending recommendation, commit, and return the new row."""
    cur = conn.execute(
        """
        INSERT INTO recommendations (user_id, media_type, tmdb_id, tvdb_id, title, note, state, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
        """,
        (user_id, media_type, tmdb_id, tvdb_id, title, note, utcnow()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM recommendations WHERE id = ?", (cur.lastrowid,)).fetchone()


def recommendations_of(conn: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    """The user's own recommendations, newest first."""
    return conn.execute(
        "SELECT * FROM recommendations WHERE user_id = ? ORDER BY id DESC", (user_id,)
    ).fetchall()


# Announcements. user_id NULL = server-wide (admins, or the app itself), otherwise one user's message.
# Title and body are shown as plain text, never as HTML.


# The title page addresses the app can open; keep in step with parseTitlePath (lib/titlePage.js).
_TITLE_LINK = re.compile(r"#/?spyglass/(movie|series)/([1-9][0-9]{0,9})/?")


def title_link(link: str | None) -> str | None:
    """`link` when it is the in-app address of a title page, else None."""
    match = _TITLE_LINK.fullmatch(link or "")
    return link if match and int(match[2]) <= 2**31 - 1 else None


def series_link(tvdb_id: int) -> str:
    """The title page of a show."""
    return f"#/spyglass/series/{tvdb_id}"


def add_announcement(
    conn: sqlite3.Connection,
    title: str,
    body: str = "",
    user_id: int | None = None,
    kind: str = "",
    link: str | None = None,
) -> int:
    """Post an announcement (server-wide, or only for `user_id`), commit, and return its id.
    A `link` that is not a title page address is stored as NULL."""
    cur = conn.execute(
        "INSERT INTO announcements (user_id, title, body, kind, link, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, title, body, kind, title_link(link), utcnow()),
    )
    conn.commit()
    return cur.lastrowid


def announcements_for(conn: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    """Server-wide announcements plus the user's own, newest first, each with `read` (0 or 1)."""
    return conn.execute(
        """
        SELECT a.*, (r.user_id IS NOT NULL) AS read FROM announcements a
        LEFT JOIN announcement_reads r ON r.announcement_id = a.id AND r.user_id = ?
        WHERE (a.user_id IS NULL OR a.user_id = ?)
          AND NOT EXISTS (SELECT 1 FROM announcement_dismissals d
                          WHERE d.announcement_id = a.id AND d.user_id = ?)
        ORDER BY a.id DESC
        """,
        (user_id, user_id, user_id),
    ).fetchall()


def dismiss_announcement(conn: sqlite3.Connection, user_id: int, announcement_id: int) -> bool:
    """Hide one announcement from this user's Log (it also counts as read). False when the user
    cannot see it (someone else's message, or none). The row stays. Commits."""
    visible = conn.execute(
        "SELECT 1 FROM announcements WHERE id = ? AND (user_id IS NULL OR user_id = ?)",
        (announcement_id, user_id),
    ).fetchone()
    if visible is None:
        return False
    now = utcnow()
    conn.execute(
        "INSERT OR IGNORE INTO announcement_reads (announcement_id, user_id, read_at) VALUES (?, ?, ?)",
        (announcement_id, user_id, now),
    )
    conn.execute(
        "INSERT OR IGNORE INTO announcement_dismissals (announcement_id, user_id, dismissed_at)"
        " VALUES (?, ?, ?)",
        (announcement_id, user_id, now),
    )
    conn.commit()
    return True


def unread_announcements(conn: sqlite3.Connection, user_id: int) -> int:
    """How many announcements the user can see and has not opened yet."""
    row = conn.execute(
        """
        SELECT COUNT(*) FROM announcements a
        WHERE (a.user_id IS NULL OR a.user_id = ?)
          AND NOT EXISTS (SELECT 1 FROM announcement_reads r WHERE r.announcement_id = a.id AND r.user_id = ?)
          AND NOT EXISTS (SELECT 1 FROM announcement_dismissals d
                          WHERE d.announcement_id = a.id AND d.user_id = ?)
        """,
        (user_id, user_id, user_id),
    ).fetchone()
    return row[0]


def mark_announcements_read(conn: sqlite3.Connection, user_id: int, up_to_id: int | None = None) -> int:
    """Mark the announcements the user can see as read (only ids <= `up_to_id`, if given, so one
    posted after the page loaded stays unread). Returns how many were newly marked. Commits."""
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO announcement_reads (announcement_id, user_id, read_at)
        SELECT id, ?, ? FROM announcements
        WHERE (user_id IS NULL OR user_id = ?) AND (? IS NULL OR id <= ?)
        """,
        (user_id, utcnow(), user_id, up_to_id, up_to_id),
    )
    conn.commit()
    return cur.rowcount


# Web Push subscriptions. An endpoint is one browser on one device; when someone else signs in
# there and subscribes, it moves to them, so the device never shows the previous user's events.


def save_push_subscription(
    conn: sqlite3.Connection, user_id: int, endpoint: str, p256dh: str, auth: str
) -> None:
    """Store the subscription for `user_id` (taking it over if the endpoint was someone else's). Commits."""
    conn.execute(
        """
        INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, created_at) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (endpoint) DO UPDATE SET user_id = excluded.user_id, p256dh = excluded.p256dh,
            auth = excluded.auth, created_at = excluded.created_at
        """,
        (user_id, endpoint, p256dh, auth, utcnow()),
    )
    conn.commit()


def delete_push_subscription(conn: sqlite3.Connection, endpoint: str, user_id: int | None = None) -> bool:
    """Remove a subscription (only if it is `user_id`'s, when given). True if one was removed. Commits."""
    if user_id is None:
        cur = conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))
    else:
        cur = conn.execute(
            "DELETE FROM push_subscriptions WHERE endpoint = ? AND user_id = ?", (endpoint, user_id)
        )
    conn.commit()
    return cur.rowcount == 1


def push_subscriptions(conn: sqlite3.Connection, user_id: int | None = None) -> list[sqlite3.Row]:
    """One user's subscriptions, or (None) everyone's, for a server-wide announcement."""
    if user_id is None:
        return conn.execute("SELECT * FROM push_subscriptions ORDER BY id").fetchall()
    return conn.execute(
        "SELECT * FROM push_subscriptions WHERE user_id = ? ORDER BY id", (user_id,)
    ).fetchall()


# Help-desk tickets ("flares" in the UI). Statuses: "open", "working", "needs_owner" (still burning
# for the guest), "fixed" or "closed" (resolved; "closed" = could not be fixed). The note is guest
# text: stored and returned as plain data, never instructions.

TICKET_UNRESOLVED = ("open", "working")
TICKET_BURNING = ("open", "working", "needs_owner")


def add_ticket(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    media_type: str,
    jellyfin_item_id: str,
    title: str,
    issue: str,
    issues: Iterable[str] = (),
    note: str = "",
) -> sqlite3.Row:
    """Store an open ticket, commit, and return the new row. `issues` (when given) is every problem,
    `issue` the first of them."""
    now = utcnow()
    cur = conn.execute(
        """
        INSERT INTO tickets (user_id, media_type, jellyfin_item_id, title, issue, issues, note, status,
                             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
        """,
        (user_id, media_type, jellyfin_item_id, title, issue, ",".join(issues) or issue, note, now, now),
    )
    conn.commit()
    return conn.execute("SELECT * FROM tickets WHERE id = ?", (cur.lastrowid,)).fetchone()


def tickets_of(conn: sqlite3.Connection, user_id: int, *, dismissed: bool = True) -> list[sqlite3.Row]:
    """The user's own tickets, newest first. `dismissed=False` leaves out the ones the user hid
    (the admin view and history keep them)."""
    extra = "" if dismissed else " AND dismissed_at IS NULL"
    return conn.execute(
        f"SELECT * FROM tickets WHERE user_id = ?{extra} ORDER BY id DESC", (user_id,)
    ).fetchall()


def dismiss_ticket(conn: sqlite3.Connection, user_id: int, ticket_id: int) -> str:
    """Hide a resolved ticket from its owner's list. Returns "ok", "missing" (none, or not theirs)
    or "burning" (not answered yet). The row stays. Commits."""
    row = conn.execute(
        "SELECT status FROM tickets WHERE id = ? AND user_id = ?", (ticket_id, user_id)
    ).fetchone()
    if row is None:
        return "missing"
    if row["status"] in TICKET_BURNING:
        return "burning"
    conn.execute(
        "UPDATE tickets SET dismissed_at = COALESCE(dismissed_at, ?) WHERE id = ?", (utcnow(), ticket_id)
    )
    conn.commit()
    return "ok"


def unresolved_tickets(conn: sqlite3.Connection, user_id: int | None = None) -> list[sqlite3.Row]:
    """Tickets still "open" or "working" (everyone's, or one user's), oldest first."""
    marks = ",".join("?" * len(TICKET_UNRESOLVED))
    if user_id is None:
        sql = f"SELECT * FROM tickets WHERE status IN ({marks}) ORDER BY id"
        return conn.execute(sql, TICKET_UNRESOLVED).fetchall()
    sql = f"SELECT * FROM tickets WHERE status IN ({marks}) AND user_id = ? ORDER BY id"
    return conn.execute(sql, (*TICKET_UNRESOLVED, user_id)).fetchall()


def get_ticket(conn: sqlite3.Connection, ticket_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()


def set_ticket_status(conn: sqlite3.Connection, ticket_id: int, status: str) -> sqlite3.Row | None:
    """Change a ticket's status (no commit) and return the updated row, or None if there is none."""
    conn.execute("UPDATE tickets SET status = ?, updated_at = ? WHERE id = ?", (status, utcnow(), ticket_id))
    return get_ticket(conn, ticket_id)


def burning_ticket_counts(conn: sqlite3.Connection) -> dict[int, int]:
    """Per user id: how many of their tickets are not resolved yet (open, working or needs_owner)."""
    marks = ",".join("?" * len(TICKET_BURNING))
    rows = conn.execute(
        f"SELECT user_id, COUNT(*) AS n FROM tickets WHERE status IN ({marks}) GROUP BY user_id",
        TICKET_BURNING,
    ).fetchall()
    return {r["user_id"]: r["n"] for r in rows}


def last_request_times(conn: sqlite3.Connection) -> dict[int, str]:
    """Per user id: when they last made a request (any outcome)."""
    rows = conn.execute(
        "SELECT user_id, MAX(created_at) AS at FROM requests WHERE main = 0 GROUP BY user_id"
    ).fetchall()
    return {r["user_id"]: r["at"] for r in rows}


# Admin: the recommendations queue.

_REC_WITH_NAME = "SELECT r.*, u.name AS user_name FROM recommendations r JOIN users u ON u.id = r.user_id"


def all_recommendations(conn: sqlite3.Connection, state: str | None = None) -> list[sqlite3.Row]:
    """Every recommendation (optionally of one state) with the recommender's name, oldest first."""
    if state is None:
        return conn.execute(f"{_REC_WITH_NAME} ORDER BY r.id").fetchall()
    return conn.execute(f"{_REC_WITH_NAME} WHERE r.state = ? ORDER BY r.id", (state,)).fetchall()


def get_recommendation(conn: sqlite3.Connection, rec_id: int) -> sqlite3.Row | None:
    return conn.execute(f"{_REC_WITH_NAME} WHERE r.id = ?", (rec_id,)).fetchone()


def decide_recommendation(conn: sqlite3.Connection, rec_id: int, state: str) -> bool:
    """Move a pending recommendation to "approved" or "declined". False when it was not pending.
    Does not commit."""
    changed = conn.execute(
        "UPDATE recommendations SET state = ?, decided_at = ? WHERE id = ? AND state = 'pending'",
        (state, utcnow(), rec_id),
    ).rowcount
    return changed == 1


# Admin: budgets and the audit log.


def all_users(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM users ORDER BY name COLLATE NOCASE, id").fetchall()


def set_budget(conn: sqlite3.Connection, user_id: int, budget_bytes: int) -> bool:
    """Set the user's budget. False when there is no such user. Does not commit."""
    changed = conn.execute("UPDATE users SET budget_bytes = ? WHERE id = ?", (budget_bytes, user_id)).rowcount
    return changed == 1


# Space requests: a guest asks for a larger budget; only an admin changes it. Statuses: "waiting",
# "granted" (an admin saved a larger budget), "declined". The note is guest text, plain data.


def add_space_request(conn: sqlite3.Connection, user_id: int, bytes_: int | None, note: str) -> sqlite3.Row:
    """Store a waiting request, commit, and return it. Raises `sqlite3.IntegrityError` when the user
    already has one waiting."""
    cur = conn.execute(
        """
        INSERT INTO space_requests (user_id, bytes, note, status, created_at)
        VALUES (?, ?, ?, 'waiting', ?)
        """,
        (user_id, bytes_, note, utcnow()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM space_requests WHERE id = ?", (cur.lastrowid,)).fetchone()


def waiting_space_request(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM space_requests WHERE user_id = ? AND status = 'waiting'", (user_id,)
    ).fetchone()


def waiting_space_requests(conn: sqlite3.Connection) -> dict[int, sqlite3.Row]:
    """Per user id: their waiting space request."""
    rows = conn.execute("SELECT * FROM space_requests WHERE status = 'waiting'").fetchall()
    return {r["user_id"]: r for r in rows}


def close_space_request(conn: sqlite3.Connection, user_id: int, status: str) -> sqlite3.Row | None:
    """Mark the user's waiting request "granted" or "declined" and return it (as it now is), or None
    when nothing was waiting. Does not commit."""
    row = waiting_space_request(conn, user_id)
    if row is None:
        return None
    conn.execute(
        "UPDATE space_requests SET status = ?, decided_at = ? WHERE id = ? AND status = 'waiting'",
        (status, utcnow(), row["id"]),
    )
    return conn.execute("SELECT * FROM space_requests WHERE id = ?", (row["id"],)).fetchone()


def user_watch_started(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM user_watch").fetchone() is not None


def mark_users_seen(conn: sqlite3.Connection, jellyfin_ids: list[str], *, start: bool = False) -> None:
    """Remember Jellyfin account ids as seen (and, with `start`, that the first run is done). Commits."""
    now = utcnow()
    conn.executemany(
        "INSERT OR IGNORE INTO seen_jellyfin_users (jellyfin_id, seen_at) VALUES (?, ?)",
        [(i, now) for i in jellyfin_ids],
    )
    if start:
        conn.execute("INSERT OR IGNORE INTO user_watch (id, started_at) VALUES (1, ?)", (now,))
    conn.commit()


def seen_user_ids(conn: sqlite3.Connection) -> set[str]:
    return {r["jellyfin_id"] for r in conn.execute("SELECT jellyfin_id FROM seen_jellyfin_users")}


def log_event(conn: sqlite3.Connection, user_id: int | None, kind: str, detail: str = "") -> None:
    """Append one audit-log row. Does not commit."""
    conn.execute(
        "INSERT INTO events (user_id, kind, detail, created_at) VALUES (?, ?, ?, ?)",
        (user_id, kind, detail, utcnow()),
    )
