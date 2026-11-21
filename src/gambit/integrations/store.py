"""Calendar connections store (2026-10-20): ``integrations.db`` beside the other databases (``GAMBIT_INTEGRATIONS_DB_PATH``).

Per owner and provider: the account name shown as "Connected as", the access and refresh tokens SEALED with Fernet
(``GAMBIT_INTEGRATIONS_KEY``; the file and its backups hold no usable token), when they expire, and the last refresh. Also a
cache of the owner's provider events for the window last refreshed (title, times, a link), the Calendly booking links, and
which Solwise events were added to Google (so a second press updates instead of adding twice). Every query filters by owner;
disconnecting deletes the tokens and everything cached for that provider. ``secure_delete`` is on. Version 1."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Callable, Iterable
from contextlib import closing
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from gambit.db.connection import default_db_path, resolve_db_path
from gambit.insights.ledger import utc_now_text
from gambit.integrations.providers import External, Tokens

DB_FILENAME = "integrations.db"
DB_PATH_ENV_VAR = "GAMBIT_INTEGRATIONS_DB_PATH"
SCHEMA_VERSION = 2
_SCHEMA_V1 = """
CREATE TABLE connections (
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    provider TEXT NOT NULL CHECK (provider IN ('google', 'calendly')),
    account TEXT NOT NULL DEFAULT '',
    access_sealed TEXT NOT NULL,
    refresh_sealed TEXT,
    expires_at INTEGER NOT NULL,
    user_uri TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', 'reconnect')),
    connected_at TEXT NOT NULL,
    refreshed_at TEXT NOT NULL DEFAULT '',
    window_from TEXT NOT NULL DEFAULT '',
    window_to TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (owner_id, provider)
);
CREATE TABLE external_events (
    owner_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    start_utc TEXT NOT NULL DEFAULT '',
    end_utc TEXT NOT NULL DEFAULT '',
    all_day INTEGER NOT NULL DEFAULT 0,
    date TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (owner_id, provider, external_id)
);
CREATE TABLE booking_links (
    owner_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    minutes INTEGER,
    PRIMARY KEY (owner_id, position)
);
CREATE TABLE pushed (
    owner_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    pushed_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, event_id, provider)
);
PRAGMA user_version = 1;
"""
# Version 2 (2026-11-21, owner approved): the outreach tab's Gmail connection ('gmail' provider, gmail.send scope only).
_SCHEMA = _SCHEMA_V1.replace("provider IN ('google', 'calendly')", "provider IN ('google', 'calendly', 'gmail')").replace(
    "PRAGMA user_version = 1;", f"PRAGMA user_version = {SCHEMA_VERSION};")
_CONNECTIONS_V2 = (_SCHEMA.split("CREATE TABLE external_events")[0].replace("CREATE TABLE connections", "CREATE TABLE connections_v2")
                   .strip().rstrip(";"))
_TABLES = {"connections", "external_events", "booking_links", "pushed"}


class IntegrationsStoreError(Exception):
    """Not a store this code understands, or a token that the key cannot open. Nothing is changed."""


def fingerprint(event: dict[str, Any]) -> str:
    """What Google was given for a Solwise event; when it differs, the page offers "Update on Google"."""
    keys = ("title", "date", "start_time", "end_time", "all_day", "timezone", "notes")
    return hashlib.sha256(json.dumps({k: event.get(k) for k in keys}, sort_keys=True).encode()).hexdigest()


def _owner(owner_id: object) -> str:
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise ValueError("An owner id is required.")
    return owner_id


class IntegrationsStore:
    def __init__(self, key: str, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text) -> None:
        self._fernet = Fernet(key.encode("ascii"))
        chosen = path or os.environ.get(DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name(DB_FILENAME))
        self._clock = clock
        with closing(self._open()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if version == 0 and not tables:
                conn.executescript("BEGIN;\n" + _SCHEMA + "\nCOMMIT;")
            elif version == 1 and _TABLES <= tables:
                self._migrate_v1(conn)
            elif version != SCHEMA_VERSION or not _TABLES <= tables:
                raise IntegrationsStoreError(f"This file is not a Solwise integrations store (version {version}). It was not changed.")

    @staticmethod
    def _migrate_v1(conn: sqlite3.Connection) -> None:
        """v1 -> v2: rebuild ``connections`` so 'gmail' is allowed. Forward only, one transaction, rows kept as they were."""
        conn.execute("BEGIN IMMEDIATE")
        try:
            if conn.execute("PRAGMA user_version").fetchone()[0] == 1:
                conn.execute(_CONNECTIONS_V2)
                conn.execute("INSERT INTO connections_v2 SELECT * FROM connections")
                conn.execute("DROP TABLE connections")
                conn.execute("ALTER TABLE connections_v2 RENAME TO connections")
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    def _seal(self, text: str | None) -> str | None:
        return None if text is None else self._fernet.encrypt(text.encode()).decode("ascii")

    def _unseal(self, text: str | None) -> str | None:
        if text is None:
            return None
        try:
            return self._fernet.decrypt(text.encode("ascii")).decode()
        except InvalidToken:
            raise IntegrationsStoreError("A saved calendar token could not be opened with this server's key.") from None

    # connections
    def save_connection(self, owner_id: str, provider: str, tokens: Tokens) -> None:
        owner, now = _owner(owner_id), self._clock()
        with closing(self._open()) as conn:
            conn.execute(
                "INSERT INTO connections (owner_id, provider, account, access_sealed, refresh_sealed, expires_at, user_uri, status, "
                "connected_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'ok', ?) ON CONFLICT (owner_id, provider) DO UPDATE SET "
                "account = excluded.account, access_sealed = excluded.access_sealed, "
                "refresh_sealed = COALESCE(excluded.refresh_sealed, connections.refresh_sealed), expires_at = excluded.expires_at, "
                "user_uri = excluded.user_uri, status = 'ok', connected_at = excluded.connected_at",
                (owner, provider, tokens.account, self._seal(tokens.access), self._seal(tokens.refresh), tokens.expires_at,
                 tokens.user_uri, now))

    def update_tokens(self, owner_id: str, provider: str, tokens: Tokens) -> None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("UPDATE connections SET access_sealed = ?, refresh_sealed = COALESCE(?, refresh_sealed), expires_at = ?, "
                         "status = 'ok' WHERE owner_id = ? AND provider = ?",
                         (self._seal(tokens.access), self._seal(tokens.refresh), tokens.expires_at, owner, provider))

    def mark_reconnect(self, owner_id: str, provider: str) -> None:
        with closing(self._open()) as conn:
            conn.execute("UPDATE connections SET status = 'reconnect' WHERE owner_id = ? AND provider = ?", (_owner(owner_id), provider))

    def connection(self, owner_id: str, provider: str) -> dict[str, Any] | None:
        """The connection without its tokens (what pages show)."""
        with closing(self._open()) as conn:
            row = conn.execute("SELECT provider, account, expires_at, user_uri, status, connected_at, refreshed_at, window_from, "
                               "window_to FROM connections WHERE owner_id = ? AND provider = ?", (_owner(owner_id), provider)).fetchone()
        return dict(row) if row else None

    def tokens(self, owner_id: str, provider: str) -> Tokens | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT access_sealed, refresh_sealed, expires_at, account, user_uri FROM connections "
                               "WHERE owner_id = ? AND provider = ?", (_owner(owner_id), provider)).fetchone()
        if row is None:
            return None
        return Tokens(self._unseal(row["access_sealed"]) or "", self._unseal(row["refresh_sealed"]), row["expires_at"],
                      row["account"], row["user_uri"])

    def disconnect(self, owner_id: str, provider: str) -> bool:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            found = conn.execute("DELETE FROM connections WHERE owner_id = ? AND provider = ?", (owner, provider)).rowcount
            conn.execute("DELETE FROM external_events WHERE owner_id = ? AND provider = ?", (owner, provider))
            conn.execute("DELETE FROM pushed WHERE owner_id = ? AND provider = ?", (owner, provider))
            if provider == "calendly":
                conn.execute("DELETE FROM booking_links WHERE owner_id = ?", (owner,))
            conn.execute("COMMIT")
        return bool(found)

    # cached events and links
    def replace_events(self, owner_id: str, provider: str, items: Iterable[External], window_from: str, window_to: str) -> int:
        owner, now = _owner(owner_id), self._clock()
        rows = list(items)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM external_events WHERE owner_id = ? AND provider = ?", (owner, provider))
            conn.executemany("INSERT OR IGNORE INTO external_events (owner_id, provider, external_id, title, start_utc, end_utc, all_day, "
                             "date, end_date, link) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             [(owner, provider, e.external_id, e.title, e.start_utc, e.end_utc, int(e.all_day), e.date, e.end_date, e.link)
                              for e in rows])
            conn.execute("UPDATE connections SET refreshed_at = ?, window_from = ?, window_to = ? WHERE owner_id = ? AND provider = ?",
                         (now, window_from, window_to, owner, provider))
            conn.execute("COMMIT")
        return len(rows)

    def events(self, owner_id: str) -> list[dict[str, Any]]:
        with closing(self._open()) as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM external_events WHERE owner_id = ? ORDER BY start_utc, date",
                                                  (_owner(owner_id),)).fetchall()]

    def replace_links(self, owner_id: str, links: list[dict[str, Any]]) -> None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM booking_links WHERE owner_id = ?", (owner,))
            conn.executemany("INSERT INTO booking_links (owner_id, position, name, url, minutes) VALUES (?, ?, ?, ?, ?)",
                             [(owner, i, l["name"], l["url"], l.get("minutes")) for i, l in enumerate(links)])
            conn.execute("COMMIT")

    def links(self, owner_id: str) -> list[dict[str, Any]]:
        with closing(self._open()) as conn:
            return [dict(r) for r in conn.execute("SELECT name, url, minutes FROM booking_links WHERE owner_id = ? ORDER BY position",
                                                  (_owner(owner_id),)).fetchall()]

    # Solwise events added to Google
    def pushed(self, owner_id: str, event_id: str, provider: str = "google") -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT external_id, fingerprint, pushed_at FROM pushed WHERE owner_id = ? AND event_id = ? AND provider = ?",
                               (_owner(owner_id), event_id, provider)).fetchone()
        return dict(row) if row else None

    def record_push(self, owner_id: str, event_id: str, external_id: str, print_: str, provider: str = "google") -> None:
        with closing(self._open()) as conn:
            conn.execute("INSERT INTO pushed (owner_id, event_id, provider, external_id, fingerprint, pushed_at) VALUES (?, ?, ?, ?, ?, ?) "
                         "ON CONFLICT (owner_id, event_id, provider) DO UPDATE SET external_id = excluded.external_id, "
                         "fingerprint = excluded.fingerprint, pushed_at = excluded.pushed_at",
                         (_owner(owner_id), event_id, provider, external_id, print_, self._clock()))

    def forget_push(self, owner_id: str, event_id: str, provider: str = "google") -> None:
        with closing(self._open()) as conn:
            conn.execute("DELETE FROM pushed WHERE owner_id = ? AND event_id = ? AND provider = ?", (_owner(owner_id), event_id, provider))

    def delete_owner(self, owner_id: str) -> None:
        owner = _owner(owner_id)
        with closing(self._open()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            for table in _TABLES:
                conn.execute(f"DELETE FROM {table} WHERE owner_id = ?", (owner,))
            conn.execute("COMMIT")
