"""The Leads call list (2026-12-13).

One queue entry per lead per workspace, however often it is added; every logged call is its own history event;
callbacks due now come first and can be cleared or moved; Do not call is held against the normalized phone number for
the workspace and enforced on the server for single and bulk additions, including when the number is on another lead or
in another search. Older stores upgrade to schema 7 in place."""

from __future__ import annotations

import sqlite3

import pytest
from test_outreach_web import OutEnv, text

from gambit.outreach import calls
from gambit.outreach.buyers import RunInputs
from gambit.outreach.details import Contact, Details
from gambit.outreach.qualify import Decision
from gambit.outreach.store import SCHEMA_VERSION, OutreachStore

INPUTS = RunInputs("AI receptionist", ("Fresno, CA",), (), "trades", (), "a demo", 5)


class Clock:
    def __init__(self, now="2026-12-13T17:00:00Z"):
        self.now = now

    def __call__(self):
        return self.now


def add_call_lead(store, owner, run_id, name, *phones):
    d = Decision("held", "needs what you sell; no email found")
    d.next_action = "Call them"
    pid = store.add_prospect(owner, run_id, name, "", "", "openstreetmap", d)
    det = Details(phones=[Contact(p, "Main", "https://www.openstreetmap.org", "map") for p in phones], lead=True)
    store.set_prospect_details(owner, pid, det.to_json())
    return pid


@pytest.fixture
def store(tmp_path):
    return OutreachStore(tmp_path / "o.db", clock=Clock())


def test_a_lead_is_listed_once_however_often_it_is_added(store):
    run = store.create_run("alice", INPUTS)
    pid = add_call_lead(store, "alice", run, "Ace Plumbing", "(559) 555-0101")
    assert store.call_add("alice", [pid]) == {"added": 1, "already": 0, "do_not_call": 0, "no_phone": 0}
    assert store.call_add("alice", [pid, pid]) == {"added": 0, "already": 1, "do_not_call": 0, "no_phone": 0}
    assert len(store.call_list("alice", "2026-12-13T17:00:00Z")) == 1
    assert store.call_add("bob", [pid])["no_phone"] == 1   # another workspace cannot list alice's lead
    assert store.call_list("bob", "2026-12-13T17:00:00Z") == []


def test_each_logged_call_is_kept_as_its_own_event(store):
    run = store.create_run("alice", INPUTS)
    store.call_add("alice", [add_call_lead(store, "alice", run, "Ace Plumbing", "559-555-0101")])
    qid = store.call_list("alice", "x")[0]["id"]
    store._clock.now = "2026-12-13T18:00:00Z"
    assert store.call_log("alice", qid, "no_answer", "rang out")
    store._clock.now = "2026-12-13T19:00:00Z"
    assert store.call_log("alice", qid, "talked", "busy, try Monday", "2026-12-15T17:30:00Z")
    entry = store.call_list("alice", "2026-12-13T20:00:00Z")[0]
    assert [h["outcome"] for h in entry["history"]] == ["talked", "no_answer"]   # newest first, both kept
    assert entry["callback_at"] == "2026-12-15T17:30:00Z" and not entry["due"]
    assert store.call_log("alice", qid, "booked")
    assert store.call_list("alice", "x") == []   # finished: off the list
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT count(*) FROM call_events WHERE queue_id = ?", (qid,)).fetchone()[0] == 3
    assert not store.call_log("alice", qid, "no_answer")   # a closed entry takes no more calls
    with pytest.raises(ValueError):
        store.call_log("alice", qid, "made-up")


def test_due_callbacks_come_first_and_can_be_cleared_or_moved(store):
    run = store.create_run("alice", INPUTS)
    a, b, c = (add_call_lead(store, "alice", run, n, f"559-555-01{i:02d}") for i, n in enumerate(("Later", "Never", "Due")))
    store.call_add("alice", [a, b, c])
    ids = {e["organization"]: e["id"] for e in store.call_list("alice", "x")}
    store.call_set_callback("alice", ids["Later"], "2026-12-20T17:00:00Z")
    store.call_set_callback("alice", ids["Due"], "2026-12-13T16:00:00Z")
    order = [e["organization"] for e in store.call_list("alice", "2026-12-13T17:00:00Z")]
    assert order == ["Due", "Never", "Later"]
    assert store.call_set_callback("alice", ids["Due"], "")   # cleared
    due = store.call_list("alice", "2026-12-13T17:00:00Z")
    assert not any(e["due"] for e in due) and [h["outcome"] for h in due[1]["history"]][:1] == ["callback_cleared"]
    assert store.call_set_callback("alice", ids["Later"], "2026-12-13T16:30:00Z")   # moved earlier: now due
    assert store.call_list("alice", "2026-12-13T17:00:00Z")[0]["organization"] == "Later"
    assert not store.call_set_callback("bob", ids["Later"], "")   # not bob's


def test_do_not_call_is_per_number_for_the_whole_workspace(store):
    first = store.create_run("alice", INPUTS)
    store.update_run("alice", first, status="done")
    second = store.create_run("alice", INPUTS)
    a = add_call_lead(store, "alice", first, "Ace Plumbing", "+1 (559) 555-0101")
    store.call_add("alice", [a])
    assert store.do_not_call("alice", "559.555.0101")   # typed another way: the same number
    assert store.call_list("alice", "x") == []   # the listed lead leaves the list
    same_number = add_call_lead(store, "alice", second, "Ace Plumbing & Drain", "559-555-0101")   # another lead, search
    second_line = add_call_lead(store, "alice", second, "Bee Electric", "559-555-0199", "1 559 555 0101")
    fine = add_call_lead(store, "alice", second, "Cee Roofing", "559-555-0123")
    assert store.call_add("alice", [same_number]) == {"added": 0, "already": 0, "do_not_call": 1, "no_phone": 0}
    assert store.call_add("alice", [second_line, fine, a]) == {"added": 1, "already": 0, "do_not_call": 2, "no_phone": 0}
    assert [e["organization"] for e in store.call_list("alice", "x")] == ["Cee Roofing"]
    assert store.is_do_not_call("alice", "5595550101") and not store.is_do_not_call("bob", "5595550101")   # per workspace
    assert not store.do_not_call("alice", "12345")


def test_asked_not_to_be_called_on_a_call_blocks_the_number(store):
    run = store.create_run("alice", INPUTS)
    store.call_add("alice", [add_call_lead(store, "alice", run, "Ace Plumbing", "559-555-0101")])
    qid = store.call_list("alice", "x")[0]["id"]
    assert store.call_log("alice", qid, "do_not_call", "asked us not to call")
    assert store.is_do_not_call("alice", "(559) 555-0101")
    other = add_call_lead(store, "alice", run, "Ace Plumbing again", "5595550101")
    assert store.call_add("alice", [other])["do_not_call"] == 1


def test_a_version_6_store_upgrades_in_place(tmp_path):
    path = tmp_path / "old.db"
    OutreachStore(path)
    with sqlite3.connect(path) as conn:
        for table in ("call_queue", "call_events", "do_not_call"):
            conn.execute(f"DROP TABLE {table}")
        conn.execute("PRAGMA user_version = 6")
    upgraded = OutreachStore(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 7
    run = upgraded.create_run("alice", INPUTS)
    assert upgraded.call_add("alice", [add_call_lead(upgraded, "alice", run, "Ace", "559-555-0101")])["added"] == 1
    upgraded.delete_owner("alice")
    assert upgraded.call_list("alice", "x") == []


def test_callback_times_are_entered_and_shown_in_pacific_time():
    assert calls.callback_from_form("2026-12-14T09:30") == "2026-12-14T17:30:00Z"   # PST is UTC-8
    assert calls.callback_from_form("2026-07-01T09:30") == "2026-07-01T16:30:00Z"   # PDT is UTC-7
    assert calls.callback_from_form("") == "" and calls.shown("2026-12-14T17:30:00Z") == "Mon Dec 14, 9:30 AM"
    assert calls.form_value("2026-12-14T17:30:00Z") == "2026-12-14T09:30"
    with pytest.raises(ValueError):
        calls.callback_from_form("tomorrow")


# ------------------------------------------------------------------ the pages
def csrf_of(client):
    with client.session_transaction() as sess:
        return sess["csrf"]


def test_the_pages_add_log_and_block_on_the_server(tmp_path):
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@example.com")
    store = env.app.config["OUTREACH_STORE"]()
    owner = "id-alice@example.com"   # the fake sign-in's user id
    run = store.create_run(owner, INPUTS)
    add_call_lead(store, owner, run, "Ace Plumbing", "559-555-0101")
    b = add_call_lead(store, owner, run, "Bee Electric", "559-555-0102")
    csrf = csrf_of(alice)
    alice.post("/work/outreach/calls/do-not-call", data={"csrf": csrf, "phone": "(559) 555-0102"})
    assert "is on your Do not call list" in text(alice.get("/work/outreach/calls"))
    response = alice.post("/work/outreach/calls/add", data={"csrf": csrf, "run_id": str(run), "all": "1", "from": "run"})
    assert response.status_code == 302 and response.headers["Location"].endswith(f"/work/outreach/runs/{run}")
    with alice.session_transaction() as sess:
        assert sess["outreach_notice"] == "1 added to your call list; 1 not added: the number is on your Do not call list."
    alice.post("/work/outreach/calls/add", data={"csrf": csrf, "prospect_id": str(b)})   # one at a time: still refused
    entries = store.call_list(owner, "x")
    assert [e["organization"] for e in entries] == ["Ace Plumbing"]
    qid = entries[0]["id"]
    alice.post(f"/work/outreach/calls/{qid}/log", data={"csrf": csrf, "outcome": "talked", "note": "try later",
                                                         "callback_at": "2026-12-01T09:00"})
    html = text(alice.get("/work/outreach/calls"))
    assert "Callback due" in html and "1 callback due now" in html and "Talked, call back later" in html
    alice.post(f"/work/outreach/calls/{qid}/callback", data={"csrf": csrf, "callback_at": "2099-01-05T10:00"})
    html = text(alice.get("/work/outreach/calls"))
    assert "Callback due" not in html and "Callback moved" in html and 'value="2099-01-05T10:00"' in html
    alice.post(f"/work/outreach/calls/{qid}/callback", data={"csrf": csrf, "clear": "1"})
    assert "Callback cleared" in text(alice.get("/work/outreach/calls"))
    assert alice.post(f"/work/outreach/calls/{qid}/log", data={"outcome": "talked"}).status_code in (400, 403)   # no CSRF
    bob = env.signed_in("bob@example.com")
    assert bob.post(f"/work/outreach/calls/{qid}/log", data={"csrf": csrf_of(bob), "outcome": "booked"}).status_code == 404
    assert "Ace Plumbing" not in text(bob.get("/work/outreach/calls"))
    assert len(store.call_list(owner, "x")[0]["history"]) == 3   # talked, moved, cleared; bob's post changed nothing


# ------------------------------------------------------------------ review (2026-12-13)
def test_bulk_add_takes_only_the_leads_picked_and_still_refuses_a_blocked_number(tmp_path):
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@example.com")
    store = env.app.config["OUTREACH_STORE"]()
    owner = "id-alice@example.com"
    old = store.create_run(owner, INPUTS)
    blocked_first = add_call_lead(store, owner, old, "Ace Plumbing", "559-555-0101")
    store.update_run(owner, old, status="done")
    csrf = csrf_of(alice)
    store.call_add(owner, [blocked_first])
    alice.post("/work/outreach/calls/do-not-call", data={"csrf": csrf, "queue_id": str(store.call_list(owner, "x")[0]["id"])})
    new = store.create_run(owner, INPUTS)   # a new search finds the same number on another listing
    again = add_call_lead(store, owner, new, "Ace Plumbing & Drain", "(559) 555-0101")
    b = add_call_lead(store, owner, new, "Bee Electric", "559-555-0102")
    c = add_call_lead(store, owner, new, "Cee Roofing", "559-555-0103")
    add_call_lead(store, owner, new, "Dee Glass", "559-555-0104")   # not picked
    elsewhere = add_call_lead(store, owner, old, "Eff Fencing", "559-555-0105")   # another search: not taken from this one
    store.update_run(owner, new, status="done")
    html = text(alice.get(f"/work/outreach/runs/{new}"))
    assert 'id="or-calls-pick"' in html and "Add picked to call list" in html and html.count('form="or-calls-pick"') == 4
    form = {"csrf": csrf, "run_id": str(new), "from": "run", "prospect_id": [str(again), str(b), str(c), str(elsewhere)]}
    assert html.count(">Add to call list</button>") == 4   # one-click add stays on each lead beside the pick box
    alice.post("/work/outreach/calls/add", data=form)
    with alice.session_transaction() as sess:
        assert sess["outreach_notice"] == "2 added to your call list; 1 not added: the number is on your Do not call list."
    assert sorted(e["organization"] for e in store.call_list(owner, "x")) == ["Bee Electric", "Cee Roofing"]
    alice.post("/work/outreach/calls/add", data={"csrf": csrf, "run_id": str(new), "from": "run"})   # nothing picked
    with alice.session_transaction() as sess:
        assert sess["outreach_notice"].startswith("No leads to call were picked.")
    alice.post("/work/outreach/calls/add", data={"csrf": csrf, "run_id": str(new), "all": "1", "from": "run"})
    assert sorted(e["organization"] for e in store.call_list(owner, "x")) == ["Bee Electric", "Cee Roofing", "Dee Glass"]
    assert not store.is_do_not_call(owner, "5595550102") and store.is_do_not_call(owner, "5595550101")


def test_a_version_6_store_with_data_keeps_it_and_upgrades(tmp_path):
    path = tmp_path / "old.db"
    before = OutreachStore(path)
    run = before.create_run("alice", INPUTS)
    lead = add_call_lead(before, "alice", run, "Ace Plumbing", "559-555-0101")
    before.update_run("alice", run, status="done", message="Found 1.")
    with sqlite3.connect(path) as conn:
        for table in ("call_queue", "call_events", "do_not_call"):
            conn.execute(f"DROP TABLE {table}")
        conn.execute("PRAGMA user_version = 6")
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("runs", "prospects")}
    upgraded = OutreachStore(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 7
        assert {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("runs", "prospects")} == counts
    assert upgraded.run("alice", run)["message"] == "Found 1." and upgraded.prospect("alice", lead)["organization"] == "Ace Plumbing"
    assert upgraded.call_add("alice", [lead])["added"] == 1
    assert upgraded.do_not_call("alice", "559 555 0101")
    upgraded.update_run("alice", run, status="done")
    later = upgraded.create_run("alice", INPUTS)
    found_again = add_call_lead(upgraded, "alice", later, "Ace Plumbing Inc", "+15595550101")
    assert upgraded.call_add("alice", [found_again])["do_not_call"] == 1
    assert OutreachStore(path).is_do_not_call("alice", "5595550101")   # opening it again keeps the block
