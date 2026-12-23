"""A lead marked Won or Not a fit is never emailed, and a follow up goes only to a lead still waiting for a reply
(2026-12-23). Before, Send checked that the email was accepted, not the lead's stage. Demo mode: "sending" only writes to a
temporary outbox."""

from __future__ import annotations

import sqlite3

import pytest
from test_outreach_followups import make_due, sent_lead
from test_outreach_pro_web import add_lead, owner_of
from test_outreach_web import OutEnv, setup_run, text


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def start(env, n=1):
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    made = [add_lead(store, owner, run_id, name=f"Biz {i}", email=f"m{i}@altec.example") for i in range(n)]
    return client, csrf, run_id, store, owner, made


def press(client, csrf, url, **data):
    return client.post(f"/work/outreach/{url}", data={"csrf": csrf, **data})


def move(client, csrf, pid, stage):
    press(client, csrf, f"prospects/{pid}/stage", stage=stage)


@pytest.mark.parametrize("stage", ["not_a_fit", "won"])
def test_closing_a_lead_takes_its_accepted_email_out_of_the_send(env, stage):
    client, csrf, run_id, store, owner, [(p0, d0), (_p1, d1)] = start(env, n=2)
    press(client, csrf, f"drafts/{d0}/accept")
    press(client, csrf, f"drafts/{d1}/accept")
    move(client, csrf, p0, stage)
    page = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "Its email will not be sent." in page and "Save 1 accepted to test outbox" in page
    press(client, csrf, f"runs/{run_id}/send")
    assert store.draft(owner, d1)["status"] == "sent" and store.draft(owner, d0)["status"] == "proposed"
    assert not store.contacted(owner, "m0@altec.example")


def test_the_send_itself_refuses_a_closed_lead_already_in_that_state(env):
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    store.set_stage(owner, pid, "not_a_fit")
    store.set_draft(owner, did, status="accepted")
    assert "accepted to test outbox" not in text(client.get(f"/work/outreach/runs/{run_id}"))
    press(client, csrf, f"runs/{run_id}/send")
    assert store.draft(owner, did)["status"] == "accepted" and not store.contacted(owner, "m0@altec.example")


@pytest.mark.parametrize("stage", ["not_a_fit", "won", "replied", "call_booked"])
def test_a_follow_up_is_not_sent_to_a_lead_you_moved_on(env, stage):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    [due] = store.due_followups(owner, store._clock())
    move(client, csrf, store.draft(owner, did)["prospect_id"], stage)
    sent = len(list(env.outbox.rglob("*.eml")))
    press(client, csrf, "followups", followup=due["id"], op="send")
    assert len(list(env.outbox.rglob("*.eml"))) == sent and store.followup(owner, due["id"])["status"] == "waiting"
    assert "Not sent: you moved this lead to" in text(client.get("/work/outreach"))


@pytest.mark.parametrize("how", ["one", "bulk", "edit"])
def test_accepting_reopens_a_not_a_fit_lead_and_never_a_won_one(env, how):
    client, csrf, run_id, store, owner, [(p0, d0), (p1, d1)] = start(env, n=2)
    move(client, csrf, p0, "not_a_fit")
    move(client, csrf, p1, "won")
    if how == "bulk":
        press(client, csrf, f"runs/{run_id}/bulk", op="accept", draft=[d0, d1])
        assert "Accepted 1. 1 left out: you marked it won." in text(client.get(f"/work/outreach/runs/{run_id}"))
    for did in (d0, d1) if how != "bulk" else ():
        d = store.draft(owner, did)
        press(client, csrf, f"drafts/{did}/" + ("accept" if how == "one" else "edit"), subject=d["subject"], body=d["body"])
        assert store.draft(owner, did)["status"] != "accepted" or did == d0
    assert store.prospect(owner, p1)["stage"] == "won" and store.draft(owner, d1)["status"] != "accepted"
    if store.draft(owner, d0)["status"] == "accepted":
        assert store.prospect(owner, p0)["stage"] == ""
    else:
        assert how == "edit"   # the copy checks held this wording


@pytest.mark.parametrize("stage", ["not_a_fit", "won"])
def test_undo_and_it_was_not_sent_never_leave_a_closed_lead_accepted(env, stage):
    client, csrf, run_id, store, owner, [(p0, d0), (p1, d1)] = start(env, n=2)
    press(client, csrf, f"drafts/{d0}/accept")
    press(client, csrf, f"drafts/{d0}/reject")
    move(client, csrf, p0, stage)
    press(client, csrf, f"runs/{run_id}/undo")
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE drafts SET status = 'uncertain' WHERE id = ?", (d1,))
    move(client, csrf, p1, stage)
    press(client, csrf, f"drafts/{d1}/resolve", outcome="retry")
    assert store.draft(owner, d0)["status"] == "proposed" and store.draft(owner, d1)["status"] == "proposed"


def test_an_open_lead_still_sends(env):
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    press(client, csrf, f"drafts/{did}/accept")
    press(client, csrf, f"runs/{run_id}/send")
    assert store.draft(owner, did)["status"] == "sent"
