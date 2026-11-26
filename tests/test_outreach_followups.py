"""Follow ups (2026-11-26, owner: "2"): two follow ups written with each first email, due on day 3 and day 7 after it
is sent, each sent only on the user's press as a reply in the same thread; They replied and unsubscribing stop them."""

from __future__ import annotations

import email
import email.policy
import sqlite3

import pytest

from gambit.outreach.buyers import RunInputs
from gambit.outreach.checks import copy_problems
from gambit.outreach.drafting import build_packet
from gambit.outreach.store import OutreachStore
from test_outreach_claude_client import ENV
from test_outreach_pro_web import add_lead, owner_of
from test_outreach_web import OutEnv, setup_run, text

FU1 = "I wanted to make sure my note reached Altec Roofing. Your Yelp reviewers mention missed calls, and we answer every call so none slip away. Would a short call next week work for you?"
FU2 = "I will not keep writing about this. If the timing is better later, my door is open for Altec Roofing. Should I check back in a few months?"


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path, extra_env=dict(ENV))


def sent_lead(env):
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id, email="office@altec.example")
    store.set_draft(owner, did, status="proposed", followup_1=FU1, followup_2=FU2)
    client.post(f"/work/outreach/drafts/{did}/accept", data={"csrf": csrf})
    client.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf})
    return client, csrf, run_id, owner, store, did


def make_due(store, owner):
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE followups SET due_at = '2000-01-01T00:00:00' WHERE owner_id = ?", (owner,))


def test_sending_the_email_schedules_day_3_and_day_7(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    with sqlite3.connect(store.path) as conn:
        rows = conn.execute("SELECT step, status FROM followups WHERE draft_id = ? ORDER BY step", (did,)).fetchall()
    assert rows == [(1, "waiting"), (2, "waiting")]
    assert store.due_followups(owner, store._clock()) == []   # not due yet
    assert "Follow ups due" not in text(client.get("/work/outreach"))


def test_a_due_follow_up_sends_as_a_reply_in_the_thread_then_the_next_one_shows(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    page = text(client.get("/work/outreach"))
    assert "Follow ups due (1)" in page and "Your Yelp reviewers mention missed calls" in page   # step 2 waits for step 1
    [due] = store.due_followups(owner, store._clock())
    client.post("/work/outreach/followups", data={"csrf": csrf, "followup": due["id"], "op": "send"})
    files = sorted(env.outbox.rglob("*.eml"), key=lambda f: f.stat().st_mtime)
    assert len(files) == 2
    reply = email.message_from_bytes(files[-1].read_bytes(), policy=email.policy.default)
    first = email.message_from_bytes(files[0].read_bytes(), policy=email.policy.default)
    assert reply["Subject"].startswith("Re: ") and reply["In-Reply-To"] == first["Message-ID"]
    assert "unsubscribe" in reply.get_content().lower()
    assert "Follow ups due (1)" in text(client.get("/work/outreach")) and "my door is open" in text(client.get("/work/outreach"))


def test_they_replied_and_unsubscribe_stop_the_rest(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    [due] = store.due_followups(owner, store._clock())
    client.post("/work/outreach/followups", data={"csrf": csrf, "followup": due["id"], "op": "replied"})
    assert store.due_followups(owner, store._clock()) == []
    with sqlite3.connect(store.path) as conn:
        assert {r[0] for r in conn.execute("SELECT status FROM followups WHERE draft_id = ?", (did,))} == {"stopped"}


def test_unsubscribing_stops_follow_ups(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    store.suppress(owner, "office@altec.example", "unsubscribe")
    make_due(store, owner)
    assert store.due_followups(owner, store._clock()) == []


def test_another_owners_follow_up_is_404(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    [due] = store.due_followups(owner, store._clock())
    bob = env.signed_in("bob@example.com")
    bcsrf = env.csrf(bob)
    assert bob.post("/work/outreach/followups", data={"csrf": bcsrf, "followup": due["id"], "op": "send"}).status_code == 404


def test_copy_checks_hold_a_bad_follow_up():
    inputs = RunInputs("AI receptionist", (), ("33418",), "trades", (), "a short call next week", 5)
    sender = {"business_name": "Clear View", "sender_name": "Sam", "facts": [{"id": "S1", "text": "We answer calls.", "approved": True}]}
    prospect = {"organization": "Altec Roofing", "evidence": [], "details": {"brief": {"signals": [
        {"text": "t", "quote": "Called three times and never got a call back", "source_url": "https://www.yelp.com/biz/a"}]}}}
    packet = build_packet(sender, inputs, prospect)
    bad = {"subject": "s", "body": "b", "facts_used": ["R1", "S1"], "call_opener": "Hi.", "text_message": "Hi?",
           "follow_up_1": "Just checking in!", "follow_up_2": "We save 90 percent. Call?"}
    problems = copy_problems(packet, bad, sender, prospect)
    assert any("first follow up" in p for p in problems) and any("90" in p for p in problems)


def test_v4_store_upgrades_to_v5(tmp_path):
    from gambit.outreach import store as s
    path = tmp_path / "v4.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(s._SCHEMA_V1.replace("PRAGMA user_version = 1;", s._V2_CHANGES + s._V3_CHANGES + s._V4_CHANGES
                                                + "PRAGMA user_version = 4;"))
    OutreachStore(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM followups").fetchone()[0] == 0
