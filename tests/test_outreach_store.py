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


# ---- quick delete (2026-11-22)
def test_delete_run_keeps_sends_and_suppressions(store):
    run, pid, did = seeded(store)
    store.set_draft("alice", did, status="accepted")
    assert store.claim_send("alice", did, "key-del")
    store.finish_send("alice", did, status="sent", message_id="m", provider="outbox")
    store.suppress("alice", "x@y.example", "unsubscribe")
    store.update_run("alice", run, status="done")
    assert store.delete_run("alice", run) is True
    assert store.run("alice", run) is None and store.drafts("alice", run) == [] and store.prospects("alice", run) == []
    assert store.contacted("alice", "vendors@valleypm.example") and store.is_suppressed("alice", "x@y.example")


def test_delete_run_is_owner_scoped_and_refuses_running(store):
    run = store.create_run("alice", INPUTS)
    assert store.delete_run("alice", run) is False           # still running
    store.update_run("alice", run, status="done")
    assert store.delete_run("bob", run) is False and store.run("alice", run) is not None
    assert store.delete_run("alice", run) is True


def test_delete_all_runs(store):
    for _ in range(3):
        r = store.create_run("alice", INPUTS)
        store.update_run("alice", r, status="done")
    running = store.create_run("alice", INPUTS)
    store.create_run("bob", INPUTS)
    assert store.delete_all_runs("alice") == 3
    assert [r["id"] for r in store.runs("alice")] == [running] and len(store.runs("bob")) == 1


# ---- version 2 (2026-11-22): website profile, fit score, live events
def test_v1_file_migrates_to_v2(tmp_path):
    import sqlite3 as sq
    from gambit.outreach import store as s
    path = tmp_path / "old.db"
    with sq.connect(path) as conn:
        conn.executescript(s._SCHEMA_V1)
        conn.execute("INSERT INTO sender_profiles (owner_id, updated_at) VALUES ('alice', 'now')")
    st = OutreachStore(path)
    with sq.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == s.SCHEMA_VERSION
    assert st.sender("alice")["website"] == "" and st.sender("alice")["profile"] == {}


def test_profile_and_events(store):
    store.save_sender("alice", business_name="B", sender_name="S", postal_address="P", reply_to="", facts=[], alternatives={})
    store.save_profile("alice", website="https://clearview.example/", profile={"service": "analytics", "buyer_kind": "trades"},
                       business_name="Clear View", facts=[{"id": "S1", "text": "We build dashboards.", "approved": False}])
    s = store.sender("alice")
    assert s["website"] == "https://clearview.example/" and s["profile"]["service"] == "analytics"
    assert s["business_name"] == "B" and s["facts"][0]["approved"] is False   # an existing name is kept
    store.save_profile("bob", website="https://x.example/", profile={}, business_name="X Co", facts=[])
    assert store.sender("bob")["business_name"] == "X Co"
    run = store.create_run("alice", INPUTS)
    store.add_event("alice", run, "step", "Searching Fresno")
    store.add_event("alice", run, "thought", "Looks like a fit.")
    ev = store.events("alice", run)
    assert [e["text"] for e in ev] == ["Searching Fresno", "Looks like a fit."]
    assert store.events("alice", run, after=ev[0]["seq"])[0]["kind"] == "thought"
    assert store.events("bob", run) == []
    store.update_run("alice", run, status="done")
    store.delete_run("alice", run)
    assert store.events("alice", run) == []


def test_prospect_fit_fields(store):
    run = store.create_run("alice", INPUTS)
    d = decision()
    d.fit_score, d.fit_reason = 8, "Manages four office buildings."
    pid = store.add_prospect("alice", run, "Valley Oak", "valleypm.example", "x", "fixture", d)
    p = store.prospect("alice", pid)
    assert p["fit_score"] == 8 and p["fit_reason"] == "Manages four office buildings."


def test_read_again_keeps_approved_facts(store):
    store.save_sender("alice", business_name="B", sender_name="S", postal_address="P", reply_to="",
                      facts=[{"id": "S1", "text": "Approved fact.", "approved": True}], alternatives={})
    store.save_profile("alice", website="w", profile={"service": "x"}, business_name="B",
                       facts=[{"id": "S1", "text": "New suggestion.", "approved": False},
                              {"id": "S2", "text": "Approved fact.", "approved": False}])
    facts = store.sender("alice")["facts"]
    assert [(f["text"], f["approved"]) for f in facts] == [("Approved fact.", True), ("New suggestion.", False)]
    assert [f["id"] for f in facts] == ["S1", "S2"]
    assert store.sender("alice")["profile"]["confirmed"] is False
    store.confirm_profile("alice")
    assert store.sender("alice")["profile"]["confirmed"] is True


def test_delete_refused_while_a_send_is_unresolved(store):
    run, pid, did = seeded(store)
    store.update_run("alice", run, status="done")
    store.set_draft("alice", did, status="accepted")
    store.claim_send("alice", did, "k-unres")
    store.finish_send("alice", did, status="uncertain")
    assert store.delete_run("alice", run) is False
    assert store.delete_all_runs("alice") == 0


# ---- version 3 (2026-11-23): prospect details (phone, address, background)
def test_v2_store_gains_details_column(tmp_path):
    import sqlite3 as sq
    from gambit.outreach import store as s
    path = tmp_path / "v2.db"
    with sq.connect(path) as conn:
        conn.executescript(s._SCHEMA_V1.replace("PRAGMA user_version = 1;", s._V2_CHANGES + "PRAGMA user_version = 2;"))
        conn.execute("INSERT INTO sender_profiles (owner_id, updated_at) VALUES ('alice', 'now')")
    st = OutreachStore(path)
    with sq.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4   # 2026-11-26: upgrades straight to v4 (Outreach Pro)
    assert st.sender("alice") is not None


def test_prospect_details_are_saved_and_read(store):
    from gambit.outreach.qualify import Decision
    run = store.create_run("alice", INPUTS)
    pid = store.add_prospect("alice", run, "Valley Oak", "valleyoak.example", "https://valleyoak.example", "fixture",
                             Decision(decision="skipped", reason="test"))
    assert store.prospect("alice", pid)["details"] == {}
    store.set_prospect_details("alice", pid, '{"phones": [{"value": "(559) 555-0199"}]}')
    assert store.prospect("alice", pid)["details"]["phones"][0]["value"] == "(559) 555-0199"
    assert store.prospects("alice", run)[0]["details"]["phones"][0]["value"] == "(559) 555-0199"
    store.set_prospect_details("bob", pid, '{"phones": []}')   # another owner's id changes nothing
    assert store.prospect("alice", pid)["details"]["phones"]
