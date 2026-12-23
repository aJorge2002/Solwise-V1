"""One rule for what a lead needs next (2026-12-22, product experience): Home, Your leads and the lead's own page read
the same answer. Pure: no Flask, no network."""

from __future__ import annotations

import pytest

from gambit.outreach import worklist

NOW = "2026-12-22T18:00:00Z"
LEAD = {"id": 1, "decision": "qualified", "contact_email": "a@b.example", "email_status": "published", "stage": "",
        "details": {"lead": True, "phones": [{"value": "(559) 555-0101"}]}}


def step(draft=None, follow=None, call=None, blocked=False, **over):
    return worklist.next_step({**LEAD, **over}, {"status": draft} if draft else None, follow=follow, call=call, now=NOW,
                              blocked=blocked)


@pytest.mark.parametrize("draft, kind", [("uncertain", "check"), ("accepted", "send"), ("held", "fix"), ("failed", "fix"),
                                         ("proposed", "review")])
def test_an_email_in_hand_is_the_next_step_and_needs_you(draft, kind):
    got = step(draft)
    assert got["kind"] == kind and got["needs"] and got["words"] and got["button"]


def test_what_is_due_comes_before_what_can_wait():
    due = {"status": "waiting", "due_at": "2026-12-21T09:00:00", "step": 1}
    call = {"status": "open", "callback_at": "2026-12-22T17:00:00Z"}
    assert step("sent", follow=due)["kind"] == "follow_up"
    assert step("sent", follow=due, call=call)["kind"] == "call_back"
    assert step("uncertain", follow=due, call=call)["kind"] == "check"
    order = [step("uncertain"), step(call=call), step("sent", follow=due), step("accepted"), step("held"), step("proposed")]
    assert [s["rank"] for s in order] == sorted(s["rank"] for s in order)


def test_a_follow_up_not_due_yet_waits_and_says_when():
    got = step("sent", follow={"status": "waiting", "due_at": "2026-12-25T09:00:00", "step": 1})
    assert not got["needs"] and "Dec 25" in got["words"]


def test_a_follow_up_gmail_never_answered_for_needs_you():
    assert step("sent", follow={"status": "uncertain", "due_at": "2026-12-20T09:00:00", "step": 1})["kind"] == "check"


@pytest.mark.parametrize("stage", ["won", "not_a_fit", "replied", "call_booked"])
def test_a_lead_you_moved_on_stops_asking(stage):
    due = {"status": "waiting", "due_at": "2026-12-21T09:00:00", "step": 1}
    assert not step("proposed", stage=stage)["needs"] or stage in ("replied", "call_booked")
    assert not step("sent", stage="won", follow=due)["needs"]


def test_a_new_lead_offers_its_best_channel_without_nagging():
    assert step()["kind"] == "write" and not step()["needs"]
    assert step(contact_email=None, email_status="")["kind"] == "call"
    assert step(call={"status": "open", "callback_at": ""}, contact_email=None, email_status="")["kind"] == "listed"
    assert step(contact_email=None, email_status="", details={"lead": True})["kind"] == "add"
    assert step(blocked=True)["kind"] == "blocked"


def test_summary_names_the_work_in_order():
    rows = [{"step": step("proposed")}, {"step": step("proposed")}, {"step": step("accepted")}, {"step": step()}]
    got = worklist.summary(rows)
    assert [(g["kind"], g["n"]) for g in got] == [("send", 1), ("review", 2)]
    assert got[0]["words"] == "1 email to send" and got[1]["words"] == "2 emails to review"


def test_the_timeline_is_newest_first_even_within_one_second():
    at = "2026-12-22T10:00:00Z"
    history = {"send": None, "follows": [], "call": {"added_at": at}, "calls": [{"at": at, "outcome": "talked", "note": "Ask for Priya"}]}
    got = worklist.timeline({"created_at": at}, {}, {"status": "proposed", "updated_at": at}, history)
    assert [e["what"] for e in got] == ["Call: Talked, call back later", "Added to your call list", "Solwise wrote an email",
                                        "Found by your search"]
    assert got[0]["note"] == "Ask for Priya" and got[0]["day"] == "Dec 22"


def test_accepted_emails_of_one_search_can_go_together():
    def row(run, draft):
        return {"p": {"run_id": run, "inputs": {"service": f"service {run}"}}, "step": step(draft)}
    rows = [row(1, "accepted"), row(1, "accepted"), row(2, "accepted"), row(2, "proposed")]
    assert worklist.together(rows) == [{"run_id": 1, "service": "service 1", "n": 2}]   # one alone needs no such link


def test_what_a_search_found_does_not_shrink_as_you_email_it():
    from gambit.outreach import cards
    def made(kind):
        return {"action": {"kind": kind}, "prospect": {"contact_email": "a@b.example", "contact_name": ""}}
    good = [made("review"), made("sent"), made("sent"), made("call")]
    now, found = cards.tally(good, []), cards.tally(good, [], found=True)
    assert now["ready_to_email"] == 1 and now["emailed"] == 2 and found["ready_to_email"] == 3
    assert cards.finish_message(found, 10, False, ready_target=True).startswith("Found 3 of the 10 businesses ready to email")
    assert cards.finish_message(found, 2, False, ready_target=True).startswith("Found 3 businesses ready to email (you asked for 2)")
