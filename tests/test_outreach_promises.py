"""What Leads promises to the people it writes to (independent test of 2026-12-23): an opt out holds for the whole agency and for good,
a first email goes once, and a draft says only what is so. Every person and business is fictional."""

from __future__ import annotations

import sqlite3

import pytest

from gambit.crm.service import CrmService
from gambit.crm.store import CrmStore
from gambit.outreach.checks import send_key
from gambit.outreach.store import OutreachStore
from test_outreach_store import seeded

ANN = "vendors@valleypm.example"


@pytest.fixture
def store(tmp_path):
    s = OutreachStore(tmp_path / "outreach.db")
    s.same_business = lambda owner: {"owner": ("staff", "agency:7"), "staff": ("owner", "agency:7"), "new": ("owner", "staff", "agency:7")}.get(owner, ())
    return s


def sent(store, who):
    run, pid, did = seeded(store, who)
    store.set_draft(who, did, status="accepted")
    assert store.claim_send(who, did, send_key(who, ANN))
    store.finish_send(who, did, status="sent")
    return did


def test_an_opt_out_covers_the_whole_agency_and_nobody_else(store):
    store.suppress("owner", ANN.upper(), "unsubscribe")
    assert store.is_suppressed("owner", ANN) and store.is_suppressed("staff", ANN) and not store.is_suppressed("bob", ANN)
    assert store.is_suppressed("new", ANN)   # someone who joins later
    assert store.unavailable_contacts("staff", {ANN, "x@other.example"}) == {ANN} and store.unavailable_contacts("bob", {ANN}) == set()


def test_an_opt_out_holds_after_the_person_who_sent_it_leaves_the_agency(store):
    store.suppress("staff", ANN, "unsubscribe")
    store.same_business = lambda owner: ("agency:7",) if owner == "owner" else ()
    assert store.is_suppressed("owner", ANN) and store.is_suppressed("staff", ANN)


def test_deleting_all_data_keeps_the_promise_and_no_address(store, tmp_path):
    sent(store, "owner")
    store.suppress("owner", "bob@elm.example", "unsubscribe")
    store.delete_owner("owner")
    assert store.is_suppressed("owner", "bob@elm.example") and store.contacted("owner", ANN)
    with sqlite3.connect(tmp_path / "outreach.db") as conn:
        everything = "\n".join(conn.iterdump())
    assert "bob@elm.example" not in everything and ANN not in everything


def test_a_colleague_is_not_sent_the_same_first_email(store):
    sent(store, "owner")
    assert store.contacted("staff", ANN) and not store.contacted("staff", ANN, by_me=True) and not store.contacted("bob", ANN)
    _, _, did = seeded(store, "staff")
    store.set_draft("staff", did, status="accepted")
    assert not store.claim_send("staff", did, send_key("staff", ANN))


def test_an_opt_out_after_the_last_check_still_stops_the_email(store):
    _, _, did = seeded(store, "owner")
    store.set_draft("owner", did, status="accepted")
    store.suppress("staff", ANN, "unsubscribe")
    assert not store.claim_send("owner", did, send_key("owner", ANN))


def test_an_email_that_did_not_go_out_may_be_tried_again(store):
    did = sent(store, "owner")
    store.finish_send("owner", did, status="uncertain")
    store.finish_send("owner", did, status="accepted")
    assert not store.contacted("owner", ANN) and store.claim_send("owner", did, send_key("owner", ANN))


def test_an_older_file_learns_its_past_opt_outs(tmp_path):
    path = tmp_path / "outreach.db"
    old = OutreachStore(path)
    sent(old, "owner")
    old.suppress("owner", "bob@elm.example", "unsubscribe")
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE do_not_email")
    new = OutreachStore(path)
    new.delete_owner("owner")
    assert new.is_suppressed("owner", "bob@elm.example") and new.contacted("owner", ANN)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 7   # going back to the code before this stays possible


def test_an_agencys_clients_are_other_businesses(tmp_path):
    crm = CrmService(CrmStore(tmp_path / "crm.db"))
    crm.create_agency("Test Agency", "owner@agency.example")
    agency = crm.memberships_for("u-owner", "owner@agency.example", True)[0]["agency_id"]
    crm.add_member(agency, "staff@agency.example", "staff")
    crm.memberships_for("u-staff", "staff@agency.example", True)
    assert crm.same_business("u-owner") == ("u-staff", f"agency:{agency}") and crm.same_business("nobody") == () and crm.same_business("") == ()
    with sqlite3.connect(tmp_path / "crm.db") as conn:
        conn.execute("UPDATE members SET role = 'client' WHERE user_id = 'u-staff'")
    assert crm.same_business("u-owner") == (f"agency:{agency}",) and crm.same_business("u-staff") == ()




def test_asking_who_sends_for_the_business_never_locks_the_file(tmp_path):
    """The app's answer may itself write (it keeps past opt outs for the agency), so it is asked before any transaction opens."""
    s = OutreachStore(tmp_path / "o.db")
    s.same_business = lambda owner: (s.cover((owner,), ("agency:9",)), ("agency:9",))[1]
    did = sent(s, "owner")
    s.suppress("owner", "bob@elm.example", "unsubscribe")
    s.finish_send("owner", did, status="uncertain")
    s.same_business = lambda owner: ("agency:9",) if owner == "later" else ()
    assert s.is_suppressed("later", "bob@elm.example") and s.contacted("later", ANN)


def test_what_was_recorded_before_the_agency_holds_after_that_person_leaves(tmp_path):
    s = OutreachStore(tmp_path / "o.db")
    s.suppress("staff", "bob@elm.example", "unsubscribe")   # alone, before any agency
    s.cover(("owner", "staff"), ("agency:7",))              # both join
    s.same_business = lambda owner: ("agency:7",)           # staff has left
    assert s.is_suppressed("owner", "bob@elm.example")
