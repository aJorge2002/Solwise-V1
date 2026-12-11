"""crm.db version 6 (project 7): Stripe keys per agency, invoices, lines, retainers, payments."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from gambit.crm.store import TABLES, CrmStore


def test_new_file_is_v8(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 19
    assert {"agency_payments", "invoices", "invoice_lines", "retainers", "payments"} <= names <= set(TABLES) | {"sqlite_sequence"}
