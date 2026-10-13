"""BS-2: saved balance sheet reports are private, written once, and deleted by their owner."""

import sqlite3

import pytest

from gambit.balance_store import MAX_REPORTS_PER_OWNER, BalanceLimitReached, BalanceStore, BalanceStoreError

REPORT = {"schema_version": "x", "status": "ready", "dates": []}


@pytest.fixture
def store(tmp_path):
    return BalanceStore(tmp_path / "balance.db")


def test_a_saved_report_round_trips_for_its_owner_only(store):
    report_id = store.save("alice", "Harbor", "a" * 64, REPORT)
    assert store.get("alice", report_id)["report"] == REPORT
    assert store.get("bob", report_id) is None          # another account's id finds nothing
    assert store.list_reports("bob") == [] and [r["report_id"] for r in store.list_reports("alice")] == [report_id]


def test_a_report_can_never_be_changed(store, tmp_path):
    report_id = store.save("alice", "Harbor", "a" * 64, REPORT)
    with sqlite3.connect(tmp_path / "balance.db") as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE balance_reports SET label = 'x' WHERE report_id = ?", (report_id,))


def test_only_the_owner_can_delete(store):
    report_id = store.save("alice", "Harbor", "a" * 64, REPORT)
    assert store.delete("bob", report_id) is False and store.get("alice", report_id) is not None
    assert store.delete("alice", report_id) is True and store.get("alice", report_id) is None


def test_an_owner_id_is_required_and_the_limit_is_per_owner(store):
    with pytest.raises(ValueError):
        store.save("", "x", "a" * 64, REPORT)
    for _ in range(MAX_REPORTS_PER_OWNER):
        store.save("alice", "x", "a" * 64, REPORT)
    with pytest.raises(BalanceLimitReached):
        store.save("alice", "x", "a" * 64, REPORT)
    store.save("bob", "x", "a" * 64, REPORT)


def test_a_foreign_database_is_refused_untouched(tmp_path):
    path = tmp_path / "other.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE t (a)")
    with pytest.raises(BalanceStoreError):
        BalanceStore(path)
