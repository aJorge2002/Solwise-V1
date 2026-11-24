"""Pipelines and automations (project 5): deals on a board, triggers that start automations, steps that send through
the same consent rules, reminders before appointments, review requests, and runs that stop when they should."""

from __future__ import annotations

from datetime import date

import pytest
from messaging_support import World

from gambit.automations import engine, pipelines, workflows
from gambit.capture import forms
from gambit.capture.booking import Capture
from gambit.crm.errors import Forbidden, Invalid, NotFound

HOURS = {d: [["08:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri")}
QUOTE = [{"key": "name", "label": "Name", "required": True}, {"key": "email", "label": "Email", "required": True},
         {"key": "phone", "label": "Phone"}]


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")   # Friday 10:00 in Los Angeles
    world.ready_sms()
    world.ready_email()
    world.cap = Capture(world.crm, msg=world.msg)
    world.slug = world.crm.get_client(world.owner, world.a, world.client)["slug"]
    return world


def run(w):
    engine.run_due(w.msg)


def sent(w):
    return [dict(r) for r in w.rows("SELECT o.channel, m.subject, m.body, o.send_after FROM outbox o JOIN messages m "
                                    "ON m.id = o.message_id WHERE o.kind = 'message' ORDER BY o.id")]


# ---------------------------------------------------------------- pipelines
def test_deals_move_across_the_board(w):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    deal = pipelines.add_deal(w.crm, w.owner, w.a, w.client, contact_id=ann, title="Water heater", value="1,250.50")
    board = pipelines.board(w.crm, w.owner, w.a, w.client)
    assert [s["name"] for s in board["stages"]] == ["New lead", "Contacted", "Quote sent", "Won", "Lost"]
    assert board["stages"][0]["deals"][0]["value_cents"] == 125050 and board["stages"][0]["total_cents"] == 125050
    won = next(s for s in board["stages"] if s["kind"] == "won")
    pipelines.move_deal(w.crm, w.owner, w.a, w.client, deal, won["id"])
    row = w.rows("SELECT status, closed_at FROM opportunities")[0]
    assert row["status"] == "won" and row["closed_at"]
    with pytest.raises(NotFound):
        pipelines.move_deal(w.crm, w.owner_b, w.b, w.client, deal, won["id"])


def test_staff_move_deals_but_cannot_change_stages(w):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    staff = w.staff()
    deal = pipelines.add_deal(w.crm, staff, w.a, w.client, contact_id=ann, title="Job", value="10")
    stages = pipelines.board(w.crm, staff, w.a, w.client)["stages"]
    pipelines.move_deal(w.crm, staff, w.a, w.client, deal, stages[1]["id"])
    with pytest.raises(Forbidden):
        pipelines.set_stages(w.crm, staff, w.a, w.client, stages[0]["pipeline_id"], ["One", "Two"])


def test_stage_names_can_change_but_a_stage_with_deals_stays(w):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    pipelines.add_deal(w.crm, w.owner, w.a, w.client, contact_id=ann, title="Job", value="10")
    pipeline = pipelines.board(w.crm, w.owner, w.a, w.client)["pipeline"]["id"]
    with pytest.raises(Invalid):
        pipelines.set_stages(w.crm, w.owner, w.a, w.client, pipeline, ["Contacted"])   # "New lead" has a deal
    pipelines.set_stages(w.crm, w.owner, w.a, w.client, pipeline, ["New lead", "Visit booked", "Quote sent"])
    names = [s["name"] for s in pipelines.board(w.crm, w.owner, w.a, w.client)["stages"]]
    assert names == ["New lead", "Visit booked", "Quote sent", "Won", "Lost"]


# ---------------------------------------------------------------- automations from triggers
def test_form_reply_automation_sends_at_once_and_follows_up(w):
    wf = workflows.from_template(w.crm, w.owner, w.a, w.client, "quote_reply")
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE)
    forms.submit(w.cap, w.slug, "quote", {"name": "Ann Lee", "email": "ann@x.example"}, sms_ok=False)
    run(w)
    bodies = [r["body"] for r in sent(w)]
    assert any("Hi Ann" in b for b in bodies)   # the automation's email, besides the form's own thank you
    run_row = w.rows("SELECT status, step FROM workflow_runs WHERE workflow_id = ?", wf)[0]
    assert run_row["status"] == "active"   # waiting a day for the follow up
    w.clock.now = "2026-11-28T19:00:00+00:00"
    run(w)
    assert w.rows("SELECT status FROM workflow_runs")[0]["status"] == "done"


def test_one_run_per_contact_at_a_time(w):
    workflows.from_template(w.crm, w.owner, w.a, w.client, "quote_reply")
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE)
    for _ in range(2):
        forms.submit(w.cap, w.slug, "quote", {"name": "Ann Lee", "email": "ann@x.example"}, sms_ok=False)
    assert len(w.rows("SELECT id FROM workflow_runs")) == 1


def test_stop_if_replied(w):
    workflows.from_template(w.crm, w.owner, w.a, w.client, "quote_reply")
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE)
    forms.submit(w.cap, w.slug, "quote", {"name": "Ann Lee", "email": "ann@x.example"}, sms_ok=False)
    run(w)
    before = len(sent(w))
    contact = w.rows("SELECT id FROM contacts")[0]["id"]
    w.clock.now = "2026-11-27T20:00:00+00:00"
    with w.crm.transaction() as conn:
        w.msg.record_inbound(conn, agency_id=w.a, client_id=w.client, contact_id=contact, channel="email",
                             body="Yes please", provider_id="s3:reply", at=w.clock())
    w.clock.now = "2026-11-28T19:00:00+00:00"
    run(w)
    assert len(sent(w)) == before
    assert w.rows("SELECT status, note FROM workflow_runs")[0]["status"] == "stopped"


def test_texts_follow_consent_and_quiet_hours(w):
    ann = w.contact(first_name="Ann", phone="559-555-0101")   # never opted in, never reached out
    bo = w.contact(first_name="Bo", phone="559-555-0102")
    w.crm.record_consent(w.owner, w.a, w.client, bo, channel="sms", status="opted_in", source="form", evidence="Form")
    wf = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Hello", trigger="list",
                                steps=[{"type": "text", "body": "Hi {first_name}, this is {business}."}])
    w.clock.now = "2026-11-28T06:00:00+00:00"   # 22:00 in Los Angeles
    assert workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann, bo]) == 2
    run(w)
    rows = sent(w)
    assert [r["body"] for r in rows] == ["Hi Bo, this is Valley Plumbing."]
    assert rows[0]["send_after"] == "2026-11-28T16:00:00"   # held until 8 am
    notes = {r["note"] for r in w.rows("SELECT note FROM workflow_runs")}
    assert any("not opted in" in n for n in notes)


def test_reminders_before_the_appointment_and_cancelled_ones_stop(w):
    pat = w.cap.add_person(w.owner, w.a, w.client, name="Pat", hours=HOURS)
    w.cap.add_type(w.owner, w.a, w.client, name="Free estimate", minutes=60, people=[pat])
    workflows.from_template(w.crm, w.owner, w.a, w.client, "reminders")
    start = w.cap.free_times(w.slug, "free-estimate", start=date(2026, 12, 2), days=1)["2026-12-02"][0]["start"]
    booked = w.cap.book(w.slug, "free-estimate", start, name="Ann Lee", phone="559-555-0101", email="ann@x.example")
    run(w)
    before = len(sent(w))   # only the booking confirmation so far
    w.clock.now = "2026-12-01T17:00:00+00:00"   # 24 hours before 9:00 Dec 2 (17:00 UTC)
    run(w)
    assert len(sent(w)) == before + 1 and "reminder" in sent(w)[-1]["body"].lower()
    w.cap.cancel_by_token(booked["token"])
    w.clock.now = "2026-12-02T15:00:00+00:00"
    run(w)
    assert w.rows("SELECT status FROM workflow_runs")[0]["status"] == "stopped"


def test_email_reminders_before_the_appointment_without_texting(tmp_path):
    """2026-11-23 (owner: email-only free week while Twilio waits): the same reminders by email, for clients with no
    texting yet. 24 hours and 2 hours before; a cancelled appointment stops them."""
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")
    world.ready_email()   # email only: no texting account at all
    world.cap = Capture(world.crm, msg=world.msg)
    world.slug = world.crm.get_client(world.owner, world.a, world.client)["slug"]
    pat = world.cap.add_person(world.owner, world.a, world.client, name="Pat", hours=HOURS)
    world.cap.add_type(world.owner, world.a, world.client, name="Free estimate", minutes=60, people=[pat])
    workflows.from_template(world.crm, world.owner, world.a, world.client, "email_reminders")
    start = world.cap.free_times(world.slug, "free-estimate", start=date(2026, 12, 2), days=1)["2026-12-02"][0]["start"]
    booked = world.cap.book(world.slug, "free-estimate", start, name="Ann Lee", phone="", email="ann@x.example")
    run(world)
    before = len(sent(world))   # the booking confirmation only
    world.clock.now = "2026-12-01T17:00:00+00:00"   # 24 hours before 9:00 Dec 2 in Los Angeles
    run(world)
    got = sent(world)
    assert len(got) == before + 1 and got[-1]["channel"] == "email"
    assert "free estimate" in got[-1]["body"].lower() and "Valley Plumbing" in got[-1]["body"]
    assert got[-1]["subject"].startswith("Reminder:")
    world.clock.now = "2026-12-02T15:00:00+00:00"   # 2 hours before
    run(world)
    assert len(sent(world)) == before + 2 and sent(world)[-1]["channel"] == "email"
    assert "STOP" not in sent(world)[-1]["body"]   # no texting words in an email
    # a second booking, cancelled, gets no reminder
    start2 = world.cap.free_times(world.slug, "free-estimate", start=date(2026, 12, 4), days=1)["2026-12-04"][0]["start"]
    other = world.cap.book(world.slug, "free-estimate", start2, name="Bo Diaz", phone="", email="bo@x.example")
    world.cap.cancel_by_token(other["token"])
    world.clock.now = "2026-12-03T17:00:00+00:00"
    run(world)
    subjects = [r["subject"] or "" for r in sent(world)]
    assert sum(s.startswith("Reminder:") for s in subjects) == 1   # only Ann's, never the cancelled booking's
    assert booked


def test_review_request_after_a_finished_job(w):
    workflows.set_review(w.crm, w.owner, w.a, w.client, link="https://g.page/r/valley/review", message="")
    workflows.from_template(w.crm, w.owner, w.a, w.client, "review_after_job")
    pat = w.cap.add_person(w.owner, w.a, w.client, name="Pat", hours=HOURS)
    w.cap.add_type(w.owner, w.a, w.client, name="Repair", minutes=60, people=[pat])
    start = w.cap.free_times(w.slug, "repair", start=date(2026, 11, 30), days=1)["2026-11-30"][0]["start"]
    w.cap.book(w.slug, "repair", start, name="Ann Lee", phone="559-555-0101", email="ann@x.example")
    appt = w.rows("SELECT id FROM appointments")[0]["id"]
    w.cap.set_status(w.owner, w.a, w.client, appt, "completed")
    run(w)   # the worker reaches the wait at once
    w.clock.now = "2026-11-27T21:00:00+00:00"   # more than two hours later
    run(w)
    assert "https://g.page/r/valley/review" in sent(w)[-1]["body"]


def test_review_without_a_link_is_skipped_and_noted(w):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    wf = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Ask", trigger="list", steps=[{"type": "review"}])
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann])
    run(w)
    assert sent(w) == [] and "review link" in w.rows("SELECT note FROM workflow_runs")[0]["note"]


def test_won_deal_starts_its_automation_and_tags_work(w):
    tag = w.crm.create_tag(w.owner, w.a, w.client, name="Customer")
    ann = w.contact(first_name="Ann", email="ann@x.example")
    deal = pipelines.add_deal(w.crm, w.owner, w.a, w.client, contact_id=ann, title="Job", value="100")
    workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Won", trigger="deal_won",
                           steps=[{"type": "tag_add", "tag_id": tag}, {"type": "email", "subject": "Thanks",
                                                                      "body": "Thanks {first_name}!"}])
    won = next(s for s in pipelines.board(w.crm, w.owner, w.a, w.client)["stages"] if s["kind"] == "won")
    pipelines.move_deal(w.crm, w.owner, w.a, w.client, deal, won["id"])
    run(w)
    assert w.rows("SELECT tag_id FROM contact_tags WHERE contact_id = ?", ann) == [{"tag_id": tag}]
    assert sent(w)[-1]["subject"] == "Thanks"


def test_turning_off_stops_waiting_runs_and_other_clients_are_untouched(w):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    wf = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Slow", trigger="list",
                                steps=[{"type": "wait", "amount": 2, "unit": "days"},
                                       {"type": "email", "subject": "Hi", "body": "Hi"}])
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann])
    run(w)
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, active=False)
    assert w.rows("SELECT status FROM workflow_runs")[0]["status"] == "stopped"
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    bo = w.crm.create_contact(w.owner, w.a, other, first_name="Bo", email="bo@x.example")
    wf2 = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Again", trigger="list",
                                 steps=[{"type": "email", "subject": "Hi", "body": "Hi"}])
    with pytest.raises(NotFound):
        workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf2, contact_ids=[bo])


def test_staff_cannot_build_automations_and_steps_are_checked(w):
    with pytest.raises(Forbidden):
        workflows.add_workflow(w.crm, w.staff(), w.a, w.client, name="X", trigger="list",
                               steps=[{"type": "email", "subject": "Hi", "body": "Hi"}])
    with pytest.raises(Invalid):
        workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="X", trigger="list", steps=[{"type": "explode"}])
    with pytest.raises(Invalid):
        workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="X", trigger="nonsense",
                               steps=[{"type": "email", "subject": "Hi", "body": "Hi"}])
    with pytest.raises(Invalid):
        workflows.set_review(w.crm, w.owner, w.a, w.client, link="http://not-secure.example", message="")


def test_missed_call_trigger(w):
    from cryptography.fernet import Fernet

    from gambit.messaging import calls, numbers
    from gambit.messaging.config import MessagingConfig
    from gambit.messaging.runtime import MessagingRuntime
    rt = MessagingRuntime(MessagingConfig("demo", "reply.x", None, Fernet.generate_key().decode(), None), w.crm,
                          start_worker=False)
    with w.crm.transaction() as conn:
        conn.execute("DELETE FROM phone_numbers")
    numbers.buy(rt, w.owner, w.a, w.client, "+15595550000")
    wf = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Missed", trigger="missed_call",
                                steps=[{"type": "tag_add", "tag_id": w.crm.create_tag(w.owner, w.a, w.client, name="Missed")}])
    calls.handle_voice(rt, {"AccountSid": rt.fake_twilio.sid, "CallSid": "CA1", "From": "+15595550199",
                            "To": "+15595550000"})
    assert w.rows("SELECT workflow_id FROM workflow_runs") == [{"workflow_id": wf}]


def test_the_messaging_worker_runs_automations(w):
    from cryptography.fernet import Fernet

    from gambit.messaging.config import MessagingConfig
    from gambit.messaging.runtime import MessagingRuntime
    rt = MessagingRuntime(MessagingConfig("demo", "reply.x", None, Fernet.generate_key().decode(), None), w.crm,
                          start_worker=False)
    ann = w.contact(first_name="Ann", email="ann@x.example")
    wf = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Hello", trigger="list",
                                steps=[{"type": "email", "subject": "Hi", "body": "Hi {first_name}"}])
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann])
    rt.worker.tick()
    assert w.rows("SELECT status FROM workflow_runs")[0]["status"] == "done"


# ---------------------------------------------------------------- 2026-11-24: builder, more ready-made ones, simple conditions
def test_automations_built_from_scratch_start_off(w):
    mine = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Mine", trigger="list", active=False,
                                  steps=[{"type": "email", "subject": "Hi", "body": "Hi"}])
    ready = workflows.from_template(w.crm, w.owner, w.a, w.client, "review_blast")
    assert w.rows("SELECT id, active FROM workflows ORDER BY id") == [{"id": mine, "active": 0}, {"id": ready, "active": 1}]


def test_ready_made_automations_are_grouped_and_all_valid(w):
    expected = {"missed_call_text_back", "welcome_lead", "thank_you_after_job", "referral_ask", "win_back", "no_show_email",
                "checkup_recall", "seasonal_tune_up"}
    assert expected <= set(workflows.TEMPLATES)
    for key, t in workflows.TEMPLATES.items():
        assert t["group"] in workflows.GROUPS, key
        assert not any(d in t["name"] for d in "-–—"), key
        for step in t["steps"]:
            if step["type"] == "text":
                assert step["body"].endswith("Reply STOP to opt out."), key
            for words in (step.get("body", ""), step.get("subject", "")):
                assert "–" not in words and "—" not in words and " - " not in words, key
        workflows.from_template(w.crm, w.owner, w.a, w.client, key)   # every one passes the step checks
    t = workflows.TEMPLATES
    missed = t["missed_call_text_back"]
    assert missed["trigger"] == "missed_call" and "{booking_link}" in missed["steps"][0]["body"]
    assert [s["type"] for s in t["welcome_lead"]["steps"]] == ["email", "wait", "stop_if_replied", "email", "wait",
                                                               "stop_if_replied", "text"]
    assert t["welcome_lead"]["trigger"] == "form" and t["thank_you_after_job"]["trigger"] == "completed"
    assert t["referral_ask"]["trigger"] == "deal_won" and t["win_back"]["trigger"] == "list"
    assert t["no_show_email"]["trigger"] == "no_show" and t["no_show_email"]["steps"][0]["type"] == "email"
    for key, group in (("checkup_recall", "Health and beauty"), ("seasonal_tune_up", "Home services")):
        waits = [s for s in t[key]["steps"] if s["type"] == "wait"]
        assert t[key]["group"] == group and t[key]["trigger"] == "completed"
        assert sum(s["amount"] for s in waits) == 180 and {s["unit"] for s in waits} == {"days"}


def test_go_on_only_with_a_tag_and_stop_if_tagged(w):
    vip = w.crm.create_tag(w.owner, w.a, w.client, name="VIP")
    ann = w.contact(first_name="Ann", email="ann@x.example")
    bo = w.contact(first_name="Bo", email="bo@x.example")
    w.crm.set_contact_tags(w.owner, w.a, w.client, ann, [vip])
    only = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="VIP only", trigger="list",
                                  steps=[{"type": "stop_unless_tag", "tag_id": vip},
                                         {"type": "email", "subject": "For VIPs", "body": "Hi {first_name}"}])
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, only, contact_ids=[ann, bo])
    run(w)
    assert [r["subject"] for r in sent(w)] == ["For VIPs"]
    notes = {r["contact_id"]: (r["status"], r["note"]) for r in w.rows("SELECT contact_id, status, note FROM workflow_runs")}
    assert notes == {ann: ("done", ""), bo: ("stopped", "they do not have the tag VIP")}
    skip = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Not VIPs", trigger="list",
                                  steps=[{"type": "stop_if_tag", "tag_id": vip},
                                         {"type": "email", "subject": "For others", "body": "Hi {first_name}"}])
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, skip, contact_ids=[ann, bo])
    run(w)
    assert [r["subject"] for r in sent(w)] == ["For VIPs", "For others"]
    notes = {r["contact_id"]: (r["status"], r["note"]) for r in w.rows("SELECT contact_id, status, note FROM workflow_runs "
                                                                         "WHERE workflow_id = ?", skip)}
    assert notes == {ann: ("stopped", "they have the tag VIP"), bo: ("done", "")}
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    theirs = w.crm.create_tag(w.owner, w.a, other, name="Theirs")
    for tag in (0, 99999, theirs):
        with pytest.raises(Invalid):
            workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="X", trigger="list",
                                   steps=[{"type": "stop_if_tag", "tag_id": tag},
                                          {"type": "email", "subject": "Hi", "body": "Hi"}])


def test_stop_if_they_booked_since_the_run_started(w):
    pat = w.cap.add_person(w.owner, w.a, w.client, name="Pat", hours=HOURS)
    w.cap.add_type(w.owner, w.a, w.client, name="Free estimate", minutes=60, people=[pat])
    times = [w.cap.free_times(w.slug, "free-estimate", start=date(2026, 12, d), days=1)[f"2026-12-0{d}"][0] for d in (2, 3, 4)]
    w.cap.book(w.slug, "free-estimate", times[0]["start"], name="Bo Diaz", phone="", email="bo@x.example")   # before the run
    ann = w.contact(first_name="Ann", email="ann@x.example")
    cy = w.contact(first_name="Cy", email="cy@x.example")
    bo = w.rows("SELECT id FROM contacts WHERE email = 'bo@x.example'")[0]["id"]
    wf = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Nudge", trigger="list",
                                steps=[{"type": "wait", "amount": 1, "unit": "days"}, {"type": "stop_if_booked"},
                                       {"type": "email", "subject": "Still want a visit?", "body": "Hi {first_name}"}])
    w.clock.now = "2026-11-27T18:05:00+00:00"
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann, bo, cy])
    run(w)
    w.clock.now = "2026-11-27T19:00:00+00:00"
    w.cap.book(w.slug, "free-estimate", times[1]["start"], name="Ann Lee", phone="", email="ann@x.example")
    cancelled = w.cap.book(w.slug, "free-estimate", times[2]["start"], name="Cy Ray", phone="", email="cy@x.example")
    w.cap.cancel_by_token(cancelled["token"])
    before = len(sent(w))
    w.clock.now = "2026-11-28T19:00:00+00:00"
    run(w)
    assert [r["subject"] for r in sent(w)[before:]] == ["Still want a visit?", "Still want a visit?"]
    notes = {r["contact_id"]: (r["status"], r["note"]) for r in w.rows("SELECT contact_id, status, note FROM workflow_runs")}
    assert notes == {ann: ("stopped", "they booked"), bo: ("done", ""), cy: ("done", "")}


# ---------------------------------------------------------------- review fixes (2026-11-24): edited steps never shift runs
def waiting_flow(w):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    wf = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Nudge", trigger="list",
                                steps=[{"type": "email", "subject": "One", "body": "Hi"},
                                       {"type": "wait", "amount": 1, "unit": "days"}, {"type": "stop_if_replied"},
                                       {"type": "email", "subject": "Two", "body": "Hi again"}])
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann])
    run(w)
    return wf


def test_text_edits_keep_waiting_runs(w):
    wf = waiting_flow(w)
    steps = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)["steps"]
    steps[3]["body"], steps[1]["amount"] = "Changed words", 2
    assert workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, steps=steps) == 0
    assert w.rows("SELECT status FROM workflow_runs")[0]["status"] == "active"


@pytest.mark.parametrize("change", ["remove", "add", "kind", "moved"])
def test_a_change_to_the_steps_list_stops_waiting_runs(w, change):
    wf = waiting_flow(w)
    steps = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)["steps"]
    moved = False
    if change == "remove":
        steps.pop(2)   # without this, a waiting run would skip the stop_if_replied
    elif change == "add":
        steps.append({"type": "stop_if_booked"})
    elif change == "kind":
        steps[3] = {"type": "text", "body": "Hi Reply STOP to opt out."}
    else:   # two steps of the same kind swapped: only the page knows it moved them
        steps = [steps[0], steps[1], steps[2], {"type": "email", "subject": "Three", "body": "x"}]
        moved = True
    assert workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, steps=steps, restructured=moved) == 1
    run_row = w.rows("SELECT status, note FROM workflow_runs")[0]
    assert run_row == {"status": "stopped", "note": "stopped: the steps changed"}
    before = len(sent(w))
    w.clock.now = "2026-11-29T19:00:00+00:00"
    run(w)
    assert len(sent(w)) == before   # nothing resent or skipped into


def test_a_reminder_that_cannot_wait_skips_only_its_own_message(w):
    ann = w.contact(first_name="Ann", email="ann@x.example")
    tag = w.crm.create_tag(w.owner, w.a, w.client, name="Done")
    wf = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="No appointment", trigger="list",
                                steps=[{"type": "before_appointment", "hours": 24}, {"type": "tag_add", "tag_id": tag},
                                       {"type": "before_appointment", "hours": 2},
                                       {"type": "email", "subject": "Soon", "body": "See you"},
                                       {"type": "email", "subject": "After", "body": "Thanks"}])
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann])
    run(w)
    assert w.rows("SELECT tag_id FROM contact_tags WHERE contact_id = ?", ann) == [{"tag_id": tag}]   # not skipped
    assert [r["subject"] for r in sent(w)] == ["After"]   # "Soon" was the reminder skipped
