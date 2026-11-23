"""crm.db version 2 (project 2): messaging tables, migration from version 1."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from gambit.crm import store as store_mod
from gambit.crm.store import TABLES, CrmStore, CrmStoreError

V2_TABLES = {"agency_messaging", "messaging_accounts", "phone_numbers", "email_domains", "conversations", "messages",
             "calls", "outbox", "webhook_events", "undeliverable", "port_requests", "usage", "worker_lease",
             "unmatched_email"}


def _tables(path):
    with closing(sqlite3.connect(path)) as conn:
        return ({r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")},
                conn.execute("PRAGMA user_version").fetchone()[0])


def test_new_file_is_v2(tmp_path):
    CrmStore(tmp_path / "crm.db")
    names, version = _tables(tmp_path / "crm.db")
    assert version == store_mod.SCHEMA_VERSION and set(TABLES) <= names and V2_TABLES <= names
    assert V2_TABLES <= set(TABLES)


def test_v1_file_migrates_once_and_keeps_rows(tmp_path):
    path = tmp_path / "crm.db"
    with closing(sqlite3.connect(path)) as conn:
        for statement in store_mod.SCHEMA_V1.split(";\n"):
            if statement.strip():
                conn.execute(statement)
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('A', 'agency', 'now')")
        conn.commit()
    assert _tables(path)[1] == 1
    CrmStore(path)
    names, version = _tables(path)
    assert version == store_mod.SCHEMA_VERSION and V2_TABLES <= names
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT name FROM agencies").fetchone()[0] == "A"
    CrmStore(path)
    assert _tables(path)[1] == store_mod.SCHEMA_VERSION


def test_unknown_shape_refused(tmp_path):
    path = tmp_path / "odd.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE agencies (x)")
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    before = path.read_bytes()
    with pytest.raises(CrmStoreError):
        CrmStore(path)
    assert path.read_bytes() == before


def test_message_provider_ids_unique(tmp_path):
    store = CrmStore(tmp_path / "crm.db")
    with closing(store.connect()) as conn:
        conn.execute("INSERT INTO webhook_events (provider, event_id, kind, received_at) VALUES ('twilio', 'E1', 'sms', 'now')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO webhook_events (provider, event_id, kind, received_at) VALUES ('twilio', 'E1', 'sms', 'n')")
