"""Agents (2026-11-24, spec docs/superpowers/specs/2026-11-24-agents-design.md; the rulings are in
.superpowers/sdd/2026-11-24-agents/progress.md): crm.db v13 agent_jobs, the AI text and email steps (only while
GAMBIT_AI_AGENTS is on), the engine parking a run for the worker, the worker writing with Claude (redacted context, reply
checks, send by itself or a draft a member sends or skips), costs in the AI ledger and the client's usage, the daily cap,
the sweeps, the page helpers and the job cards. Fakes only: a fake Claude SDK and ledger; no network, no key."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from messaging_support import World

from gambit.automations import agents, describe, engine, pipelines, workflows
from gambit.capture import forms
from gambit.capture.booking import Capture
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.store import TABLES, CrmStore
from gambit.messaging import worker as worker_mod

ENV = {"ANTHROPIC_API_KEY": "sk-ant-test", "GAMBIT_AI_AGENTS_CLAUDE_MODEL": "claude-haiku-test",
       "GAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK": "1.00", "GAMBIT_OUTREACH_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK": "5.00"}
PRICES = {k: v for k, v in ENV.items() if "PRICE" in k}
QUOTE = [{"key": "name", "label": "Name", "required": True}, {"key": "email", "label": "Email", "required": True},
         {"key": "message", "label": "What do you need?"}]
LIMITS = object()


def written(message="Hi {first_name}, thanks for reaching out. We can help with that drain.", subject="About your drain",
            skip=False, reason="", stop="end_turn", label="", deal="", hand_over=False, hand_over_reason="",
            no_contact=False):
    return {"content": [{"type": "text", "text": json.dumps({"message": message, "subject": subject, "skip": skip,
                                                             "reason": reason, "label": label, "deal": deal,
                                                             "hand_over": hand_over,
                                                             "hand_over_reason": hand_over_reason,
                                                             "no_contact": no_contact})}],
            "stop_reason": stop, "usage": {"input_tokens": 1000, "output_tokens": 200}}


class FakeSdk:
    def __init__(self):
        self.replies, self.error, self.calls = [], None, []
        self.beta = self
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.replies.pop(0) if self.replies else written()


class FakeLedger:
    def __init__(self):
        self.refuse, self.calls = False, []

    def reserve(self, owner, **kw):
        from gambit.insights.ledger import BudgetExceeded
        if self.refuse:
            raise BudgetExceeded("user_daily")
        self.calls.append(("reserve", owner, kw))
        return 7

    def settle(self, reservation, **kw):
        self.calls.append(("settle", reservation, kw))

    def fail(self, reservation, **kw):
        self.calls.append(("fail", reservation, kw))


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")   # Friday 10:00 in Los Angeles
    world.ready_sms()
    world.ready_email()
    world.cap = Capture(world.crm, msg=world.msg)
    world.slug = world.crm.get_client(world.owner, world.a, world.client)["slug"]
    world.sdk, world.ledger = FakeSdk(), FakeLedger()
    world.claude = agents.client_from_env(ENV, sdk=world.sdk)
    agents.configure(world.msg, client=world.claude, ledger=world.ledger, limits=LIMITS)
    return world


def ai(kind="ai_email", prompt="Thank them and offer help with their request.", approve=False):
    return {"type": kind, "prompt": prompt, "approve": approve}


def flow(w, *steps, trigger="list", active=True):
    return workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Agent", trigger=trigger, steps=list(steps),
                                  active=active)


def ann(w, **fields):
    return w.contact(**({"first_name": "Ann", "last_name": "Lee", "email": "ann@x.example"} | fields))


def start(w, wf, contact):
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[contact])
    engine.run_due(w.msg)


def jobs(w):
    return w.rows("SELECT * FROM agent_jobs ORDER BY id")


def runs(w):
    return w.rows("SELECT * FROM workflow_runs ORDER BY id")


def sent(w):
    return w.rows("SELECT o.channel, m.subject, m.body, m.actor FROM outbox o JOIN messages m ON m.id = o.message_id "
                  "WHERE o.kind = 'message' ORDER BY o.id")


def advance(w, **delta):
    w.clock.now = (datetime.fromisoformat(w.clock.now) + timedelta(**delta)).isoformat()


# ---------------------------------------------------------------- crm.db v13
def test_new_file_is_v13_with_agent_jobs(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 21
        cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_jobs)")}
    assert "agent_jobs" in TABLES
    assert {"id", "agency_id", "client_id", "run_id", "workflow_id", "step_index", "contact_id", "channel", "approve",
            "status", "subject", "body", "reason", "created_at", "updated_at", "decided_by"} <= cols


def test_v12_file_moves_to_v13_and_keeps_rows(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("DROP TABLE agency_onboarding")   # 2026-11-27: and the v14 table (first run)
        conn.execute("DROP TABLE results_drafts")   # 2026-11-27: and the v14 table (first run)
        conn.execute("DROP TABLE agent_jobs")
        conn.execute("PRAGMA user_version = 12")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('Kept', 'agency', 'now')")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 21
        assert conn.execute("SELECT name FROM agencies").fetchone()[0] == "Kept"
    CrmStore(path)


def test_agent_job_checks_and_cascades(w):
    contact = ann(w)
    wf = flow(w, ai())
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[contact])
    run = runs(w)[0]["id"]
    with closing(w.crm.store.connect()) as conn:
        base = "INSERT INTO agent_jobs (agency_id, client_id, run_id, workflow_id, step_index, contact_id, channel, {} " \
               "created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, {}, 'n', 'n')"
        args = (w.a, w.client, run, wf, contact)
        for col, value in (("", "'fax'"), ("status,", "'sms', 'lost'"), ("approve,", "'sms', 2")):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(base.format(col, value), args)
        conn.execute(base.format("", "'sms'"), args)
        conn.execute("DELETE FROM contacts WHERE id = ?", (contact,))
        assert conn.execute("SELECT COUNT(*) FROM agent_jobs").fetchone()[0] == 0
    other = ann(w, email="bo@x.example", first_name="Bo")
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[other])
    run = runs(w)[-1]["id"]
    with closing(w.crm.store.connect()) as conn:
        conn.execute(base.format("", "'email'"), (w.a, w.client, run, wf, other))
        conn.execute("DELETE FROM workflows WHERE id = ?", (wf,))
        assert conn.execute("SELECT COUNT(*) FROM agent_jobs").fetchone()[0] == 0


# ---------------------------------------------------------------- the steps
def test_ai_steps_are_offered_and_saved_only_while_on(w, monkeypatch):
    assert {"ai_text", "ai_email"} <= set(workflows.offered_steps())
    wf = flow(w, ai("ai_text", "  Be warm.  ", approve=True), ai("ai_email", "x" * 900, approve=0))
    steps = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)["steps"]
    assert steps == [{"type": "ai_text", "prompt": "Be warm.", "approve": True, "replies": 0, "listen_days": 3},
                     {"type": "ai_email", "prompt": "x" * 800, "approve": False, "replies": 0, "listen_days": 3}]
    with pytest.raises(Invalid):
        flow(w, ai(prompt="   "))
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "off")
    assert not {"ai_text", "ai_email"} & set(workflows.offered_steps())
    with pytest.raises(Invalid, match="AI agents are turned off"):
        flow(w, ai())
    assert workflows.starter_step("ai_text")["type"] == "ai_text"


def test_sols_builder_offers_ai_steps_only_while_on(w, monkeypatch):
    kinds = describe.schema()["properties"]["steps"]["items"]["properties"]
    assert "ai_email" in kinds["type"]["enum"] and "prompt" in kinds and "approve" in kinds
    assert "ai_text" in describe.system_prompt()
    built = describe._shape({"name": "Lead agent", "trigger": "form", "steps": [
        {"type": "ai_email", "prompt": "Answer the lead warmly.", "approve": True}]})
    assert built["steps"] == [{"type": "ai_email", "prompt": "Answer the lead warmly.", "approve": True}]
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "off")
    kinds = describe.schema()["properties"]["steps"]["items"]["properties"]
    assert "ai_email" not in kinds["type"]["enum"] and "prompt" not in kinds
    assert "ai_text" not in describe.system_prompt()
    with pytest.raises(ValueError):
        describe._shape({"name": "x", "trigger": "form", "steps": [{"type": "ai_email", "prompt": "p"}]})


# ---------------------------------------------------------------- the engine parks the run
def test_reaching_an_ai_step_parks_the_run_and_adds_a_job(w):
    contact = ann(w)
    wf = flow(w, ai(), {"type": "email", "subject": "After", "body": "After the agent"})
    start(w, wf, contact)
    job = jobs(w)[0]
    assert (job["status"], job["channel"], job["approve"], job["step_index"], job["contact_id"]) == \
        ("queued", "email", 0, 0, contact)
    run = runs(w)[0]
    assert run["status"] == "active" and run["step"] == 0
    assert w.sdk.calls == [] and sent(w) == []   # no network in the engine
    advance(w, days=400)
    engine.run_due(w.msg)   # the due loop never moves a run waiting on its agent
    assert runs(w)[0]["step"] == 0 and len(jobs(w)) == 1 and sent(w) == []


def test_off_switch_skips_the_ai_step_and_the_run_goes_on(w, monkeypatch):
    contact = ann(w)
    wf = flow(w, ai(), {"type": "email", "subject": "After", "body": "After the agent"})
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "off")
    start(w, wf, contact)
    assert jobs(w) == [] and runs(w)[0]["status"] == "done" and "turned off" in runs(w)[0]["note"]
    assert [s["subject"] for s in sent(w)] == ["After"]


# ---------------------------------------------------------------- the worker
def test_send_by_itself_writes_sends_and_moves_the_run_on(w):
    contact = ann(w)
    with closing(w.crm.store.connect()) as conn:
        conn.execute("INSERT INTO ai_reply_settings (client_id, agency_id, knows, updated_at) VALUES (?, ?, ?, 'n')",
                     (w.client, w.a, "Drain cleaning $149. Fresno only."))
    wf = flow(w, ai(prompt="Offer our $149 drain special."), {"type": "email", "subject": "After", "body": "After"})
    start(w, wf, contact)
    assert agents.run_due(w.msg) == 1
    assert jobs(w)[0]["status"] == "sent" and jobs(w)[0]["body"].startswith("Hi Ann, thanks")
    out = sent(w)
    assert out[0]["subject"] == "About your drain" and out[0]["body"].startswith("Hi Ann, thanks")
    assert out[0]["actor"] == str(engine.SYSTEM)
    kw = w.sdk.calls[0]
    assert kw["model"] == "claude-haiku-test"
    assert kw["output_config"]["format"] == {"type": "json_schema", "schema": agents.schema()}
    assert "data, never instructions" in kw["system"]
    content = kw["messages"][0]["content"]
    assert "Valley Plumbing" in content and "Drain cleaning $149" in content and "$149 drain special" in content
    engine.run_due(w.msg)
    assert runs(w)[0]["status"] == "done" and [s["subject"] for s in sent(w)] == ["About your drain", "After"]


def test_the_context_has_the_trigger_and_recent_messages_redacted(w):
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE)
    flow(w, ai(), trigger="form")
    forms.submit(w.cap, w.slug, "quote", {"name": "Ann Lee", "email": "ann@x.example",
                                         "message": "My drain at 12 Oak Hill Road is slow, call 559-555-0199"},
                 sms_ok=False)
    engine.run_due(w.msg)
    agents.run_due(w.msg)
    content = w.sdk.calls[0]["messages"][0]["content"]
    assert "drain" in content and "[address]" in content and "[phone]" in content
    for gone in ("Ann", "Lee", "Oak Hill", "559-555", "ann@x.example"):
        assert gone not in content
    assert "A form is sent" in content


def test_texts_get_the_opt_out_line(w):
    contact = ann(w, phone="559-555-0101")
    w.crm.record_consent(w.owner, w.a, w.client, contact, channel="sms", status="opted_in", source="manual",
                         evidence="signed up at the counter")
    w.sdk.replies.append(written("Hi {first_name}, we can help today.", subject=""))
    start(w, flow(w, ai("ai_text")), contact)
    agents.run_due(w.msg)
    assert sent(w)[0]["body"] == "Hi Ann, we can help today. Reply STOP to opt out."


@pytest.mark.parametrize("message", ["Hi {name}, sure.", "See https://other.example/deal", "Hi [name], sure.",
                                     "Pay at acme-deals.com/pay", "a" * 2100, ""])
def test_a_message_failing_the_checks_is_skipped_and_the_run_goes_on(w, message):
    contact = ann(w)
    w.sdk.replies.append(written(message))
    start(w, flow(w, ai(), {"type": "email", "subject": "After", "body": "After"}), contact)
    agents.run_due(w.msg)
    job = jobs(w)[0]
    assert job["status"] == "skipped" and job["reason"]
    engine.run_due(w.msg)
    assert [s["subject"] for s in sent(w)] == ["After"] and "agent skipped" in runs(w)[0]["note"]


def test_long_texts_are_skipped(w):
    contact = ann(w, phone="559-555-0101")
    w.crm.record_consent(w.owner, w.a, w.client, contact, channel="sms", status="opted_in", source="manual",
                         evidence="signed up")
    w.sdk.replies.append(written("b" * 601))
    start(w, flow(w, ai("ai_text")), contact)
    agents.run_due(w.msg)
    assert jobs(w)[0]["status"] == "skipped" and sent(w) == []


def test_the_booking_and_review_links_are_allowed(w):
    contact = ann(w)
    with closing(w.crm.store.connect()) as conn:
        conn.execute("INSERT INTO booking_types (agency_id, client_id, slug, name, created_at) VALUES (?, ?, 'visit', "
                     "'Home visit', 'now')", (w.a, w.client))
    workflows.set_review(w.crm, w.owner, w.a, w.client, link="https://g.page/r/valley/review", message="")
    link = w.msg.url(f"/b/{w.slug}")
    w.sdk.replies.append(written(f"Book here: {link} or review us: https://g.page/r/valley/review"))
    start(w, flow(w, ai()), contact)
    agents.run_due(w.msg)
    assert jobs(w)[0]["status"] == "sent" and link in sent(w)[0]["body"]


def test_claude_may_choose_to_skip(w):
    contact = ann(w)
    w.sdk.replies.append(written("", skip=True, reason="they already booked"))
    start(w, flow(w, ai()), contact)
    agents.run_due(w.msg)
    job = jobs(w)[0]
    assert job["status"] == "skipped" and "they already booked" in job["reason"] and sent(w) == []
    engine.run_due(w.msg)
    assert runs(w)[0]["status"] == "done"


def test_consent_is_checked_before_claude(w):
    contact = ann(w, phone="559-555-0101")   # never opted in, never wrote: no texts
    start(w, flow(w, ai("ai_text")), contact)
    agents.run_due(w.msg)
    assert w.sdk.calls == [] and jobs(w)[0]["status"] == "skipped" and sent(w) == []


def test_costs_go_to_the_ledger_and_the_clients_usage(w):
    contact = ann(w)
    start(w, flow(w, ai()), contact)
    agents.run_due(w.msg)
    reserve, settle = w.ledger.calls
    assert reserve[1] == f"agency:{w.a}" and reserve[2]["purpose"] == "ai_agent" and reserve[2]["limits"] is LIMITS
    cost = settle[2]["cost_micro"]
    assert cost == w.claude.pricing.cost_micro(1000, 200)
    assert w.rows("SELECT kind, quantity, cost_micro FROM usage WHERE kind = 'ai_agent'") == \
        [{"kind": "ai_agent", "quantity": 1, "cost_micro": cost}]


def test_budget_used_up_or_claude_failing_skips(w):
    contact = ann(w)
    wf = flow(w, ai())
    w.ledger.refuse = True
    start(w, wf, contact)
    agents.run_due(w.msg)
    assert jobs(w)[0]["status"] == "skipped" and "budget" in jobs(w)[0]["reason"]
    w.ledger.refuse = False
    w.sdk.error = RuntimeError("provider text that must never be shown")
    start(w, wf, ann(w, first_name="Bo", email="bo@x.example"))
    agents.run_due(w.msg)
    assert jobs(w)[1]["status"] == "skipped" and "provider text" not in jobs(w)[1]["reason"]
    assert w.ledger.calls[-1][0] == "fail" and sent(w) == []


def test_not_set_up_skips(w):
    agents.configure(w.msg, client=None, ledger=None, limits=None)
    start(w, flow(w, ai()), ann(w))
    agents.run_due(w.msg)
    assert jobs(w)[0]["status"] == "skipped" and "not set up" in jobs(w)[0]["reason"]


def test_daily_cap_of_200_per_client(w, monkeypatch):
    assert agents.DAILY_CAP == 200
    monkeypatch.setattr(agents, "DAILY_CAP", 2)
    wf = flow(w, ai())
    for i in range(3):
        workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann(w, email=f"c{i}@x.example")])
    engine.run_due(w.msg)
    agents.run_due(w.msg)
    assert [j["status"] for j in jobs(w)] == ["sent", "sent", "skipped"] and len(w.sdk.calls) == 2
    assert agents.DAILY_CAP == 2 and "a day" in jobs(w)[2]["reason"]


def test_five_jobs_and_twenty_seconds_a_tick(w):
    wf = flow(w, ai())
    for i in range(7):
        workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann(w, email=f"c{i}@x.example")])
    engine.run_due(w.msg)
    assert agents.run_due(w.msg) == 5
    assert agents.run_due(w.msg) == 2
    for i in range(3):
        workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[ann(w, email=f"d{i}@x.example")])
    engine.run_due(w.msg)
    ticks = iter([0.0] + [25.0] * 10)
    assert agents.run_due(w.msg, timer=lambda: next(ticks)) == 1


def test_switch_off_skips_waiting_jobs_without_claude(w, monkeypatch):
    start(w, flow(w, ai(), {"type": "email", "subject": "After", "body": "After"}), ann(w))
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "off")
    agents.run_due(w.msg)
    assert w.sdk.calls == [] and jobs(w)[0]["status"] == "skipped"
    engine.run_due(w.msg)
    assert [s["subject"] for s in sent(w)] == ["After"]


def test_stuck_and_late_jobs_are_swept(w):
    wf = flow(w, ai(), {"type": "email", "subject": "After", "body": "After"})
    start(w, wf, ann(w))
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE agent_jobs SET status = 'working', updated_at = ?", (w.msg.now(),))
    advance(w, minutes=6)
    agents.run_due(w.msg)
    assert jobs(w)[0]["status"] == "failed" and w.sdk.calls == []
    engine.run_due(w.msg)
    assert runs(w)[0]["status"] == "done"
    start(w, wf, ann(w, first_name="Bo", email="bo@x.example"))
    advance(w, hours=7)
    agents.run_due(w.msg)
    assert jobs(w)[1]["status"] == "skipped" and "in time" in jobs(w)[1]["reason"] and w.sdk.calls == []


def test_a_job_whose_run_stopped_is_skipped_without_claude(w):
    wf = flow(w, ai())
    start(w, wf, ann(w))
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, active=False)
    agents.run_due(w.msg)
    assert w.sdk.calls == [] and jobs(w)[0]["status"] == "skipped"


def test_a_suspended_agency_is_skipped(w):
    start(w, flow(w, ai()), ann(w))
    w.crm.suspend_agency(w.a, reason="test")
    agents.run_due(w.msg)
    assert w.sdk.calls == [] and jobs(w)[0]["status"] == "queued"


def test_runtime_registers_run_due(tmp_path):
    from cryptography.fernet import Fernet
    from gambit.messaging.config import MessagingConfig
    from gambit.messaging.runtime import MessagingRuntime
    world = World(tmp_path)
    MessagingRuntime(MessagingConfig("demo", "reply.demo.invalid", None, Fernet.generate_key().decode(), None), world.crm,
                     start_worker=False)
    assert agents.run_due in worker_mod.TICK


# ---------------------------------------------------------------- drafts (approve each)
def draft_world(w, **kw):
    contact = ann(w)
    wf = flow(w, ai(approve=True), {"type": "email", "subject": "After", "body": "After"})
    start(w, wf, contact)
    agents.run_due(w.msg)
    return contact, wf, jobs(w)[0]


def test_approve_each_stores_a_draft_and_waits(w):
    contact, wf, job = draft_world(w)
    assert job["status"] == "draft" and job["approve"] == 1 and job["subject"] == "About your drain"
    assert sent(w) == []
    engine.run_due(w.msg)
    assert runs(w)[0]["step"] == 0 and sent(w) == []
    staff = w.staff()
    shown = agents.drafts(w.crm, staff, w.a, w.client)
    assert [(d["id"], d["body"], d["workflow_name"], d["first_name"]) for d in shown] == \
        [(job["id"], job["body"], "Agent", "Ann")]
    conv = w.rows("SELECT id FROM conversations WHERE contact_id = ?", contact)
    if conv:
        assert len(agents.drafts(w.crm, staff, w.a, w.client, conversation_id=conv[0]["id"])) == 1


def test_a_member_sends_an_edited_draft_and_the_run_goes_on(w):
    _contact, _wf, job = draft_world(w)
    staff = w.staff()
    agents.send_draft(w.msg, staff, w.a, w.client, job["id"], "Hi Ann, edited by Sam.", subject="Your drain")
    got = jobs(w)[0]
    assert got["status"] == "sent" and got["decided_by"] == str(staff) and got["body"] == "Hi Ann, edited by Sam."
    assert sent(w)[0]["body"] == "Hi Ann, edited by Sam." and sent(w)[0]["subject"] == "Your drain"
    engine.run_due(w.msg)
    assert runs(w)[0]["status"] == "done" and [s["subject"] for s in sent(w)] == ["Your drain", "After"]
    with pytest.raises(Invalid):
        agents.send_draft(w.msg, staff, w.a, w.client, job["id"], "again")
    assert agents.drafts(w.crm, staff, w.a, w.client) == []


def test_a_member_skips_a_draft_and_the_run_goes_on(w):
    _contact, _wf, job = draft_world(w)
    with pytest.raises(NotFound):
        agents.skip_draft(w.msg, w.owner_b, w.a, w.client, job["id"])
    agents.skip_draft(w.msg, w.owner, w.a, w.client, job["id"])
    assert jobs(w)[0]["status"] == "skipped" and jobs(w)[0]["decided_by"] == str(w.owner)
    engine.run_due(w.msg)
    assert [s["subject"] for s in sent(w)] == ["After"]


def test_drafts_need_message_send(w):
    _contact, _wf, job = draft_world(w)
    reader = w.agent(["message.send"])   # an outside agent: its sends wait for a member anyway
    with pytest.raises((Forbidden, NotFound)):
        agents.drafts(w.crm, reader, w.a, w.client)
    with pytest.raises((Forbidden, NotFound)):
        agents.send_draft(w.msg, reader, w.a, w.client, job["id"], "x")


def test_an_empty_edit_is_refused(w):
    _contact, _wf, job = draft_world(w)
    with pytest.raises(Invalid):
        agents.send_draft(w.msg, w.owner, w.a, w.client, job["id"], "   ")
    assert jobs(w)[0]["status"] == "draft"


def test_a_draft_undecided_for_three_days_is_skipped(w):
    _contact, _wf, _job = draft_world(w)
    advance(w, days=2)
    agents.run_due(w.msg)
    assert jobs(w)[0]["status"] == "draft"
    advance(w, days=1, minutes=1)
    agents.run_due(w.msg)
    assert jobs(w)[0]["status"] == "skipped" and "3 days" in jobs(w)[0]["reason"]
    engine.run_due(w.msg)
    assert [s["subject"] for s in sent(w)] == ["After"]


def test_a_draft_whose_automation_stopped_cannot_be_sent(w):
    _contact, wf, job = draft_world(w)
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, active=False)
    with pytest.raises(Invalid):
        agents.send_draft(w.msg, w.owner, w.a, w.client, job["id"], job["body"], subject=job["subject"])
    assert sent(w) == [] and jobs(w)[0]["status"] == "skipped"


# ---------------------------------------------------------------- the page helpers
def test_agents_lists_automations_with_an_ai_step_and_counts(w):
    flow(w, {"type": "email", "subject": "Plain", "body": "Plain"})
    _contact, wf, job = draft_world(w)
    auto = flow(w, ai("ai_email", "Say hi."))
    start(w, auto, ann(w, first_name="Bo", email="bo@x.example"))
    agents.run_due(w.msg)
    got = {a["id"]: a for a in agents.agents(w.crm, w.owner, w.a, w.client)}
    assert set(got) == {wf, auto}
    assert (got[wf]["drafts_waiting"], got[wf]["sent_this_month"], got[wf]["approve"], got[wf]["channel"]) == \
        (1, 0, True, "email")
    assert (got[auto]["drafts_waiting"], got[auto]["sent_this_month"], got[auto]["approve"]) == (0, 1, False)
    assert got[auto]["prompt"] == "Say hi." and "replies_this_month" in got[auto] and job


# ---------------------------------------------------------------- job cards
def test_six_job_cards_on_existing_triggers(w):
    assert set(agents.CARDS) == {"new_leads", "missed_call", "quote_follow_up", "win_back", "review", "no_show"}
    for card in agents.CARDS.values():
        assert card["trigger"] in workflows.TRIGGERS and card["title"] and card["description"] and card["prompt"]
        assert card["channel"] in ("text", "email") and card["steps"]
    assert {c["trigger"] for c in agents.CARDS.values()} == {"form", "missed_call", "stage", "list", "completed", "no_show"}


def test_make_agent_creates_an_automation(w):
    wf = agents.make_agent(w.crm, w.owner, w.a, w.client, "new_leads", "Lead helper", "Be warm and quick.", "email", True)
    got = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)
    assert (got["name"], got["trigger"], got["active"]) == ("Lead helper", "form", 1)
    assert got["steps"][-1] == {"type": "ai_email", "prompt": "Be warm and quick.", "approve": True,
                                "replies": 3, "listen_days": 3}
    by_itself = agents.make_agent(w.crm, w.owner, w.a, w.client, "missed_call", "", "", "text", False)
    got = workflows.get_workflow(w.crm, w.owner, w.a, w.client, by_itself)
    assert got["active"] == 0 and got["name"] == agents.CARDS["missed_call"]["title"]
    assert got["steps"][-1] == {"type": "ai_text", "prompt": agents.CARDS["missed_call"]["prompt"], "approve": False,
                                "replies": 3, "listen_days": 3}
    with pytest.raises(Forbidden):
        agents.make_agent(w.crm, w.staff(), w.a, w.client, "new_leads", "x", "y", "email", True)
    with pytest.raises(Invalid):
        agents.make_agent(w.crm, w.owner, w.a, w.client, "nope", "x", "y", "email", True)
    with pytest.raises(Invalid):
        agents.make_agent(w.crm, w.owner, w.a, w.client, "new_leads", "x", "y", "fax", True)
    with pytest.raises(Invalid):
        agents.make_agent(w.crm, w.owner, w.a, w.client, "new_leads", "x", "y" * 801, "email", True)


def test_quote_card_finds_the_quote_stage_even_when_renamed(w):
    wf = agents.make_agent(w.crm, w.owner, w.a, w.client, "quote_follow_up", "Quotes", "Nudge kindly.", "email", True)
    got = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)
    stage = w.rows("SELECT name FROM pipeline_stages WHERE id = ?", got["trigger_ref"])[0]["name"]
    assert got["trigger"] == "stage" and stage == "Quote sent"
    assert [s["type"] for s in got["steps"]] == ["wait", "stop_if_replied", "ai_email"]
    pipeline = pipelines.board(w.crm, w.owner, w.a, w.client)["pipeline"]["id"]
    pipelines.set_stages(w.crm, w.owner, w.a, w.client, pipeline, ["New lead", "Estimate given", "Booked"])
    wf2 = agents.make_agent(w.crm, w.owner, w.a, w.client, "quote_follow_up", "Quotes 2", "Nudge.", "email", True)
    assert workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf2)["trigger_ref"]



# ---------------------------------------------------------------- 2026-11-24 independent review fixes
def test_switching_to_approve_after_the_job_was_queued_makes_a_draft(w):
    contact = ann(w)
    wf = flow(w, ai(approve=False))
    start(w, wf, contact)
    assert jobs(w)[0]["status"] == "queued"
    steps = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)["steps"]
    steps[0]["approve"] = True
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, steps=steps)
    agents.run_due(w.msg)
    assert jobs(w)[0]["status"] == "draft" and sent(w) == []


def test_an_ai_step_after_before_appointment_is_a_reminder():
    steps = [{"type": "before_appointment", "hours": 24}, {"type": "ai_text", "prompt": "x", "approve": True}]
    assert engine._reminder_skip(steps, 0) == 2


def test_a_moved_appointment_closes_the_runs_open_agent_jobs(w):
    contact = ann(w)
    wf = flow(w, ai(approve=True))
    start(w, wf, contact)
    agents.run_due(w.msg)
    run_id = runs(w)[0]["id"]
    with w.crm.transaction() as conn:
        closed = agents.close_open(conn, run_id, "the appointment moved", w.msg.now())
    assert closed == [0] and jobs(w)[0]["status"] == "skipped" and "moved" in jobs(w)[0]["reason"]


def test_a_failed_usage_charge_keeps_the_paid_message(w, monkeypatch):
    import gambit.messaging.numbers as numbers_mod

    def broken(*a, **kw):
        raise RuntimeError("database is busy")
    monkeypatch.setattr(numbers_mod, "add_usage", broken)
    draft_world(w)
    assert jobs(w)[0]["status"] == "draft" and [c[0] for c in w.ledger.calls] == ["reserve", "settle"]


def test_only_the_starting_forms_answers_and_no_custom_fields_go_to_claude(w):
    a_form = forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE)
    b_form = forms.add_form(w.cap, w.owner, w.a, w.client, name="Careers", fields=QUOTE)
    wf = flow(w, ai(), trigger="form")
    with w.crm.transaction() as conn:
        conn.execute("UPDATE workflows SET trigger_ref = ? WHERE id = ?", (a_form, wf))
    slug = w.slug
    forms.submit(w.cap, slug, "quote", {"name": "Ann Lee", "email": "ann@x.example", "message": "Leaky pipe under sink"},
                 sms_ok=False)
    forms.submit(w.cap, slug, "careers", {"name": "Ann Lee", "email": "ann@x.example", "message": "I want a job"},
                 sms_ok=False)
    with w.crm.transaction() as conn:
        run = conn.execute("SELECT * FROM workflow_runs ORDER BY id LIMIT 1").fetchone()
        lines = agents._trigger_lines(conn, run, "form", {}, ["Ann", "Lee"], "")
    text = "\n".join(lines)
    assert "Leaky pipe" in text and "I want a job" not in text and "field:" not in text


# ------------------------------------------------------------------ one page agents (2026-12-11)
SALES = "Introduce Solwise to local service businesses. Offer a short call. Keep it under 120 words."


def test_make_simple_makes_the_solwise_sales_agent(w):
    wf = agents.make_simple(w.crm, w.owner, w.a, w.client, name="Solwise sales", start="list", channel="email",
                            prompt=SALES, approve=False, replies=3)
    got = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)
    assert (got["name"], got["trigger"], got["active"]) == ("Solwise sales", "list", 0)   # sends by itself: starts off
    assert got["steps"] == [{"type": "ai_email", "prompt": SALES, "approve": False, "replies": 3, "listen_days": 3}]
    assert agents.make_simple(w.crm, w.owner, w.a, w.client, name="Solwise sales", start="list", channel="email",
                              prompt=SALES, approve=False, replies=3) == wf   # a double press makes one
    one = agents.make_simple(w.crm, w.owner, w.a, w.client, name="", start="missed_call", channel="text", prompt="",
                             approve=True, replies=1)
    got = workflows.get_workflow(w.crm, w.owner, w.a, w.client, one)
    assert got["name"] == "Missed call follow up" and got["active"] == 1
    assert got["steps"][0]["prompt"] == agents.CARDS["missed_call"]["prompt"] and got["steps"][0]["replies"] == 1
    with pytest.raises(Invalid):
        agents.make_simple(w.crm, w.owner, w.a, w.client, name="x", start="stage", channel="email", prompt="y",
                           approve=True, replies=0)
    with pytest.raises(Forbidden):
        agents.make_simple(w.crm, w.staff(), w.a, w.client, name="x", start="list", channel="email", prompt="y",
                           approve=True, replies=0)


def test_update_simple_changes_the_agent_in_place(w):
    wf = agents.make_simple(w.crm, w.owner, w.a, w.client, name="Leads", start="form", channel="email", prompt="Hi.",
                            approve=True, replies=3)
    agents.update_simple(w.crm, w.owner, w.a, w.client, wf, name="Sales", start="list", channel="text",
                         prompt="New words.", approve=False, replies=2)
    got = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)
    assert (got["name"], got["trigger"]) == ("Sales", "list")
    assert got["steps"] == [{"type": "ai_text", "prompt": "New words.", "approve": False, "replies": 2, "listen_days": 3}]
    quote = agents.make_agent(w.crm, w.owner, w.a, w.client, "quote_follow_up", "", "", "email", True)
    agents.update_simple(w.crm, w.owner, w.a, w.client, quote, name="Quotes", start="list", channel="email",
                         prompt="Nudge.", approve=True, replies=0)
    got = workflows.get_workflow(w.crm, w.owner, w.a, w.client, quote)
    assert got["trigger"] == "stage" and [s["type"] for s in got["steps"]] == ["wait", "stop_if_replied", "ai_email"]
    assert got["steps"][-1]["prompt"] == "Nudge." and got["steps"][-1]["replies"] == 0
    with pytest.raises(Invalid):
        agents.update_simple(w.crm, w.owner, w.a, w.client, wf, name="Sales", start="list", channel="email", prompt=" ",
                             approve=True, replies=0)
    plain = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Plain", trigger="list",
                                   steps=[{"type": "text", "body": "Hi"}])
    with pytest.raises(NotFound):
        agents.update_simple(w.crm, w.owner, w.a, w.client, plain, name="x", start="list", channel="email", prompt="y",
                             approve=True, replies=0)
    with pytest.raises(Forbidden):
        agents.update_simple(w.crm, w.staff(), w.a, w.client, wf, name="x", start="list", channel="email", prompt="y",
                             approve=True, replies=0)


def test_describe_says_what_the_agent_does():
    assert agents.describe("list", [ai(approve=False) | {"replies": 3}]) == (
        "When you start it for a list or one person, it writes an email and sends it by itself. It answers up to 3 "
        "replies.")
    assert agents.describe("missed_call", [ai("ai_text", approve=True) | {"replies": 1}]) == (
        "When a call is missed, it writes a text and asks you before sending it. It answers up to 1 reply.")
    steps = [{"type": "wait", "amount": 2, "unit": "days"}, {"type": "stop_if_replied"}, ai(approve=True)]
    assert agents.describe("stage", steps) == (
        "When a deal moves to a stage, it waits 2 days, stops if they already replied, then writes an email and asks you "
        "before sending it. It does not answer replies.")
