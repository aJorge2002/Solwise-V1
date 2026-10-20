"""Stock reports are stored beside the other documents (documents.db v3) with their cells (sources.db v2). An older file is upgraded in
place, every saved report is kept, and a file this code does not understand is refused untouched."""
import sqlite3
from contextlib import closing

import pytest

from gambit.documents_store import DocumentStore, DocumentStoreError
from gambit.sources_store import SourceStore, SourceStoreError

_DOCS_V2 = """CREATE TABLE documents (doc_id TEXT PRIMARY KEY CHECK (length(doc_id) >= 16), owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    kind TEXT NOT NULL CHECK (kind IN ('pipeline', 'targets', 'cashflow')), label TEXT NOT NULL, source_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL, report_json TEXT NOT NULL) STRICT;
    CREATE INDEX documents_by_owner ON documents (owner_id, kind, created_at);
    CREATE TRIGGER documents_are_written_once BEFORE UPDATE ON documents BEGIN SELECT RAISE(ABORT, 'a saved report is never changed'); END;
    INSERT INTO documents VALUES ('abcdefghijklmnopq', 'alice', 'cashflow', 'old cash', 'x', '2026-10-01', '{"a":1}'); PRAGMA user_version = 2;"""

_SOURCES_V1 = """CREATE TABLE sources (owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    report_kind TEXT NOT NULL CHECK (report_kind IN ('sales', 'pl', 'balance', 'pipeline', 'targets', 'cashflow')),
    report_id TEXT NOT NULL CHECK (length(report_id) >= 8), filename TEXT NOT NULL, sheet_index INTEGER NOT NULL, data BLOB NOT NULL,
    options_json TEXT NOT NULL, assumptions_json TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (owner_id, report_kind, report_id)) STRICT;
    INSERT INTO sources VALUES ('alice', 'sales', 'abcdefgh', 's.csv', 0, x'0102', '{}', '[]', '2026-10-01'); PRAGMA user_version = 1;"""


def make(path, script):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(script)


def test_a_fresh_documents_store_accepts_stock_reports_and_keeps_them_owner_scoped(tmp_path):
    store = DocumentStore(tmp_path / "documents.db")
    doc_id = store.save("alice", "stock", "Warehouse", "sha", {"currency": "USD"})
    assert store.get("alice", doc_id)["kind"] == "stock" and store.get("bob", doc_id) is None
    assert [r["kind"] for r in store.list_reports("alice", "stock")] == ["stock"]
    assert store.delete("bob", doc_id) is False and store.delete("alice", doc_id) is True and store.get("alice", doc_id) is None


def test_a_documents_file_from_before_stock_is_upgraded_in_place_and_keeps_its_reports(tmp_path):
    path = tmp_path / "documents.db"
    make(path, _DOCS_V2)
    store = DocumentStore(path)
    assert store.get("alice", "abcdefghijklmnopq")["report"] == {"a": 1}
    new_id = store.save("alice", "stock", "Warehouse", "y", {"currency": "GBP"})
    assert store.get("alice", new_id)["kind"] == "stock"
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4   # v4 (2026-10-19) adds receivables and payables
    with pytest.raises(sqlite3.IntegrityError), closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE documents SET label = 'x'")                    # a saved report is still never changed


def test_an_unknown_documents_version_is_refused_and_left_untouched(tmp_path):
    path = tmp_path / "documents.db"
    make(path, "CREATE TABLE other (a TEXT); INSERT INTO other VALUES ('keep'); PRAGMA user_version = 99;")
    before = path.read_bytes()
    with pytest.raises(DocumentStoreError):
        DocumentStore(path)
    assert path.read_bytes() == before


def test_a_sources_file_from_before_stock_is_upgraded_in_place_and_keeps_its_cells(tmp_path):
    path = tmp_path / "sources.db"
    make(path, _SOURCES_V1)
    store = SourceStore(path)
    assert store.get("alice", "sales", "abcdefgh").data == b"\x01\x02"
    store.save("alice", "stock", "stockrpt1", filename="stock.xlsx", sheet_index=0, data=b"a,b", options_json="{}", assumptions_json="[]")
    assert store.get("alice", "stock", "stockrpt1").data == b"a,b" and store.get("bob", "stock", "stockrpt1") is None
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3   # v3 (2026-10-19) adds receivables and payables


def test_a_fresh_sources_store_accepts_stock_and_deletes_with_the_report(tmp_path):
    store = SourceStore(tmp_path / "sources.db")
    store.save("alice", "stock", "stockrpt1", filename="s.csv", sheet_index=0, data=b"x", options_json="{}", assumptions_json="[]")
    assert store.delete("alice", "stock", "stockrpt1") is True and store.get("alice", "stock", "stockrpt1") is None


def test_an_unknown_sources_version_is_still_refused_and_left_untouched(tmp_path):
    path = tmp_path / "sources.db"
    make(path, "CREATE TABLE other (a TEXT); INSERT INTO other VALUES ('keep'); PRAGMA user_version = 99;")
    before = path.read_bytes()
    with pytest.raises(SourceStoreError):
        SourceStore(path)
    assert path.read_bytes() == before
