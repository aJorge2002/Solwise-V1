"""Launch gate R1 (D1, D2): sign-in sessions kept in their own SQLite file, so a restart does not sign owners out.

The file holds sha256(session id), never the id itself (the cookie holds the only copy) and never a Supabase token.
Lifetime (owner, 2026-10-12): 12 hours without a request, 7 days after sign-in at most, the same for the in-memory
store. Synthetic users and an injected clock only."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from gambit.auth.client import AuthTokens, AuthUser
from gambit.auth.session_db import SESSIONS_DB_PATH_ENV_VAR, SessionStoreError, SQLiteSessionStore
from gambit.auth.sessions import (
    DEFAULT_ABSOLUTE_TTL_SECONDS,
    DEFAULT_IDLE_TTL_SECONDS,
    DEFAULT_MAX_PER_USER,
    DEFAULT_MAX_SESSIONS,
    SessionStore,
)
from gambit.db.connection import UnsafeDatabasePathError

HOUR = 3600
DAY = 24 * HOUR
ALICE = AuthUser(id="id-alice", email="alice@test.co", email_confirmed=True)
BOB = AuthUser(id="id-bob", email="bob@test.co", email_confirmed=True)
TOKENS = AuthTokens(access_token="access-SYNTHETIC-token-1", refresh_token="refresh-SYNTHETIC-token-1", expires_at=None)


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def db_bytes(path: Path) -> bytes:
    """The database file and any journal beside it."""
    return b"".join(p.read_bytes() for p in path.parent.glob(path.name + "*"))


def rows(path: Path) -> list[tuple]:
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT id_hash, user_id, last_seen FROM sessions ORDER BY created_at").fetchall()


@pytest.fixture
def path(tmp_path) -> Path:
    return tmp_path / "sessions.db"


def sqlite_store(path: Path, clock: Clock, **kwargs) -> SQLiteSessionStore:
    return SQLiteSessionStore(path, clock=clock, **kwargs)


# ---------------------------------------------------------------- one file, two processes


def test_a_session_created_by_one_store_is_read_by_another_on_the_same_file(path):
    clock = Clock()
    sid = sqlite_store(path, clock).create(ALICE, TOKENS)
    again = sqlite_store(path, clock).get(sid)
    assert again is not None
    assert (again.user_id, again.email, again.email_confirmed) == ("id-alice", "alice@test.co", True)
    assert not hasattr(again, "access_token") and not hasattr(again, "refresh_token")


def test_the_env_var_chooses_the_file(tmp_path, monkeypatch):
    chosen = tmp_path / "elsewhere" / "s.db"
    monkeypatch.setenv(SESSIONS_DB_PATH_ENV_VAR, str(chosen))
    store = SQLiteSessionStore(clock=Clock())
    assert store.path == chosen.resolve()
    store.create(ALICE)
    assert chosen.exists()


def test_the_file_holds_the_hash_of_the_id_never_the_id_or_a_token(path):
    store = sqlite_store(path, Clock())
    sid = store.rotate(store.create(ALICE, TOKENS))
    data = db_bytes(path)
    assert sid.encode() not in data
    assert hashlib.sha256(sid.encode()).hexdigest().encode() in data
    assert b"SYNTHETIC-token" not in data and b"access-" not in data and b"refresh-" not in data


def test_rotate_moves_the_session_to_a_new_id(path):
    store = sqlite_store(path, Clock())
    old = store.create(ALICE)
    new = store.rotate(old)
    assert new and new != old
    assert store.get(old) is None and store.get(new).email == "alice@test.co"
    assert store.rotate("unknown-id") is None


# ---------------------------------------------------------------- lifetime: idle 12 h, absolute 7 days, both stores


def both_stores(kind: str, path: Path, clock: Clock):
    return sqlite_store(path, clock) if kind == "sqlite" else SessionStore(clock=clock)


def test_the_lifetime_constants_are_the_owners_choice():
    assert DEFAULT_IDLE_TTL_SECONDS == 12 * HOUR
    assert DEFAULT_ABSOLUTE_TTL_SECONDS == 7 * DAY
    assert DEFAULT_MAX_PER_USER == 5 and DEFAULT_MAX_SESSIONS == 1000


@pytest.mark.parametrize("kind", ["sqlite", "memory"])
def test_a_session_is_alive_at_11_hours_59_minutes_idle(kind, path):
    clock = Clock()
    store = both_stores(kind, path, clock)
    sid = store.create(ALICE)
    clock.now += 12 * HOUR - 60
    assert store.get(sid) is not None


@pytest.mark.parametrize("kind", ["sqlite", "memory"])
def test_a_session_is_gone_after_12_hours_idle_and_its_row_is_deleted(kind, path):
    clock = Clock()
    store = both_stores(kind, path, clock)
    sid = store.create(ALICE)
    clock.now += 12 * HOUR
    assert store.get(sid) is None
    assert len(store) == 0
    if kind == "sqlite":
        assert rows(path) == []


@pytest.mark.parametrize("kind", ["sqlite", "memory"])
def test_a_session_used_every_three_hours_is_still_gone_at_7_days(kind, path):
    clock = Clock()
    store = both_stores(kind, path, clock)
    sid = store.create(ALICE)
    start = clock.now
    while clock.now - start < 7 * DAY - 3 * HOUR:
        clock.now += 3 * HOUR
        assert store.get(sid) is not None, (clock.now - start) / HOUR
    clock.now = start + 7 * DAY
    assert store.get(sid) is None
    assert len(store) == 0


def test_last_seen_is_written_at_most_once_a_minute(path):
    clock = Clock()
    store = sqlite_store(path, clock)
    sid = store.create(ALICE)
    created = clock.now
    clock.now += 30
    assert store.get(sid) is not None
    assert rows(path)[0][2] == created  # a request 30 s later writes nothing
    clock.now += 31
    assert store.get(sid) is not None
    assert rows(path)[0][2] == created + 61


def test_a_clock_moved_back_keeps_the_session_fresh(path):
    clock = Clock()
    store = sqlite_store(path, clock)
    sid = store.create(ALICE)
    clock.now -= 5 * HOUR
    assert store.get(sid) is not None


# ---------------------------------------------------------------- caps


@pytest.mark.parametrize("kind", ["sqlite", "memory"])
def test_an_account_keeps_at_most_five_sessions_the_oldest_goes(kind, path):
    clock = Clock()
    store = both_stores(kind, path, clock)
    bob = store.create(BOB)
    ids = []
    for _ in range(6):
        clock.now += 1
        ids.append(store.create(ALICE))
    assert store.get(ids[0]) is None
    assert all(store.get(sid) is not None for sid in ids[1:])
    assert store.get(bob) is not None  # another account is not touched


@pytest.mark.parametrize("kind", ["sqlite", "memory"])
def test_the_store_keeps_at_most_max_sessions_the_oldest_goes(kind, path):
    clock = Clock()
    store = (sqlite_store(path, clock, max_sessions=3) if kind == "sqlite"
             else SessionStore(clock=clock, max_sessions=3))
    ids = []
    for n in range(4):
        clock.now += 1
        ids.append(store.create(AuthUser(id=f"id-{n}", email=f"u{n}@test.co", email_confirmed=True)))
    assert len(store) == 3 and store.get(ids[0]) is None
    assert all(store.get(sid) is not None for sid in ids[1:])


def test_expired_sessions_are_swept_when_a_new_one_is_created(path):
    clock = Clock()
    store = sqlite_store(path, clock)
    store.create(BOB)
    clock.now += 13 * HOUR
    store.create(ALICE)
    assert [r[1] for r in rows(path)] == ["id-alice"]


# ---------------------------------------------------------------- ending sessions


@pytest.mark.parametrize("kind", ["sqlite", "memory"])
def test_destroy_ends_one_session_and_destroy_user_ends_an_account(kind, path):
    clock = Clock()
    store = both_stores(kind, path, clock)
    a1, a2, b = store.create(ALICE), store.create(ALICE), store.create(BOB)
    removed = store.destroy(a1)
    assert removed is not None and removed.user_id == "id-alice"
    assert store.get(a1) is None and store.destroy(a1) is None and store.destroy(None) is None
    assert store.destroy_user("id-alice") == 1
    assert store.get(a2) is None and store.get(b) is not None
    assert store.destroy_user("id-alice") == 0


# ---------------------------------------------------------------- the file itself


def test_a_file_with_another_user_version_is_refused_and_left_untouched(path):
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE other (x TEXT)")
        conn.execute("INSERT INTO other VALUES ('keep me')")
        conn.execute("PRAGMA user_version = 7")
    before = path.read_bytes()
    with pytest.raises(SessionStoreError):
        SQLiteSessionStore(path, clock=Clock())
    assert path.read_bytes() == before


def test_a_file_with_tables_but_no_version_is_refused(path):
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE other (x TEXT)")
    with pytest.raises(SessionStoreError):
        SQLiteSessionStore(path, clock=Clock())


def test_secure_delete_is_on_for_every_connection(path):
    store = sqlite_store(path, Clock())
    conn = store._open()
    try:
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    finally:
        conn.close()


def test_a_onedrive_path_is_refused(tmp_path):
    with pytest.raises(UnsafeDatabasePathError):
        SQLiteSessionStore(tmp_path / "OneDrive" / "sessions.db", clock=Clock())
