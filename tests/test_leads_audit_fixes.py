"""Findings of the independent audit (2026-12-22, product experience), each as the user would meet it. Demo mode: "sending"
only writes to a temporary outbox."""

from __future__ import annotations

import re
import sqlite3

import pytest
from test_leads_workspace_pages import LEADS, main
from test_outreach_pro_web import add_lead, owner_of
from test_outreach_followups import make_due, sent_lead
from test_outreach_web import OutEnv, setup_run, text


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def start(env, n=1):
    """Leads whose address is on their own site's domain, so the send checks pass."""
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    made = [add_lead(store, owner, run_id, name=f"Biz {i}", email=f"m{i}@altec.example") for i in range(n)]
    return client, csrf, run_id, store, owner, made


def accept(client, csrf, *dids):
    for did in dids:
        client.post(f"/work/outreach/drafts/{did}/accept", data={"csrf": csrf})


def move(client, csrf, pid, stage):
    client.post(f"/work/outreach/prospects/{pid}/stage", data={"csrf": csrf, "stage": stage, "back": "lead"})


@pytest.mark.parametrize("stage", ["not_a_fit", "won"])
def test_a_closed_lead_is_never_emailed(env, stage):
    client, csrf, run_id, store, owner, [(p0, d0), (p1, d1)] = start(env, n=2)
    accept(client, csrf, d0, d1)
    move(client, csrf, p0, stage)
    assert store.draft(owner, d0)["status"] == "proposed"   # no longer accepted: reopening it asks again
    page = main(text(client.get(f"{LEADS}/{p0}")))
    assert "test outbox</button>" not in page
    client.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf})
    assert store.draft(owner, d1)["status"] == "sent" and store.draft(owner, d0)["status"] == "proposed"
    assert not store.contacted(owner, "m0@altec.example")


def test_an_email_accepted_before_this_rule_on_a_closed_lead_is_not_sent(env):
    """Live data can already hold this pair: the send itself refuses it, whatever page the press came from."""
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    store.set_stage(owner, pid, "not_a_fit")
    store.set_draft(owner, did, status="accepted")
    assert "1 email" not in main(text(client.get(f"/work/outreach/runs/{run_id}"))).split('id="drafts"')[0]
    client.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf})
    assert store.draft(owner, did)["status"] == "accepted" and not store.contacted(owner, "m0@altec.example")


def test_send_on_a_leads_page_sends_that_lead_only(env):
    client, csrf, run_id, store, owner, [(p0, d0), (p1, d1)] = start(env, n=2)
    accept(client, csrf, d0, d1)
    page = main(text(client.get(f"{LEADS}/{p0}")))
    assert "Save this email to test outbox" in page and "Biz 1" not in page.split("lead-next")[1].split("</section>")[0]
    client.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf, "back": "lead", "lead": p0})
    assert store.draft(owner, d0)["status"] == "sent" and store.draft(owner, d1)["status"] == "accepted"
    client.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf})   # the results page still sends them all
    assert store.draft(owner, d1)["status"] == "sent"


def test_a_send_that_names_a_lead_it_cannot_find_sends_nothing(env):
    client, csrf, run_id, store, owner, [(_p, did)] = start(env)
    accept(client, csrf, did)
    for lead in ("999999", "abc", ""):
        assert client.post(f"/work/outreach/runs/{run_id}/send",
                           data={"csrf": csrf, "back": "lead", "lead": lead}).status_code == 404
    assert store.draft(owner, did)["status"] == "accepted"


def test_a_due_follow_up_is_never_hidden_by_a_due_callback(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    pid = store.draft(owner, did)["prospect_id"]
    store.call_add(owner, [pid])
    [entry] = store.call_list(owner, "x")
    client.post(f"/work/outreach/calls/{entry['id']}/log", data={
        "csrf": csrf, "outcome": "talked", "note": "Ask for Priya", "callback_at": "2020-01-02T09:00"})
    page = main(text(client.get(LEADS)))
    assert "Callbacks due (1)" in page and "Follow ups due (1)" in page and "Ask for Priya" in page
    lead = main(text(client.get(f"{LEADS}/{pid}")))
    assert "Next steps" in lead and "Send first follow up" in lead and re.search(r'href="tel:\d+">Call ', lead)
    assert "Thu Jan 2, 9:00 AM" in lead and "Last note: Ask for Priya" in lead
    where = client.post(f"/work/outreach/calls/{entry['id']}/log", data={
        "csrf": csrf, "outcome": "booked", "back": "lead"}).headers["Location"]
    assert where.endswith(f"{LEADS}/{pid}") and "Callbacks due" not in text(client.get(LEADS))


def test_they_replied_is_a_stage_a_task_and_part_of_the_history(env):
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    pid = store.draft(owner, did)["prospect_id"]
    [due] = store.due_followups(owner, store._clock())
    client.post("/work/outreach/followups", data={"csrf": csrf, "followup": due["id"], "op": "replied", "back": "lead"})
    page = main(text(client.get(f"{LEADS}/{pid}")))
    assert ">Replied</span>" in page and "They replied" in page.split("What happened")[1] and "Emailed. No follow up" not in page
    assert "Replies to answer (1)" in text(client.get(LEADS))
    move(client, csrf, pid, "call_booked")
    assert "Replies to answer" not in text(client.get(LEADS))


def test_next_lead_walks_the_list_and_comes_round(env):
    client, csrf, run_id, store, owner, made = start(env, n=3)
    seen, url = [], f"{LEADS}/{made[0][0]}"
    total = int(re.search(r'Needs you <span class="ui-num">(\d+)', text(client.get(LEADS))).group(1))
    for _ in range(total):
        seen.append(url)
        url = re.search(r'class="lead-following" href="([^"]+)"', text(client.get(url))).group(1)
    assert len(set(seen)) == total and url == seen[0]


def test_accepting_puts_a_not_a_fit_lead_back_and_never_a_won_one(env):
    client, csrf, run_id, store, owner, [(p0, d0), (p1, d1)] = start(env, n=2)
    move(client, csrf, p0, "not_a_fit")
    move(client, csrf, p1, "won")
    assert "You marked this lead won." in text(client.get(f"{LEADS}/{p1}")) and "They are a client" not in text(client.get(f"{LEADS}/{p1}"))
    accept(client, csrf, d0, d1)
    assert store.draft(owner, d0)["status"] == "accepted" and store.prospect(owner, p0)["stage"] == ""
    assert store.draft(owner, d1)["status"] == "proposed"


def test_held_leads_can_be_opened_and_listed(env):
    client, csrf, run_id, store, owner, _ = start(env, n=0)
    results = main(text(client.get(f"/work/outreach/runs/{run_id}")))
    held = re.findall(rf'href="({LEADS}/\d+)"', results.split("Held for you (")[1].split("</section>")[0])
    page = main(text(client.get(LEADS + "?show=held")))
    assert held and all(f'href="{url}"' in page and client.get(url).status_code == 200 for url in held)


def test_undo_after_one_reject_is_on_that_card(env):
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    client.post(f"/work/outreach/drafts/{did}/reject", data={"csrf": csrf})
    html = text(client.get(f"/work/outreach/runs/{run_id}"))
    card = re.search(rf'id="prospect-{pid}".*?</article>', html, re.S).group(0)
    assert "data-undo" in card and html.count("data-undo") == 1
    assert client.post(f"/work/outreach/runs/{run_id}/undo", data={"csrf": csrf}).headers["Location"].endswith(f"#draft-{did}")


def test_the_history_and_the_call_list_name_the_same_day():
    from gambit.outreach import worklist
    assert worklist.day("2026-12-23T06:43:00Z") == "Dec 22" and worklist.day("2026-12-23") == "Dec 23"


def test_a_new_person_is_shown_where_to_start_and_what_to_answer(env):
    client = env.signed_in("new@example.com")
    assert re.search(r'id="home-leads".*?href="/work/outreach">Find buyers', text(client.get("/workspace")), re.S)
    csrf = env.csrf(client)
    client.post("/work/outreach/runs", data={"csrf": csrf, "service": "zzz widgets", "where": "Fresno, CA", "count": "3"})
    page = main(text(client.get("/work/outreach")))
    assert re.search(r'<details class="ui-more or-adjust" open>', page) and re.search(r'id="or-words"[^>]*autofocus', page)


@pytest.mark.parametrize("stage", ["not_a_fit", "won", "replied", "call_booked"])
def test_a_follow_up_is_not_sent_to_a_lead_you_moved_on(env, stage):
    """Second pass: a tab opened before the move still has the Send button; the send itself refuses."""
    client, csrf, run_id, owner, store, did = sent_lead(env)
    make_due(store, owner)
    pid = store.draft(owner, did)["prospect_id"]
    [due] = store.due_followups(owner, store._clock())
    move(client, csrf, pid, stage)
    sent = len(list(env.outbox.rglob("*.eml")))
    client.post("/work/outreach/followups", data={"csrf": csrf, "followup": due["id"], "op": "send"})
    assert len(list(env.outbox.rglob("*.eml"))) == sent and store.followup(owner, due["id"])["status"] == "waiting"
    assert "Not sent: you moved this lead" in text(client.get(LEADS))


def test_a_reopened_lead_closes_again_when_rejected_and_undo_restores_its_stage(env):
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    move(client, csrf, pid, "not_a_fit")
    accept(client, csrf, did)
    client.post(f"/work/outreach/drafts/{did}/reject", data={"csrf": csrf, "back": "lead"})
    assert "You marked this lead not a fit." in text(client.get(f"{LEADS}/{pid}"))
    move(client, csrf, pid, "replied")
    client.post(f"/work/outreach/drafts/{did}/accept", data={"csrf": csrf})
    client.post(f"/work/outreach/drafts/{did}/reject", data={"csrf": csrf})
    assert "Replies to answer" not in text(client.get(LEADS))
    client.post(f"/work/outreach/runs/{run_id}/undo", data={"csrf": csrf})
    assert store.prospect(owner, pid)["stage"] == "replied" and store.draft(owner, did)["status"] == "accepted"


@pytest.mark.parametrize("stage", ["not_a_fit", "won"])
def test_no_way_back_to_accepted_on_a_closed_lead(env, stage):
    client, csrf, run_id, store, owner, [(p0, d0), (p1, d1)] = start(env, n=2)
    accept(client, csrf, d0)
    client.post(f"/work/outreach/drafts/{d0}/reject", data={"csrf": csrf})
    move(client, csrf, p0, stage)
    client.post(f"/work/outreach/runs/{run_id}/undo", data={"csrf": csrf})
    assert store.draft(owner, d0)["status"] != "accepted" and store.prospect(owner, p0)["stage"] == stage
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE drafts SET status = 'uncertain' WHERE id = ?", (d1,))
    move(client, csrf, p1, stage)
    client.post(f"/work/outreach/drafts/{d1}/resolve", data={"csrf": csrf, "outcome": "retry"})
    assert store.draft(owner, d1)["status"] == "proposed"


def test_the_call_list_leaves_out_closed_leads_and_a_listed_lead_can_always_be_logged(env):
    client, csrf, run_id, store, owner, [(pid, did)] = start(env)
    store.call_add(owner, [pid])
    assert "Log the call</button>" in main(text(client.get(f"{LEADS}/{pid}")))   # beside the email to review
    assert "1 to call" in text(client.get("/work/outreach/calls"))
    move(client, csrf, pid, "not_a_fit")
    assert "Nothing to call yet" in text(client.get("/work/outreach/calls"))
    move(client, csrf, pid, "new")
    assert "1 to call" in text(client.get("/work/outreach/calls"))


def test_bulk_accept_says_why_a_won_lead_was_left_out(env):
    client, csrf, run_id, store, owner, [(p0, d0), (p1, d1)] = start(env, n=2)
    move(client, csrf, p0, "won")
    client.post(f"/work/outreach/runs/{run_id}/bulk", data={"csrf": csrf, "op": "accept", "draft": [d0, d1]})
    page = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "Accepted 1. 1 left out: you marked it won." in page and "need an email address" not in page
