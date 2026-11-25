"""crm.db version 5 (project 6): Retell key per agency, AI receptionist calls, client report settings."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from gambit.crm import store as store_mod
from gambit.crm.store import TABLES, CrmStore

V5_TABLES = {"agency_ai", "ai_calls", "client_reporting"}


def test_new_file_is_v5_and_v4_migrates(tmp_path):
    CrmStore(tmp_path / "new.db")
    with closing(sqlite3.connect(tmp_path / "new.db")) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION and V5_TABLES <= names <= set(TABLES) | {"sqlite_sequence"}
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as conn:
        for script in (store_mod.SCHEMA_V1, store_mod._V2_CHANGES, store_mod._V3_CHANGES, store_mod._V4_CHANGES):
            for statement in script.split(";\n"):
                if statement.strip():
                    conn.execute(statement)
        conn.execute("PRAGMA user_version = 4")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION
