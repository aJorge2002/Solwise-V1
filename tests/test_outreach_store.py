"""Outreach (2026-11-21): the owner scoped store outreach.db."""

from __future__ import annotations

import sqlite3

import pytest

from gambit.outreach.buyers import RunInputs
from gambit.outreach.qualify import Decision, EvidenceItem
from gambit.outreach.store import OutreachStore, OutreachStoreError, RunActive

INPUTS = RunInputs("window cleaning", ("Fresno",), (), "property_managers", (), "a short call", 3)


def decision(email="vendors@valleypm.example", status="qualified"):
    return Decision(decision=status, reason="ok", demand_level="fit", site_city="Fresno", contact_name="Dana Ruiz",
                    role="Facilities Manager", contact_email=email, email_status="published",
                    evidence=[EvidenceItem("R1", "site", "fixture://valleypm.example/", "Four Fresno buildings.",
                                           "2026-11-21T18:00:00Z", {"city": "Fresno"})])


@pytest.fixture
def store(tmp_path):
    return OutreachStore(tmp_path / "outreach.db")


def seeded(store, owner="alice"):
    run = store.create_run(owner, INPUTS)
    pid = store.add_prospect(owner, run, "Valley Oak", "valleypm.example", "fixture://valleypm.example/", "fixture", decision())
    did = store.add_draft(owner, run, pid, "Subject", "Body?", ["R1", "S1"], "proposed", [])
    return run, pid, did


def test_owner_isolation(store):
    run, pid, did = seeded(store)
    assert store.run("alice", run)["inputs"]["service"] == "window cleaning"
    assert store.draft("alice", did)["contact_email"] == "vendors@valleypm.example"
    assert store.draft("alice", did)["evidence"][0]["excerpt"] == "Four Fresno buildings."
    assert store.run("bob", run) is None and store.draft("bob", did) is None
    assert store.runs("bob") == [] and store.drafts("bob", run) == [] and store.prospects("bob", run) == []
    store.set_draft("bob", did, status="accepted")
    assert store.draft("alice", did)["status"] == "proposed"


def test_one_active_run(store):
    run = store.create_run("alice", INPUTS)
    with pytest.raises(RunActive):
        store.create_run("alice", INPUTS)
    store.create_run("bob", INPUTS)
    store.update_run("alice", run, status="done")
    store.create_run("alice", INPUTS)


def test_duplicate_contact_ignored(store):
    run, _, _ = seeded(store)
    again = store.add_prospect("alice", run, "Valley Oak", "valleypm.example", "x", "fixture", decision("VENDORS@valleypm.example"))
    assert again is None
    assert store.add_prospect("bob", store.create_run("bob", INPUTS), "Valley Oak", "valleypm.example", "x", "fixture", decision())


def test_claim_send_once(store):
    _, _, did = seeded(store)
    assert not store.claim_send("alice", did, "key1")  # not accepted yet
    store.set_draft("alice", did, status="accepted")
    assert store.claim_send("alice", did, "key1")
    assert store.draft("alice", did)["status"] == "submitting"
    assert not store.claim_send("alice", did, "key1")
    store.finish_send("alice", did, status="sent", message_id="<m1@x>", provider="outbox")
    assert store.draft("alice", did)["status"] == "sent"
    assert store.contacted("alice", "vendors@valleypm.example") and not store.contacted("bob", "vendors@valleypm.example")


def test_suppressions_are_per_owner(store):
    store.suppress("alice", "Vendors@valleypm.example", "unsubscribe")
    assert store.is_suppressed("alice", "vendors@valleypm.example") and not store.is_suppressed("bob", "vendors@valleypm.example")


def test_mark_interrupted(store):
    run = store.create_run("alice", INPUTS)
    assert store.mark_interrupted() == 1
    assert store.run("alice", run)["status"] == "interrupted"


def test_sender_round_trip(store):
    assert store.sender("alice") is None
    store.save_sender("alice", business_name="Clear View Windows", sender_name="Sam Lee", postal_address="1 Main St, Fresno, CA 93721",
                      reply_to="", facts=[{"id": "S1", "text": "We clean windows for 40 offices.", "approved": True}], alternatives={})
    s = store.sender("alice")
    assert s["business_name"] == "Clear View Windows" and s["facts"][0]["approved"] is True
    assert store.sender("bob") is None


def test_delete_owner_removes_all(store):
    seeded(store)
    store.suppress("alice", "a@b.example", "x")
    store.save_sender("alice", business_name="B", sender_name="S", postal_address="P", reply_to="", facts=[], alternatives={})
    seeded(store, "bob")
    store.delete_owner("alice")
    with sqlite3.connect(store.path) as conn:
        for table in ("sender_profiles", "runs", "prospects", "evidence", "drafts", "sends", "suppressions"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE owner_id = 'alice'").fetchone()[0] == 0
    assert store.runs("bob")


def test_refuses_foreign_schema(tmp_path):
    path = tmp_path / "other.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE x (a)")
    with pytest.raises(OutreachStoreError):
        OutreachStore(path)
