"""Report chat storage (D4, design D6, approved): chat.db keeps the last 20 messages per report, owner-only, deleted
with the report. MOCKED: nothing; a temp SQLite file per test. Synthetic text only."""

from __future__ import annotations

import os
import sqlite3

import pytest

from gambit.db.connection import UnsafeDatabasePathError
from gambit.insights.chat_store import CHAT_DB_PATH_ENV_VAR, ChatStore, ChatStoreError

ALICE, BOB = "id-alice@test.co", "id-bob@test.co"


@pytest.fixture
def path(tmp_path):
    return tmp_path / "chat.db"


def test_the_test_suite_never_touches_the_real_chat_db():
    assert os.environ.get(CHAT_DB_PATH_ENV_VAR)  # tests/conftest.py points it at a throw-away folder
    assert "private-dbs" in os.environ[CHAT_DB_PATH_ENV_VAR]


def test_an_exchange_round_trips_across_two_instances(path):
    ChatStore(path).add_exchange(ALICE, "rep1", "Why did margin fall?", '{"status": "answered"}', "key1")
    rows = ChatStore(path).history(ALICE, "rep1")
    assert [(r["role"], r["body"]) for r in rows] == [("owner", "Why did margin fall?"), ("solwise", '{"status": "answered"}')]
    assert rows[1]["question_key"] == "key1" and rows[0]["question_key"] is None
    assert ChatStore(path).find_answer(ALICE, "rep1", "key1") == '{"status": "answered"}'
    assert ChatStore(path).find_answer(ALICE, "rep1", "other") is None


def test_only_the_newest_twenty_rows_are_kept_per_report(path):
    store = ChatStore(path)
    for n in range(21):
        store.add_exchange(ALICE, "rep1", f"question {n}", f"answer {n}", f"key{n}")
    store.add_exchange(ALICE, "rep2", "other report", "kept", "k")
    rows = store.history(ALICE, "rep1")
    assert len(rows) == 20
    assert rows[0]["body"] == "question 11" and rows[-1]["body"] == "answer 20"
    assert store.find_answer(ALICE, "rep1", "key0") is None
    assert len(store.history(ALICE, "rep2")) == 2


def test_bob_never_sees_or_touches_alices_messages(path):
    store = ChatStore(path)
    store.add_exchange(ALICE, "rep1", "Alice question", "Alice answer", "key1")
    assert store.history(BOB, "rep1") == []
    assert store.find_answer(BOB, "rep1", "key1") is None
    assert store.delete_for_report(BOB, "rep1") == 0
    store.add_exchange(BOB, "rep1", "Bob question", "Bob answer", "key1")  # same report id, another account
    assert [r["body"] for r in store.history(ALICE, "rep1")] == ["Alice question", "Alice answer"]
    assert [r["body"] for r in store.history(BOB, "rep1")] == ["Bob question", "Bob answer"]
    assert store.find_answer(BOB, "rep1", "key1") == "Bob answer"


def test_deleting_a_reports_conversation_leaves_no_trace_in_the_file(path):
    store = ChatStore(path)
    marker = "ZZQCHATMARKERZZ"
    store.add_exchange(ALICE, "rep1", f"question {marker}", f"answer {marker}", "key1")
    store.add_exchange(ALICE, "rep2", "keep me", "kept", "key2")
    assert marker.encode() in path.read_bytes()
    assert store.delete_for_report(ALICE, "rep1") == 2
    assert marker.encode() not in path.read_bytes()  # secure_delete overwrites the freed pages
    assert store.history(ALICE, "rep1") == [] and len(store.history(ALICE, "rep2")) == 2


def test_every_connection_has_secure_delete_on(path):
    store = ChatStore(path)
    conn = store._open()
    try:
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    finally:
        conn.close()


def test_a_file_that_is_not_a_chat_store_is_refused_untouched(path):
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE other (x)")
        conn.execute("PRAGMA user_version = 7")
    before = path.read_bytes()
    with pytest.raises(ChatStoreError):
        ChatStore(path)
    assert path.read_bytes() == before


def test_a_onedrive_location_is_refused(tmp_path):
    with pytest.raises(UnsafeDatabasePathError):
        ChatStore(tmp_path / "OneDrive" / "chat.db")


def test_an_owner_id_is_required(path):
    store = ChatStore(path)
    with pytest.raises(ValueError):
        store.add_exchange("", "rep1", "q", "a", "k")
    with pytest.raises(ValueError):
        store.history("  ", "rep1")
