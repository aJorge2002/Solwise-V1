"""crm.db version 4 (project 5): pipelines, deals, automations and their runs, review settings."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from gambit.crm import store as store_mod
from gambit.crm.store import TABLES, CrmStore

V4_TABLES = {"pipelines", "pipeline_stages", "opportunities", "workflows", "workflow_runs", "review_settings"}


def _shape(path):
    with closing(sqlite3.connect(path)) as conn:
        return ({r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")},
                conn.execute("PRAGMA user_version").fetchone()[0])


def test_new_file_is_v4(tmp_path):
    CrmStore(tmp_path / "crm.db")
    tables, version = _shape(tmp_path / "crm.db")
    assert version == store_mod.SCHEMA_VERSION and V4_TABLES <= tables and V4_TABLES <= set(TABLES)


def test_v3_file_migrates_to_v4(tmp_path):
    path = tmp_path / "crm.db"
    with closing(sqlite3.connect(path)) as conn:
        for script in (store_mod.SCHEMA_V1, store_mod._V2_CHANGES, store_mod._V3_CHANGES):
            for statement in script.split(";\n"):
                if statement.strip():
                    conn.execute(statement)
        conn.execute("PRAGMA user_version = 3")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('A', 'agency', 'now')")
        conn.commit()
    CrmStore(path)
    tables, version = _shape(path)
    assert version == store_mod.SCHEMA_VERSION and V4_TABLES <= tables
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT name FROM agencies").fetchone()[0] == "A"
