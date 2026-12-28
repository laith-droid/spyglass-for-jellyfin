import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.db import MIGRATIONS, connect, migrate, schema_version, utcnow
from app.main import app

TABLES = {
    "schema_version",
    "deck_anchors",
    "deck_adders",
    "device_accounts",
    "users",
    "requests",
    "playlists",
    "ownership",
    "recommendations",
    "tickets",
    "announcements",
    "announcement_reads",
    "announcement_dismissals",
    "events",
    "push_subscriptions",
    "estimate_outcomes",
    "space_requests",
    "estimate_models",
    "season_asks",
    "season_askers",
    "seen_jellyfin_users",
    "user_watch",
}


def table_names(conn):
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {r[0] for r in rows}


def schema_dump(conn):
    return [tuple(r) for r in conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name")]


def add_user(db, jellyfin_id):
    return db.execute(
        "INSERT INTO users (jellyfin_id, created_at) VALUES (?, ?)", (jellyfin_id, utcnow())
    ).lastrowid


def test_app_startup_creates_database_in_empty_folder(db_path):
    assert not db_path.parent.exists()
    with TestClient(app):
        pass
    conn = connect(db_path)
    assert table_names(conn) == TABLES
    assert schema_version(conn) == len(MIGRATIONS)
    conn.close()


def test_migrations_are_idempotent(db):
    before = schema_dump(db)
    assert migrate(db) == len(MIGRATIONS)
    assert migrate(db) == len(MIGRATIONS)
    assert schema_dump(db) == before
    assert db.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == len(MIGRATIONS)


def test_fixture_gives_empty_database(db):
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    add_user(db, "fake-user")
    db.commit()


def test_fixture_does_not_share_state(db):
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_one_owner_per_movie_and_per_season(db):
    a, b = add_user(db, "a"), add_user(db, "b")
    now = utcnow()
    own = (
        "INSERT INTO ownership (user_id, media_type, tmdb_id, tvdb_id, season_number, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)"
    )
    db.execute(own, (a, "movie", 10, None, None, now))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(own, (b, "movie", 10, None, None, now))
    # Two guests can own different seasons of one series, but not the same one.
    db.execute(own, (a, "season", None, 20, 1, now))
    db.execute(own, (b, "season", None, 20, 2, now))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(own, (b, "season", None, 20, 1, now))


def test_utcnow_is_utc_iso():
    assert datetime.fromisoformat(utcnow()).utcoffset().total_seconds() == 0


def test_flare_rebuild_keeps_old_flares(tmp_path, monkeypatch):
    rebuild = next(i for i, sql in enumerate(MIGRATIONS) if "tickets_new" in sql)
    conn = connect(tmp_path / "old.db")
    monkeypatch.setattr("app.db.MIGRATIONS", MIGRATIONS[:rebuild])
    migrate(conn)
    user = add_user(conn, "a")
    conn.execute(
        "INSERT INTO tickets (id, user_id, media_type, jellyfin_item_id, title, issue, note, status,"
        " created_at, updated_at, dismissed_at) VALUES"
        " (7, ?, 'episode', 'aa11', 'Show S01E01', 'dubbed_edition', 'n', 'fixed', 'c', 'u', 'd')",
        (user,),
    )
    conn.commit()
    before = dict(conn.execute("SELECT * FROM tickets").fetchone())
    monkeypatch.undo()

    migrate(conn)

    assert dict(conn.execute("SELECT * FROM tickets").fetchone()) == before | {"issues": "dubbed_edition"}
    index = conn.execute("SELECT tbl_name FROM sqlite_master WHERE name = 'tickets_user_status'").fetchone()
    assert index[0] == "tickets"
    conn.close()
