"""crm.db version 3 (project 4, capture): booking, forms and chat tables, client slugs, migration from version 2."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest
from agency_support import Clock, make_service, setup_two_agencies

from gambit.crm import store as store_mod
from gambit.crm.errors import Invalid
from gambit.crm.store import TABLES, CrmStore

V3_TABLES = {"calendar_people", "booking_types", "appointments", "forms", "form_submissions", "chat_sessions",
             "chat_messages"}


def _shape(path):
    with closing(sqlite3.connect(path)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        columns = {r[1] for r in conn.execute("PRAGMA table_info(client_accounts)")}
        return tables, columns, conn.execute("PRAGMA user_version").fetchone()[0]


def test_new_file_is_v3(tmp_path):
    CrmStore(tmp_path / "crm.db")
    tables, columns, version = _shape(tmp_path / "crm.db")
    assert version == store_mod.SCHEMA_VERSION and V3_TABLES <= tables and V3_TABLES <= set(TABLES) and "slug" in columns


def test_v2_file_migrates_once_and_keeps_rows(tmp_path):
    path = tmp_path / "crm.db"
    with closing(sqlite3.connect(path)) as conn:
        for script in (store_mod.SCHEMA_V1, store_mod._V2_CHANGES):
            for statement in script.split(";\n"):
                if statement.strip():
                    conn.execute(statement)
        conn.execute("PRAGMA user_version = 2")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('A', 'agency', 'now')")
        conn.execute("INSERT INTO client_accounts (agency_id, name, created_at, updated_at, phase_started_at) "
                     "VALUES (1, 'Valley Plumbing', 'now', 'now', 'now')")
        conn.commit()
    CrmStore(path)
    tables, columns, version = _shape(path)
    assert version == store_mod.SCHEMA_VERSION and V3_TABLES <= tables and "slug" in columns
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT name, slug FROM client_accounts").fetchone() == ("Valley Plumbing", "valley-plumbing")
    CrmStore(path)
    assert _shape(path)[2] == store_mod.SCHEMA_VERSION


def test_v1_file_goes_straight_to_v3(tmp_path):
    path = tmp_path / "crm.db"
    with closing(sqlite3.connect(path)) as conn:
        for statement in store_mod.SCHEMA_V1.split(";\n"):
            if statement.strip():
                conn.execute(statement)
        conn.commit()
    CrmStore(path)
    assert _shape(path)[2] == store_mod.SCHEMA_VERSION


def test_new_clients_get_a_unique_public_slug(tmp_path):
    svc = make_service(tmp_path, Clock())
    a, _b, owner, _owner_b = setup_two_agencies(svc)
    one = svc.create_client(owner, a, name="Valley Plumbing")
    two = svc.create_client(owner, a, name="Valley Plumbing!")
    assert svc.get_client(owner, a, one)["slug"] == "valley-plumbing"
    assert svc.get_client(owner, a, two)["slug"] == "valley-plumbing-2"
    svc.set_client_slug(owner, a, one, "Valley-Plumbing-Fresno")
    assert svc.get_client(owner, a, one)["slug"] == "valley-plumbing-fresno"
    with pytest.raises(Invalid):
        svc.set_client_slug(owner, a, two, "valley-plumbing-fresno")
    with pytest.raises(Invalid):
        svc.set_client_slug(owner, a, two, "b")
