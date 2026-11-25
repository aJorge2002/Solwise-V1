"""Receivables and payables reports need documents.db v4 and sources.db v3 (2026-10-19): both upgrade in place, keep every saved row,
and refuse a version they do not know. Synthetic files only."""
import sqlite3
from contextlib import closing

import pytest

from gambit.documents_store import DocumentStore, DocumentStoreError
from gambit.sources_store import SourceStore

_DOCS_V3 = """CREATE TABLE documents (doc_id TEXT PRIMARY KEY CHECK (length(doc_id) >= 16), owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    kind TEXT NOT NULL CHECK (kind IN ('pipeline', 'targets', 'cashflow', 'stock')), label TEXT NOT NULL, source_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL, report_json TEXT NOT NULL) STRICT;
    CREATE INDEX documents_by_owner ON documents (owner_id, kind, created_at);
    CREATE TRIGGER documents_are_written_once BEFORE UPDATE ON documents BEGIN SELECT RAISE(ABORT, 'a saved report is never changed'); END;
    INSERT INTO documents VALUES ('abcdefghijklmnopq', 'alice', 'stock', 'old stock', 'x', '2026-10-01', '{"a":1}'); PRAGMA user_version = 3;"""
_SOURCES_V2 = """CREATE TABLE sources (owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    report_kind TEXT NOT NULL CHECK (report_kind IN ('sales', 'pl', 'balance', 'pipeline', 'targets', 'cashflow', 'stock')),
    report_id TEXT NOT NULL CHECK (length(report_id) >= 8), filename TEXT NOT NULL, sheet_index INTEGER NOT NULL, data BLOB NOT NULL,
    options_json TEXT NOT NULL, assumptions_json TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (owner_id, report_kind, report_id)) STRICT;
    INSERT INTO sources VALUES ('alice', 'stock', 'abcdefgh', 's.csv', 0, x'0102', '{}', '[]', '2026-10-01'); PRAGMA user_version = 2;"""


def make(path, script):
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(script)


def test_a_v3_documents_store_upgrades_keeps_its_reports_and_accepts_aging_reports(tmp_path):
    path = tmp_path / "documents.db"
    make(path, _DOCS_V3)
    store = DocumentStore(path)
    assert store.get("alice", "abcdefghijklmnopq")["report"] == {"a": 1}
    ar = store.save("alice", "receivables", "Debtors", "y", {"currency": "USD"})
    ap = store.save("alice", "payables", "Creditors", "z", {"currency": "USD"})
    assert store.get("alice", ar)["kind"] == "receivables" and store.get("alice", ap)["kind"] == "payables"
    assert store.get("bob", ar) is None
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4
    with pytest.raises(sqlite3.IntegrityError), closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE documents SET label = 'x'")


def test_a_v2_sources_store_upgrades_keeps_its_cells_and_accepts_aging_reports(tmp_path):
    path = tmp_path / "sources.db"
    make(path, _SOURCES_V2)
    store = SourceStore(path)
    assert store.get("alice", "stock", "abcdefgh").data == b"\x01\x02"
    store.save("alice", "receivables", "agingrep1", filename="ar.csv", sheet_index=0, data=b"a,b", options_json="{}", assumptions_json="[]")
    assert store.get("alice", "receivables", "agingrep1").data == b"a,b" and store.get("bob", "receivables", "agingrep1") is None
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3


def test_an_unknown_kind_is_still_refused(tmp_path):
    with pytest.raises(ValueError):
        DocumentStore(tmp_path / "documents.db").save("alice", "invoices", "x", "y", {})


def test_a_documents_store_from_the_future_is_left_untouched(tmp_path):
    path = tmp_path / "documents.db"
    make(path, "CREATE TABLE other (a TEXT); PRAGMA user_version = 5;")
    before = path.read_bytes()
    with pytest.raises(DocumentStoreError):
        DocumentStore(path)
    assert path.read_bytes() == before
