"""Sol's consent and history in chat.db (spec section 3.7): owner-only, last 20 messages, additive v1 to v2 migration."""

from __future__ import annotations

import sqlite3

import pytest

from gambit.insights.chat_store import ChatStore, ChatStoreError

ALICE, BOB = "id-alice", "id-bob"
V1 = (
    "CREATE TABLE chat_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id TEXT NOT NULL CHECK (length(owner_id) > 0), "
    "report_id TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('owner', 'solwise')), body TEXT NOT NULL, question_key TEXT, "
    "created_at TEXT NOT NULL); CREATE INDEX chat_by_report ON chat_messages (owner_id, report_id, id); PRAGMA user_version = 1;"
)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "chat.db"


def test_consent_is_per_account_and_versioned(path):
    store = ChatStore(path)
    assert store.sol_consent(ALICE) is False
    store.accept_sol_consent(ALICE, 1)
    assert store.sol_consent(ALICE) is True and store.sol_consent(BOB) is False
    assert store.sol_consent(ALICE, 2) is False  # a newer notice needs a new yes


def test_history_is_owner_only_oldest_first_and_capped_at_twenty_rows(path):
    store = ChatStore(path)
    for n in range(12):
        store.add_sol_exchange(ALICE, f"q{n}", f"a{n}", "")
    store.add_sol_exchange(BOB, "bob q", "bob a", "")
    rows = store.sol_history(ALICE)
    assert len(rows) == 20 and rows[0]["body"] == "q2" and rows[-1]["body"] == "a11"
    assert [r["role"] for r in rows[:2]] == ["owner", "sol"]
    assert [r["body"] for r in store.sol_history(BOB)] == ["bob q", "bob a"]


def test_a_saved_answer_is_found_by_key_for_that_owner_only(path):
    store = ChatStore(path)
    store.add_sol_exchange(ALICE, "q", "a", "k1")
    assert store.find_sol_answer(ALICE, "k1") == "a"
    assert store.find_sol_answer(BOB, "k1") is None
    assert store.find_sol_answer(ALICE, "") is None


def test_clearing_removes_the_conversation_and_leaves_no_trace_in_the_file(path):
    store = ChatStore(path)
    marker = "ZZSOLMARKERZZ"
    store.add_sol_exchange(ALICE, f"q {marker}", f"a {marker}", "k")
    store.add_sol_exchange(BOB, "keep", "kept", "k2")
    assert marker.encode() in path.read_bytes()
    assert store.clear_sol(ALICE) == 2
    assert marker.encode() not in path.read_bytes()
    assert store.sol_history(ALICE) == [] and len(store.sol_history(BOB)) == 2


def test_a_new_file_is_version_2(path):
    ChatStore(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2


def test_a_version_1_file_is_migrated_and_keeps_its_report_chat(path):
    with sqlite3.connect(path) as conn:
        conn.executescript(V1)
        conn.execute("INSERT INTO chat_messages (owner_id, report_id, role, body, created_at) VALUES ('id-alice', 'r1', 'owner', 'hello', 'now')")
    store = ChatStore(path)
    assert [r["body"] for r in store.history(ALICE, "r1")] == ["hello"]
    store.add_sol_exchange(ALICE, "q", "a", "")
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2


def test_a_version_1_file_with_an_extra_table_is_refused_untouched(path):
    with sqlite3.connect(path) as conn:
        conn.executescript(V1)
        conn.execute("CREATE TABLE other (x)")
    before = path.read_bytes()
    with pytest.raises(ChatStoreError):
        ChatStore(path)
    assert path.read_bytes() == before
