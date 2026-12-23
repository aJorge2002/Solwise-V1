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
from test_outreach_pro_web import add_lead, owner_of, paid_search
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
    assert "Follow ups due" not in text(client.get("/work/outreach/leads"))   # 2026-12-22: they wait in Your leads


def test_a_due_follow_up_sends_as_a_reply_in_the_thread_then_the_next_one_shows(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    page = text(client.get("/work/outreach/leads"))
    assert "Follow ups due (1)" in page and "Your Yelp reviewers mention missed calls" in page   # step 2 waits for step 1
    [due] = store.due_followups(owner, store._clock())
    client.post("/work/outreach/followups", data={"csrf": csrf, "followup": due["id"], "op": "send"})
    files = sorted(env.outbox.rglob("*.eml"), key=lambda f: f.stat().st_mtime)
    assert len(files) == 2
    reply = email.message_from_bytes(files[-1].read_bytes(), policy=email.policy.default)
    first = email.message_from_bytes(files[0].read_bytes(), policy=email.policy.default)
    assert reply["Subject"].startswith("Re: ") and reply["In-Reply-To"] == first["Message-ID"]
    assert "unsubscribe" in reply.get_content().lower()
    page = text(client.get("/work/outreach/leads"))
    assert "Follow ups due (1)" in page and "my door is open" in page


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
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 7
        assert conn.execute("SELECT COUNT(*) FROM followups").fetchone()[0] == 0


# ---- review fixes (2026-11-26)
def test_review_1_deleting_the_search_deletes_its_follow_ups_and_unsent_drafts_get_none(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    store.update_run(owner, run_id, status="done")
    client.post(f"/work/outreach/runs/{run_id}/delete", data={"csrf": csrf})
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM followups").fetchone()[0] == 0
    csrf2, run2 = setup_run(env, client)
    pid2, did2 = add_lead(store, owner, run2, name="Hill Roofing", email="office@hill.example")
    with sqlite3.connect(store.path) as conn:   # a stray follow up for a draft that was never sent
        conn.execute("INSERT INTO followups (owner_id, draft_id, step, due_at, created_at) VALUES (?, ?, 1, '2000-01-01', 'n')",
                     (owner, did2))
    assert store.due_followups(owner, store._clock()) == []


def test_review_2_3_edit_checks_and_rewrite_replaces_follow_ups(env, monkeypatch):
    from gambit.outreach.claude_client import ClaudeClient
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id, email="office@altec.example")
    paid_search(store, run_id)   # 2026-12-14: writing again pays only on a search with paid research approved
    store.set_draft(owner, did, status="proposed", followup_1="Bad!", followup_2=FU2)
    d = store.draft(owner, did)
    client.post(f"/work/outreach/drafts/{did}/edit", data={"csrf": csrf, "subject": d["subject"], "body": d["body"]})
    assert store.draft(owner, did)["status"] == "held"
    body = ("Mike, one of your Yelp reviewers wrote that they called three times and never got a call back. "
            "We clean windows for 40 office buildings in the Central Valley, and we answer calls the same way "
            "for our own customers, so nobody waits on hold or reaches voicemail during the busy season again. "
            "It would take very little of your time to see how it could work for Altec Roofing and your crew. "
            "Would a short call next week work for you?")
    monkeypatch.setattr(ClaudeClient, "write", lambda self, packet, **k: ({
        "subject": "Calls for Altec Roofing", "body": body, "facts_used": ["R2", "S1"], "call_opener": "Hi Mike, Sam here.",
        "text_message": "Hi Mike. Open to a short call?", "follow_up_1": FU1.replace("Altec Roofing", "your team"),
        "follow_up_2": FU2}, 1, 1))
    client.post(f"/work/outreach/drafts/{did}/rewrite", data={"csrf": csrf, "instruction": "shorter"})
    assert store.draft(owner, did)["followup_1"] == FU1.replace("Altec Roofing", "your team")


def test_review_5_a_restart_mid_send_asks_the_user(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    [due] = store.due_followups(owner, store._clock())
    assert store.claim_followup(owner, due["id"])
    store.release_submitting()
    page = text(client.get("/work/outreach/leads"))
    assert "Did the first follow up go out?" in page
    client.post("/work/outreach/followups", data={"csrf": csrf, "followup": due["id"], "op": "notwent"})
    assert store.followup(owner, due["id"])["status"] == "waiting"


def test_review_6_the_thread_and_message_id_are_recorded_and_used(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    with sqlite3.connect(store.path) as conn:
        rfc = conn.execute("SELECT rfc_message_id FROM sends WHERE draft_id = ?", (did,)).fetchone()[0]
    assert rfc.startswith("<") and rfc.endswith(">")


def test_review_7_not_due_cannot_be_sent(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    with sqlite3.connect(store.path) as conn:
        fid = conn.execute("SELECT id FROM followups WHERE draft_id = ? AND step = 1", (did,)).fetchone()[0]
    client.post("/work/outreach/followups", data={"csrf": csrf, "followup": fid, "op": "send"})
    assert len(list(env.outbox.rglob("*.eml"))) == 1   # only the first email


def test_review_4_a_live_localhost_url_refuses_follow_ups(tmp_path):
    live = OutEnv(tmp_path, extra_env={**ENV, "GAMBIT_OUTREACH_MODE": "live", "GAMBIT_PUBLIC_URL": "http://localhost:5000"})
    client = live.signed_in("a@example.com")
    csrf = live.csrf(client)
    store = live.app.config["OUTREACH_STORE"]()
    from gambit.outreach.buyers import RunInputs as RI
    from test_outreach_web import SENDER_FORM
    client.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM})
    with sqlite3.connect(store.path) as conn:
        owner = conn.execute("SELECT owner_id FROM sender_profiles").fetchone()[0]
    run = store.create_run(owner, RI("x", (), ("33418",), "trades", (), "a call", 1))
    pid, did = add_lead(store, owner, run, email="office@altec.example")
    store.set_draft(owner, did, status="accepted", followup_1=FU1)
    store.claim_send(owner, did, "k1")
    store.finish_send(owner, did, status="sent")
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE followups SET due_at = '2000-01-01T00:00:00'")
        fid = conn.execute("SELECT id FROM followups").fetchone()[0]
    client.post("/work/outreach/followups", data={"csrf": csrf, "followup": fid, "op": "send"})
    assert store.followup(owner, fid)["status"] == "waiting"
    assert "GAMBIT_PUBLIC_URL" in text(client.get("/work/outreach"))


def test_review_10_v3_store_upgrades_with_follow_ups(tmp_path):
    from gambit.outreach import store as s
    path = tmp_path / "v3.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(s._SCHEMA_V1.replace("PRAGMA user_version = 1;", s._V2_CHANGES + s._V3_CHANGES + "PRAGMA user_version = 3;"))
    OutreachStore(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 7
        cols = {r[1] for r in conn.execute("PRAGMA table_info(drafts)")} | {r[1] for r in conn.execute("PRAGMA table_info(sends)")}
        assert {"followup_1", "followup_2", "thread_id", "rfc_message_id", "from_addr", "call_opener"} <= cols
