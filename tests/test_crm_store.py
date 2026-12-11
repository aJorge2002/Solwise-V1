"""crm.db store (project 1, 2026-11-22): schema v1, pragmas, refusing foreign files."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from gambit.crm.store import TABLES, CrmStore, CrmStoreError


def test_new_file_gets_current_schema(tmp_path):
    store = CrmStore(tmp_path / "crm.db")
    with closing(store.connect()) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 19   # v14: first run (2026-11-27)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert set(TABLES) <= names
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
    assert len(TABLES) == 72   # v14: agency_onboarding; v16: results_drafts (2026-11-27)


def test_reopen_keeps_data(tmp_path):
    store = CrmStore(tmp_path / "crm.db")
    with closing(store.connect()) as conn:
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('A', 'agency', 'now')")
    again = CrmStore(tmp_path / "crm.db")
    with closing(again.connect()) as conn:
        assert conn.execute("SELECT name FROM agencies").fetchone()[0] == "A"


def test_foreign_file_refused_unchanged(tmp_path):
    path = tmp_path / "other.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE x (a)")
        conn.execute("PRAGMA user_version = 7")
        conn.commit()
    before = path.read_bytes()
    with pytest.raises(CrmStoreError):
        CrmStore(path)
    assert path.read_bytes() == before


def test_env_var_path(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMBIT_CRM_DB_PATH", str(tmp_path / "a.db"))
    assert CrmStore().path.name == "a.db"


def test_enum_checks(tmp_path):
    store = CrmStore(tmp_path / "crm.db")
    with closing(store.connect()) as conn:
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('A', 'agency', 'now')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO client_accounts (agency_id, name, phase, phase_started_at, created_at, updated_at) "
                         "VALUES (1, 'C', 'build', 'now', 'now', 'now')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('B', 'reseller', 'now')")
