"""Agent skills (2026-12-04, spec docs/superpowers/specs/2026-12-04-agent-skills-design.md): agents that listen for the
customer's reply. Task 1: crm.db v17, agent_jobs rebuilt with turns, a listen window, an inbound channel and actions."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from gambit.crm.store import CrmStore

OLD_AGENT_JOBS = """
CREATE TABLE agent_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id INTEGER NOT NULL,
    client_id INTEGER NOT NULL REFERENCES client_accounts (id) ON DELETE CASCADE,
    run_id INTEGER NOT NULL REFERENCES workflow_runs (id) ON DELETE CASCADE,
    workflow_id INTEGER NOT NULL REFERENCES workflows (id) ON DELETE CASCADE,
    step_index INTEGER NOT NULL CHECK (step_index >= 0),
    contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
    channel TEXT NOT NULL CHECK (channel IN ('sms', 'email')),
    approve INTEGER NOT NULL DEFAULT 0 CHECK (approve IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'working', 'draft', 'sent', 'skipped', 'failed')),
    subject TEXT NOT NULL DEFAULT '' CHECK (length(subject) <= 200),
    body TEXT NOT NULL DEFAULT '' CHECK (length(body) <= 2000),
    reason TEXT NOT NULL DEFAULT '' CHECK (length(reason) <= 200),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decided_by TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX agent_jobs_open ON agent_jobs (run_id, step_index) WHERE status IN ('queued', 'working', 'draft');
CREATE INDEX agent_jobs_status ON agent_jobs (status, created_at);
CREATE INDEX agent_jobs_client ON agent_jobs (client_id, workflow_id, status)
"""

INSERT = ("INSERT INTO agent_jobs (agency_id, client_id, run_id, workflow_id, step_index, contact_id, channel, status{}, "
          "created_at, updated_at) VALUES (1, 1, 1, 1, 0, 1, 'sms', ?{}, 'n', 'n')")


def test_new_file_is_v17_with_listening_jobs(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:   # foreign keys off: no parent rows needed
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 21
        cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_jobs)")}
        assert {"turn", "listen_until", "channel_in", "actions"} <= cols
        indexes = {r[1] for r in conn.execute("PRAGMA index_list(agent_jobs)")}
        assert {"agent_jobs_open", "agent_jobs_status", "agent_jobs_client", "agent_jobs_contact"} <= indexes
        conn.execute(INSERT.format(", turn", ", 1"), ("listening",))
        row = conn.execute("SELECT status, turn, listen_until, channel_in, actions FROM agent_jobs").fetchone()
        assert tuple(row) == ("listening", 1, "", "", "{}")
        conn.execute("UPDATE agent_jobs SET status = 'done'")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE agent_jobs SET status = 'bogus'")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE agent_jobs SET turn = 5")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE agent_jobs SET channel_in = 'fax'")
        # the open index now covers listening: a second open job on the same run step is refused
        conn.execute("UPDATE agent_jobs SET status = 'listening'")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(INSERT.format("", ""), ("queued",))


def test_v16_file_moves_to_v17_and_keeps_agent_jobs(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.isolation_level = None
        conn.execute("DROP TABLE agent_jobs")
        for statement in OLD_AGENT_JOBS.split(";\n"):
            conn.execute(statement)
        conn.execute(INSERT.format(", body", ", 'kept text'"), ("draft",))
        conn.execute("PRAGMA user_version = 16")
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 21
        row = conn.execute("SELECT status, body, turn, actions, listen_until, channel_in FROM agent_jobs").fetchone()
        assert row == ("draft", "kept text", 0, "{}", "", "")
        cascades = {(r[2], r[3]): r[6] for r in conn.execute("PRAGMA foreign_key_list(agent_jobs)")}
        assert cascades == {("client_accounts", "client_id"): "CASCADE", ("workflow_runs", "run_id"): "CASCADE",
                            ("workflows", "workflow_id"): "CASCADE", ("contacts", "contact_id"): "CASCADE"}
        indexes = {r[1] for r in conn.execute("PRAGMA index_list(agent_jobs)")}
        assert {"agent_jobs_open", "agent_jobs_status", "agent_jobs_client", "agent_jobs_contact"} <= indexes
    CrmStore(path)   # opening again changes nothing


# ------------------------------------------------------------------ Task 2: replies and listen_days on AI steps
from test_agents import ai, flow, w  # noqa: E402,F401  (the agents fixtures)

from gambit.automations import agents, workflows  # noqa: E402


def _ai_step(w, wf):
    steps = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)["steps"]
    return next(s for s in steps if s["type"] in workflows.AI_STEPS)


def test_ai_step_fields_default_and_bounds(w):
    def saved(**extra):
        return _ai_step(w, flow(w, {"type": "ai_email", "prompt": "x", **extra}))

    first = saved()
    assert (first["replies"], first["listen_days"]) == (0, 3)
    assert saved(replies=9)["replies"] == 3
    assert saved(replies=-2)["replies"] == 0
    assert saved(replies=2)["replies"] == 2
    assert saved(listen_days=0)["listen_days"] == 1
    assert saved(listen_days=30)["listen_days"] == 7
    assert saved(listen_days=5)["listen_days"] == 5
    odd = saved(replies="lots", listen_days="soon")
    assert (odd["replies"], odd["listen_days"]) == (0, 3)


def test_make_agent_keeps_going_by_default(w):
    wf = agents.make_agent(w.crm, w.owner, w.a, w.client, "new_leads", "", "", "email", True)
    step = _ai_step(w, wf)
    assert (step["replies"], step["listen_days"]) == (agents.MAX_REPLIES, agents.LISTEN_DAYS) == (3, 3)
    off = agents.make_agent(w.crm, w.owner, w.a, w.client, "new_leads", "Quiet", "", "email", True, keep_going=False)
    step = _ai_step(w, off)
    assert (step["replies"], step["listen_days"]) == (0, 3)


def test_start_agent_keeps_going(w):
    card = next(iter(agents.CARDS))
    wf = agents.start_agent(w.crm, w.owner, w.a, w.client, card)
    assert _ai_step(w, wf)["replies"] == 3


# ------------------------------------------------------------------ Task 3: listen after a send, outbox key per turn
from datetime import timedelta  # noqa: E402

from test_agents import advance, ann, jobs, runs, start  # noqa: E402

from gambit.automations import engine  # noqa: E402


def keep(approve=False, **extra):
    return ai("ai_email", approve=approve) | {"replies": 3, "listen_days": 3} | extra


def test_a_sent_message_starts_listening_and_the_run_stays_parked(w):
    wf = flow(w, keep())
    start(w, wf, ann(w))
    agents.run_due(w.msg)
    rows = jobs(w)
    assert [r["status"] for r in rows] == ["sent", "listening"]
    listening = rows[1]
    assert listening["turn"] == 0
    assert listening["listen_until"] == agents.stamp(
        agents.utc_naive(w.clock.now) + timedelta(days=3))
    run = runs(w)[0]
    assert (run["status"], run["step"]) == ("active", 0)
    engine.run_due(w.msg)
    assert (runs(w)[0]["status"], runs(w)[0]["step"]) == ("active", 0)


def test_no_reply_by_listen_until_closes_and_the_run_moves_on(w):
    wf = flow(w, keep())
    start(w, wf, ann(w))
    agents.run_due(w.msg)
    advance(w, days=3, minutes=1)
    agents.run_due(w.msg)
    listening = [j for j in jobs(w) if j["turn"] == 0 and j["status"] != "sent"]
    assert [(j["status"], j["reason"]) for j in listening] == [("done", "no reply")]
    engine.run_due(w.msg)
    assert runs(w)[0]["status"] == "done"


def test_replies_zero_never_listens(w):
    wf = flow(w, ai("ai_email"))
    start(w, wf, ann(w))
    agents.run_due(w.msg)
    engine.run_due(w.msg)
    assert [j["status"] for j in jobs(w)] == ["sent"]
    assert runs(w)[0]["status"] == "done"


def test_a_sent_draft_starts_listening(w):
    wf = flow(w, keep(approve=True))
    start(w, wf, ann(w))
    agents.run_due(w.msg)
    job = jobs(w)[0]
    assert job["status"] == "draft"
    agents.send_draft(w.msg, w.owner, w.a, w.client, job["id"], job["body"], job["subject"])
    assert [j["status"] for j in jobs(w)] == ["sent", "listening"]
    assert runs(w)[0]["step"] == 0 and runs(w)[0]["status"] == "active"


def test_a_turned_off_agent_stops_listening_without_claude(w):
    wf = flow(w, keep())
    start(w, wf, ann(w))
    agents.run_due(w.msg)
    calls = len(w.sdk.calls)
    agents.turn_off(w.crm, w.owner, w.a, w.client, wf)
    agents.run_due(w.msg)
    assert [j["status"] for j in jobs(w)] == ["sent", "skipped"]
    assert len(w.sdk.calls) == calls


def test_a_newer_agent_takes_over_the_listening(w):
    contact = ann(w)
    first = flow(w, keep())
    start(w, first, contact)
    agents.run_due(w.msg)
    second = flow(w, keep())
    start(w, second, contact)
    agents.run_due(w.msg)
    by_status = sorted((j["workflow_id"], j["status"], j["reason"]) for j in jobs(w))
    assert (first, "done", "another agent took over") in by_status
    assert (second, "listening", "") in by_status
    assert {r["id"]: r["status"] for r in runs(w)}[runs(w)[0]["id"]] == "active"
    engine.run_due(w.msg)   # the first run moved on (its agent stopped listening); the second is still parked
    by_workflow = {r["workflow_id"]: (r["status"], r["step"]) for r in runs(w)}
    assert by_workflow[first] == ("done", 1)
    assert by_workflow[second] == ("active", 0)


def test_each_reply_turn_has_its_own_outbox_key(w):
    wf = flow(w, keep())
    start(w, wf, ann(w))
    agents.run_due(w.msg)
    with w.crm.transaction() as conn:
        run = conn.execute("SELECT * FROM workflow_runs").fetchone()
        assert engine._send(w.msg, conn, run, 0, "email", "Second", "Re: drain", turn=1) == ""
        assert engine._send(w.msg, conn, run, 0, "email", "Third", "Re: drain", turn=2) == ""
    keys = [r["idempotency_key"] for r in w.rows("SELECT idempotency_key FROM outbox WHERE kind = 'message' ORDER BY id")]
    assert len(keys) == 3 and len(set(keys)) == 3
    assert keys[1].endswith(":t1") and keys[2].endswith(":t2") and not keys[0].endswith(":t0")


def test_a_reply_turn_is_not_taken_for_a_cancelled_appointment(w):
    """Live 2026-12-07: the turn suffix (``:t1``) was read as an appointment start, so every reply turn of an agent
    with no appointment was cancelled with "appointment cancelled" and never sent."""
    from gambit.messaging.outbox import _stale_reminder
    wf = flow(w, keep())
    start(w, wf, ann(w))
    agents.run_due(w.msg)
    with w.crm.transaction() as conn:
        run = conn.execute("SELECT * FROM workflow_runs").fetchone()
        assert run["appointment_id"] in (None, 0)
        assert _stale_reminder(conn, f"wf:{run['id']}:0:email:t1") is None
        assert _stale_reminder(conn, f"wf:{run['id']}:0:email:t12") is None
        assert _stale_reminder(conn, f"wf:{run['id']}:0:email:2026-12-08T17:00:00") == "appointment cancelled"


def test_resaving_in_the_builder_keeps_replies(w):
    from gambit.web.automation_pages import edited_steps
    wf = flow(w, keep(replies=2, listen_days=5))
    current = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)["steps"]
    form = {"step_0_prompt": "Say hello", "step_0_approve": "0"}   # what the builder page posts
    workflows.update_workflow(w.crm, w.owner, w.a, w.client, wf, steps=edited_steps(current, form))
    step = _ai_step(w, wf)
    assert (step["prompt"], step["approve"], step["replies"], step["listen_days"]) == ("Say hello", False, 2, 5)


# ------------------------------------------------------------------ Task 4: a text or email reply wakes the agent
import json  # noqa: E402
from email.message import EmailMessage  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from gambit.capture import chat  # noqa: E402
from gambit.messaging import email_inbound, sms  # noqa: E402

NUMBER, CALLER, BUCKET = "+15595550000", "+15595550101", "solwise-inbound"


def lee(w):
    return ann(w, phone="559-555-0101")


def text_in(w, body, sid="SMin1"):
    rt = SimpleNamespace(crm=w.crm, msg=w.msg, owns=lambda conn, sid_, client: True)
    sms.handle_inbound(rt, {"AccountSid": "ACfake", "MessageSid": sid, "From": CALLER, "To": NUMBER, "Body": body})


def email_in(w, body, key="mail/1", by_token=True, **headers):
    """A reply as a mail client sends it: to the conversation's own Reply-To address (2026-12-11: only that wakes an
    agent; ``by_token=False`` matches by the sender's address alone)."""
    w.msg.reply_domain = "reply.solwise.example"
    mail = EmailMessage()
    to = "hello@valleyplumbing.example"
    conv = w.rows("SELECT id, reply_token FROM conversations WHERE contact_id = (SELECT id FROM contacts WHERE "
                  "email = 'ann@x.example')")
    if by_token and conv:
        to = f"c{conv[0]['id']}.{conv[0]['reply_token']}@reply.solwise.example"
    mail["From"], mail["To"], mail["Subject"] = "ann@x.example", to, "Re: drain"
    for name, value in headers.items():
        mail[name.replace("_", "-")] = value
    mail["Message-ID"] = f"<{key}@x.example>"
    mail.set_content(body)
    w.aws.objects[(BUCKET, key)] = mail.as_bytes()
    ctx = SimpleNamespace(crm=w.crm, msg=w.msg)
    email_inbound.process_object(ctx, w.a, BUCKET, key, w.aws, failed_checks=False)


def listening(w, **extra):
    wf = flow(w, keep(**extra))
    contact = lee(w)
    start(w, wf, contact)
    agents.run_due(w.msg)
    return wf, contact


def open_jobs(w):
    return [j for j in jobs(w) if j["status"] != "sent"]


def test_a_text_reply_wakes_the_agent(w):
    listening(w)
    text_in(w, "How much is it?")
    (job,) = open_jobs(w)
    assert (job["status"], job["turn"], job["channel_in"]) == ("queued", 1, "sms")


def test_an_email_reply_wakes_the_agent(w):
    listening(w)
    email_in(w, "How much is it?")
    (job,) = open_jobs(w)
    assert (job["status"], job["turn"], job["channel_in"]) == ("queued", 1, "email")


def test_a_reply_matched_only_by_the_senders_address_is_filed_but_wakes_nothing(w):
    listening(w)
    email_in(w, "How much is it?", by_token=False)
    (job,) = open_jobs(w)
    assert job["status"] == "listening"
    assert w.rows("SELECT direction FROM messages WHERE direction = 'in'") == [{"direction": "in"}]


def test_the_same_email_announced_twice_wakes_the_agent_once(w):
    listening(w)
    email_in(w, "How much is it?")
    agents_jobs = open_jobs(w)
    email_in(w, "How much is it?")
    assert open_jobs(w) == agents_jobs and len(w.rows("SELECT id FROM messages WHERE direction = 'in'")) == 1


@pytest.mark.parametrize("headers", [{"Auto_Submitted": "auto-replied"}, {"X_Autoreply": "yes"},
                                     {"Precedence": "bulk"}])
def test_an_automatic_reply_is_filed_but_wakes_nothing(w, headers):
    listening(w)
    email_in(w, "I am out of the office until Monday.", **headers)
    (job,) = open_jobs(w)
    assert job["status"] == "listening"


@pytest.mark.parametrize("body", ["Unsubscribe", "STOP", "Remove me."])
def test_an_email_reply_asking_to_stop_opts_out_and_ends_the_agent(w, body):
    listening(w)
    email_in(w, body)
    assert open_jobs(w) == [] or all(j["status"] == "skipped" for j in open_jobs(w))
    assert runs(w)[0]["status"] == "stopped"
    assert w.rows("SELECT status FROM consents WHERE channel = 'email' ORDER BY id DESC LIMIT 1") == [
        {"status": "opted_out"}]


def test_two_quick_replies_are_one_job(w):
    listening(w)
    text_in(w, "How much is it?")
    text_in(w, "Also, do you come Saturdays?", sid="SMin2")
    (job,) = open_jobs(w)
    assert (job["status"], job["turn"]) == ("queued", 1)


def test_a_chat_message_does_not_wake_the_agent(w):
    listening(w)
    chat.set_chat(w.cap, w.owner, w.a, w.client, on=True, greeting="Hi")
    chat.visitor_send(w.cap, w.slug, None, "Hello from the website")
    (job,) = open_jobs(w)
    assert (job["status"], job["turn"]) == ("listening", 0)


def test_a_reply_from_someone_else_wakes_nothing(w):
    listening(w)
    sms.handle_inbound(SimpleNamespace(crm=w.crm, msg=w.msg, owns=lambda *a: True),
                       {"AccountSid": "ACfake", "MessageSid": "SMx", "From": "+15595559999", "To": NUMBER, "Body": "Hi"})
    assert [j["status"] for j in open_jobs(w)] == ["listening"]


def test_only_the_newest_listening_agent_wakes(w):
    contact = lee(w)
    first, second = flow(w, keep()), flow(w, keep())
    start(w, first, contact)
    agents.run_due(w.msg)
    start(w, second, contact)
    agents.run_due(w.msg)
    text_in(w, "How much is it?")
    by_workflow = {j["workflow_id"]: (j["status"], j["reason"]) for j in open_jobs(w)}
    assert by_workflow[first] == ("done", "another agent took over")
    assert by_workflow[second][0] == "queued"


def test_a_reply_while_a_reply_draft_waits_replaces_the_draft(w):
    wf = flow(w, keep(approve=True))
    start(w, wf, lee(w))
    agents.run_due(w.msg)
    job = jobs(w)[0]
    agents.send_draft(w.msg, w.owner, w.a, w.client, job["id"], job["body"], job["subject"])
    text_in(w, "How much is it?")
    with w.crm.transaction() as conn:   # the reply turn's draft (the worker writes it in a later task)
        conn.execute("UPDATE agent_jobs SET status = 'draft', body = 'Draft', subject = 'Re' WHERE status = 'queued'")
    text_in(w, "Never mind, what about Saturdays?", sid="SMin2")
    rows = jobs(w)
    assert [j["status"] for j in rows] == ["sent", "skipped", "queued"]
    assert rows[1]["reason"] == "they wrote again"
    assert (rows[2]["turn"], rows[2]["step_index"], rows[2]["run_id"]) == (rows[1]["turn"], 0, rows[1]["run_id"]) == (1, 0, 1)
    assert runs(w)[0]["status"] == "active" and runs(w)[0]["step"] == 0   # the run did not move on


@pytest.mark.parametrize("body", ["STOP", "opt out", "Opt-Out", "please opt out", "Please stop", "STOP please",
                                  "opt me out", "Unsubscribe me, thanks"])
def test_stop_closes_listening_and_stops_the_run(w, body):
    listening(w)
    text_in(w, body)
    (job,) = open_jobs(w)
    assert (job["status"], job["reason"]) == ("skipped", "they opted out")
    assert (runs(w)[0]["status"], runs(w)[0]["note"]) == ("stopped", "they opted out")
    assert w.rows("SELECT status FROM consents WHERE channel = 'sms'")[-1]["status"] == "opted_out"


@pytest.mark.parametrize("body", ["Please stop by tomorrow", "Can you cancel my appointment?", "end of the week works"])
def test_ordinary_texts_with_stop_words_are_not_an_opt_out(w, body):
    listening(w)
    text_in(w, body)
    assert w.rows("SELECT status FROM consents WHERE channel = 'sms' AND source = 'stop'") == []
    assert runs(w)[0]["status"] == "active"


# ---------------------------------------------------------------- Task 5: widened schema, guide, turn context, checks
from test_agents import written  # noqa: E402,F401


def test_schema_has_the_actions_with_fixed_lists():
    props = agents.schema()
    assert props["additionalProperties"] is False
    assert set(props["required"]) == {"message", "subject", "skip", "reason", "label", "deal", "hand_over",
                                      "hand_over_reason", "no_contact"} == set(props["properties"])
    assert props["properties"]["label"]["enum"] == [""] + list(agents.LABELS)
    assert props["properties"]["deal"]["enum"] == ["", "next", "lost"]
    assert agents.LABELS == ("Interested", "Not interested", "Has a question", "Wants a call")


def test_unknown_label_or_deal_is_dropped():
    assert agents._check_actions({"label": "VIP", "deal": "won"}) == agents.Actions()
    assert agents._check_actions({}) == agents.Actions()
    assert agents._check_actions("junk") == agents.Actions()
    got = agents._check_actions({"label": "Wants a call", "deal": "next", "hand_over": True,
                                 "hand_over_reason": "Angry\nabout a refund " + "x" * 200, "no_contact": True})
    assert (got.label, got.deal, got.hand_over, got.no_contact) == ("Wants a call", "next", True, True)
    assert "\n" not in got.hand_over_reason and len(got.hand_over_reason) <= 120
    assert agents._check_actions({"hand_over": "yes", "no_contact": 1}) == agents.Actions()   # only a real true counts


def test_the_prompt_has_the_sales_guide_and_honesty():
    text = agents.system_prompt()
    for part in ("one goal", "Is it the total, or the timing?", "automated assistant", "Never claim to be a person",
                 "How to write"):
        assert part in text
    assert "Belfort" not in text and "Straight Line" not in text
    assert "{first_name}" in text and "Do not add an opt out line" in text   # the old rules are all still there


def _stage_deal(w, contact, stage_name):
    from gambit.automations import pipelines
    stage = w.rows("SELECT s.id FROM pipeline_stages s JOIN pipelines p ON p.id = s.pipeline_id WHERE s.name = ?",
                   stage_name) if w.rows("SELECT 1 FROM pipelines") else []
    if not stage:
        with w.crm.transaction() as conn:
            pipelines.ensure_pipeline(conn, w.a, w.client, "2026-11-27T18:00:00+00:00")
        stage = w.rows("SELECT id FROM pipeline_stages WHERE name = ?", stage_name)
    deal = pipelines.add_deal(w.crm, w.owner, w.a, w.client, contact_id=contact, title="Water heater",
                              stage_id=stage[0]["id"])
    with w.crm.transaction() as conn:
        conn.execute("UPDATE workflow_runs SET opportunity_id = ?", (deal,))
    return deal


def _last_content(w):
    return w.sdk.calls[-1]["messages"][0]["content"]


def test_a_reply_turn_tells_claude_the_turn_and_the_stages(w):
    wf = flow(w, keep())
    contact = lee(w)
    start(w, wf, contact)
    _stage_deal(w, contact, "Contacted")
    agents.run_due(w.msg)
    assert "This is the first message" in _last_content(w)
    assert "Their deal's stage: Contacted" in _last_content(w) and "Next stage: Quote sent" in _last_content(w)
    text_in(w, "How much is it?")
    with w.crm.transaction() as conn:
        conn.execute("UPDATE workflow_runs SET opportunity_id = ? WHERE id = 1", (w.rows("SELECT id FROM opportunities")[0]["id"],))
        conn.execute("UPDATE opportunities SET stage_id = (SELECT id FROM pipeline_stages WHERE name = 'Quote sent')")
    agents.run_due(w.msg)
    content = _last_content(w)
    assert "This is reply 1 of 3" in content
    assert "Their deal's stage: Quote sent" in content and "Next stage: " in content
    for label in agents.LABELS:
        assert label in content
    assert "lee@" not in content and "@x.example" not in content and "+1" not in content


# ---------------------------------------------------------------- Task 6: apply the actions, channel, turn limit
import logging  # noqa: E402

from test_agents import sent  # noqa: E402


def reply_turn(w, answer, text="How much is it?", sid="SMin1"):
    """The customer texts, Claude (fake) answers with ``answer``, the worker runs."""
    w.sdk.replies.append(answer)
    text_in(w, text, sid=sid)
    agents.run_due(w.msg)


def tags_of(w, contact):
    return sorted(r["name"] for r in w.rows("SELECT t.name FROM contact_tags c JOIN tags t ON t.id = c.tag_id "
                                            "WHERE c.contact_id = ?", contact))


def stage_of(w):
    return w.rows("SELECT s.name, o.status FROM opportunities o JOIN pipeline_stages s ON s.id = o.stage_id")[0]


def activity(w, action):
    return [r["summary"] for r in w.rows("SELECT summary FROM activity WHERE action = ? ORDER BY id", action)]


def test_label_is_added_and_the_other_agent_labels_removed(w):
    _, contact = listening(w)
    with w.crm.transaction() as conn:   # an owner's own tag, and an "interested" tag in other letters
        conn.execute("INSERT INTO tags (agency_id, client_id, name) VALUES (?, ?, 'interested')", (w.a, w.client))
        conn.execute("INSERT INTO tags (agency_id, client_id, name) VALUES (?, ?, 'VIP')", (w.a, w.client))
        conn.execute("INSERT INTO contact_tags (contact_id, tag_id) SELECT ?, id FROM tags WHERE name = 'VIP'", (contact,))
    reply_turn(w, written(label="Has a question"))
    assert tags_of(w, contact) == ["Has a question", "VIP"]   # created on first use
    reply_turn(w, written(label="Interested"), text="Great, what are your hours?", sid="SMin2")
    assert tags_of(w, contact) == ["VIP", "interested"]   # reused whatever the case; the other agent label is gone
    assert len(w.rows("SELECT 1 FROM tags WHERE lower(name) = 'interested'")) == 1
    assert activity(w, "agent.label") == ["Agent labelled Has a question", "Agent labelled Interested"]


def test_deal_next_moves_to_the_next_open_stage_only(w):
    _, contact = listening(w)
    _stage_deal(w, contact, "Contacted")
    before = len(runs(w))
    reply_turn(w, written(deal="next"))
    assert stage_of(w) == {"name": "Quote sent", "status": "open"}
    assert len(runs(w)) == before   # a move starts no other automation
    reply_turn(w, written(deal="next"), text="And Saturday?", sid="SMin2")   # last open stage: stays
    assert stage_of(w) == {"name": "Quote sent", "status": "open"}
    assert len(runs(w)) == before
    assert activity(w, "agent.deal") == ["Agent moved the deal to Quote sent"]


def test_deal_lost_moves_to_lost_and_never_won(w):
    _, contact = listening(w)
    _stage_deal(w, contact, "Contacted")
    reply_turn(w, written(deal="lost", message="Understood, thank you."))
    assert stage_of(w) == {"name": "Lost", "status": "lost"}
    assert w.rows("SELECT closed_at FROM opportunities")[0]["closed_at"]
    assert [j["status"] for j in jobs(w)] == ["sent", "sent"]   # a lost deal: no more listening
    assert agents._check_actions({"deal": "won"}).deal == ""


def test_no_deal_is_ignored_with_a_note_and_the_message_goes(w):
    listening(w)
    reply_turn(w, written(deal="next", message="Happy to help with that."))
    assert len(sent(w)) == 2
    assert "deal move skipped: no open deal" in runs(w)[0]["note"]
    assert [j["status"] for j in jobs(w)][:2] == ["sent", "sent"]


def test_hand_over_sends_only_a_holding_reply_keeps_sol_quiet_and_stops_the_run(w):
    listening(w)
    reply_turn(w, written(message="Zebra words", hand_over=True, hand_over_reason="They want a refund"))
    assert len(sent(w)) == 2   # the first message, then only the holding reply (owner 2026-12-07), never Claude's words
    assert sent(w)[-1]["body"].startswith(agents.HOLD_TEXT.format(business="Valley Plumbing"))
    job = open_jobs(w)[0]
    assert (job["status"], job["reason"]) == ("skipped", "They want a refund")
    run = runs(w)[0]
    assert (run["status"], run["note"]) == ("stopped", "handed over: They want a refund")
    assert w.rows("SELECT unread FROM conversations")[0]["unread"] >= 1
    quiet = w.rows("SELECT until, reason FROM ai_reply_quiet")
    assert len(quiet) == 1 and quiet[0]["until"] == agents.stamp(agents.utc_naive(w.clock.now) + timedelta(hours=24))
    assert activity(w, "agent.handover") == ["Agent handed this over: They want a refund"]
    assert "Zebra" not in json.dumps(w.rows("SELECT body FROM agent_jobs"))


def test_no_contact_opts_out_of_text_and_email_and_sends_nothing(w):
    _, contact = listening(w)
    reply_turn(w, written(message="Zebra words", no_contact=True))
    assert len(sent(w)) == 1
    for channel in ("sms", "email"):
        assert w.rows("SELECT status FROM consents WHERE contact_id = ? AND channel = ? ORDER BY id DESC", contact,
                      channel)[0]["status"] == "opted_out"
    assert (runs(w)[0]["status"], open_jobs(w)[0]["status"]) == ("stopped", "skipped")
    assert activity(w, "agent.no_contact") == ["Agent recorded an opt out (text and email)"]


def test_no_contact_also_ends_the_contacts_other_open_agents(w):
    """As a STOP text does: another agent's waiting draft for the same contact is skipped and its run stops."""
    _, contact = listening(w)
    other = flow(w, ai(approve=True))
    w.sdk.replies.append(written(message="Hi there, any questions?"))
    start(w, other, contact)
    agents.run_due(w.msg)
    assert [j["status"] for j in jobs(w)] == ["sent", "listening", "draft"]
    reply_turn(w, written(message="", no_contact=True))
    (second,) = [j for j in jobs(w) if j["run_id"] == runs(w)[1]["id"]]
    assert (second["status"], second["reason"]) == ("skipped", "they opted out")
    assert [(r["status"], r["note"]) for r in runs(w)] == [("stopped", "they asked not to be contacted"),
                                                          ("stopped", "they opted out")]


def test_the_team_can_undo_an_agent_opt_out(w):
    """Owner decision 2026-12-05: an agent's opt out is not a STOP text, so a member may opt them back in (with evidence)."""
    _, contact = listening(w)
    reply_turn(w, written(message="", no_contact=True))
    assert {r["source"] for r in w.rows("SELECT source FROM consents WHERE contact_id = ? AND status = 'opted_out'",
                                        contact)} == {"agent"}
    w.crm.record_consent(w.owner, w.a, w.client, contact, channel="sms", status="opted_in", source="manual",
                         evidence="They called and asked us to keep texting")
    assert w.rows("SELECT status FROM consents WHERE contact_id = ? AND channel = 'sms' ORDER BY id DESC",
                  contact)[0]["status"] == "opted_in"


def test_not_interested_sends_the_close_and_does_not_listen(w):
    _, contact = listening(w)
    reply_turn(w, written(label="Not interested", message="No problem, thanks for letting us know."))
    assert len(sent(w)) == 2
    assert [j["status"] for j in jobs(w)] == ["sent", "sent"]
    assert tags_of(w, contact) == ["Not interested"]
    engine.run_due(w.msg)
    assert runs(w)[0]["status"] == "stopped"   # the run ends after the close


def test_a_clear_no_ends_the_run_so_no_later_step_writes(w):
    wf = flow(w, keep(), {"type": "text", "body": "Still interested?"})
    start(w, wf, lee(w))
    agents.run_due(w.msg)
    reply_turn(w, written(label="Not interested", message="No problem, thanks."))
    engine.run_due(w.msg)
    advance(w, days=1)
    engine.run_due(w.msg)
    assert len(sent(w)) == 2
    assert (runs(w)[0]["status"], runs(w)[0]["note"]) == ("stopped", "they said no")


def test_a_member_text_in_the_last_day_does_not_stop_a_first_message(w):
    wf = flow(w, ai("ai_email"))
    contact = lee(w)
    text_in(w, "Hi there")
    w.msg.queue(w.owner, w.a, w.client, contact, channel="sms", body="Hi, Val here.")
    start(w, wf, contact)
    agents.run_due(w.msg)
    assert [j["status"] for j in jobs(w)] == ["sent"]
    assert len(w.sdk.calls) == 1


def test_the_fourth_reply_hands_over_without_claude(w):
    listening(w)
    for n in range(3):
        reply_turn(w, written(), text=f"Question {n}", sid=f"SM{n}")
    assert [j["status"] for j in jobs(w)] == ["sent"] * 4 + ["listening"]   # the 3rd reply still listens once
    calls = len(w.sdk.calls)
    text_in(w, "One more thing", sid="SM9")
    assert (jobs(w)[-1]["status"], jobs(w)[-1]["turn"]) == ("queued", 4)
    agents.run_due(w.msg)
    assert len(w.sdk.calls) == calls
    last = jobs(w)[-1]
    assert (last["status"], last["reason"], last["turn"]) == ("skipped", "the agent wrote 3 replies", 4)
    assert (runs(w)[0]["status"], runs(w)[0]["note"]) == ("stopped", "handed over: the agent wrote 3 replies")
    assert len(sent(w)) == 5   # 4 + the holding reply to their 4th message (owner 2026-12-07)
    assert sent(w)[-1]["body"].startswith(agents.HOLD_TEXT.format(business="Valley Plumbing"))


def test_a_member_wrote_in_the_last_day_hands_over_without_claude(w):
    _, contact = listening(w)
    text_in(w, "How much is it?")
    w.msg.queue(w.owner, w.a, w.client, contact, channel="sms", body="Hi Ann, Val here, I will call you.")
    calls = len(w.sdk.calls)
    agents.run_due(w.msg)
    assert len(w.sdk.calls) == calls
    job = open_jobs(w)[0]
    assert (job["status"], job["reason"]) == ("skipped", "a person is talking with them")
    assert runs(w)[0]["note"] == "handed over: a person is talking with them"
    assert activity(w, "agent.handover") == ["Agent handed this over: a person is talking with them"]


def sms_undeliverable(w, contact):
    phone = w.rows("SELECT phone FROM contacts WHERE id = ?", contact)[0]["phone"]
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO undeliverable (agency_id, channel, address, reason, at) VALUES (?, 'sms', ?, 'x', 'n')",
                     (w.a, phone))


def test_answers_on_the_channel_they_wrote_on_else_its_own_else_hands_over(w):
    _, contact = listening(w)   # the agent's own channel is email
    reply_turn(w, written())
    assert sent(w)[-1]["channel"] == "sms"   # they texted, so the answer is a text
    sms_undeliverable(w, contact)
    reply_turn(w, written(), text="Text me", sid="SMin7")   # texting may not go: the agent's own channel answers
    assert sent(w)[-1]["channel"] == "email"
    with w.crm.transaction() as conn:   # and with no channel left: a person
        conn.execute("UPDATE contacts SET email = ''")
    text_in(w, "Anyone there?", sid="SMin8")
    calls = len(w.sdk.calls)
    agents.run_due(w.msg)
    assert len(w.sdk.calls) == calls
    last = jobs(w)[-1]
    assert (last["status"], last["reason"]) == ("skipped", "could not answer on any channel")
    assert (runs(w)[0]["status"], runs(w)[0]["note"]) == ("stopped", "handed over: could not answer on any channel")


def test_a_reply_by_email_is_answered_by_email(w):
    listening(w)
    email_in(w, "How much is it?")
    w.sdk.replies.append(written())
    agents.run_due(w.msg)
    assert sent(w)[-1]["channel"] == "email"
    assert "Write: an email" in _last_content(w)


def test_every_action_writes_an_activity_row_and_no_message_text_is_logged(w, caplog):
    caplog.set_level(logging.DEBUG)
    _, contact = listening(w)
    _stage_deal(w, contact, "Contacted")
    reply_turn(w, written(message="Quokka quokka pricing", label="Wants a call", deal="next"),
               text="Wombat wombat question")
    assert activity(w, "agent.label") == ["Agent labelled Wants a call"]
    assert activity(w, "agent.deal") == ["Agent moved the deal to Quote sent"]
    for word in ("Quokka", "quokka", "Wombat", "wombat"):
        assert word not in caplog.text


# ---------------------------------------------------------------- Task 7: approve each, actions on the draft
def first_sent(w, **extra):
    """An approve-each agent: the first message is approved and sent, so the agent listens. Returns the contact."""
    _, contact = listening(w, approve=True, **extra)
    [job] = [j for j in jobs(w) if j["status"] == "draft"]
    agents.send_draft(w.msg, w.owner, w.a, w.client, job["id"], job["body"], job["subject"])
    return contact


def waiting(w):
    return agents.drafts(w.crm, w.owner, w.a, w.client)


def test_a_reply_draft_shows_its_actions(w):
    contact = first_sent(w)
    _stage_deal(w, contact, "Contacted")
    reply_turn(w, written(label="Not interested", deal="lost", message="Understood, thank you."))
    [draft] = waiting(w)
    assert draft["turn"] == 1
    assert draft["actions"] == {"label": "Not interested", "deal": "lost", "deal_stage": "Lost"}
    assert tags_of(w, contact) == [] and stage_of(w)["status"] == "open"   # nothing happens until Send


def test_a_draft_without_actions_has_none(w):
    first_sent(w)
    reply_turn(w, written())
    [draft] = waiting(w)
    assert draft["actions"] == {}


def test_send_applies_the_message_and_the_actions(w):
    contact = first_sent(w)
    _stage_deal(w, contact, "Contacted")
    reply_turn(w, written(label="Wants a call", deal="next"))
    [draft] = waiting(w)
    agents.send_draft(w.msg, w.owner, w.a, w.client, draft["id"], "Edited reply", "")
    assert sent(w)[-1]["body"].startswith("Edited reply")
    assert tags_of(w, contact) == ["Wants a call"]
    assert stage_of(w) == {"name": "Quote sent", "status": "open"}
    assert activity(w, "agent.label") == ["Agent labelled Wants a call"]
    assert jobs(w)[-1]["status"] == "listening"   # and the agent listens on


def test_sending_a_clear_no_stops_the_run_without_listening(w):
    contact = first_sent(w)
    reply_turn(w, written(label="Not interested", message="No problem, thanks."))
    [draft] = waiting(w)
    agents.send_draft(w.msg, w.owner, w.a, w.client, draft["id"], draft["body"], "")
    assert tags_of(w, contact) == ["Not interested"]
    assert (runs(w)[0]["status"], runs(w)[0]["note"]) == ("stopped", "they said no")
    assert "listening" not in [j["status"] for j in jobs(w)]


def test_skip_on_a_reply_draft_hands_over(w):
    first_sent(w)
    reply_turn(w, written(label="Interested"))
    [draft] = waiting(w)
    agents.skip_draft(w.msg, w.owner, w.a, w.client, draft["id"])
    job = jobs(w)[-1]
    assert (job["status"], job["reason"]) == ("skipped", "a member skipped the agent's reply")
    run = runs(w)[0]
    assert run["status"] == "stopped" and "a member skipped the agent's reply" in run["note"]
    assert len(w.rows("SELECT 1 FROM ai_reply_quiet")) == 1
    assert w.rows("SELECT unread FROM conversations")[0]["unread"] >= 1
    assert activity(w, "agent.handover") == ["Agent handed this over: a member skipped the agent's reply"]
    assert tags_of(w, w.rows("SELECT id FROM contacts")[0]["id"]) == []   # a skipped reply applies no actions


def test_skip_on_a_first_message_draft_moves_the_run_on_as_before(w):
    wf = flow(w, ai("ai_email", approve=True))
    start(w, wf, ann(w))
    agents.run_due(w.msg)
    [draft] = waiting(w)
    assert draft["turn"] == 0
    agents.skip_draft(w.msg, w.owner, w.a, w.client, draft["id"])
    assert (jobs(w)[0]["status"], jobs(w)[0]["reason"]) == ("skipped", "skipped by a member")
    engine.run_due(w.msg)
    assert runs(w)[0]["status"] == "done"
    assert w.rows("SELECT 1 FROM ai_reply_quiet") == []


def test_hand_over_never_waits_for_approval(w):
    first_sent(w)
    reply_turn(w, written(hand_over=True, hand_over_reason="They want a refund"))
    assert waiting(w) == []
    assert (jobs(w)[-1]["status"], jobs(w)[-1]["reason"]) == ("skipped", "They want a refund")
    assert runs(w)[0]["status"] == "stopped"


# ---------------------------------------------------------------- Task 8: Sol keeps quiet, agent page count
def sol_on(w, monkeypatch, **kw):
    from gambit.messaging import ai_replies
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    ai_replies.set_settings(w.crm, w.owner, w.a, w.client, mode="suggest", texts=True, chat=True, knows="Open Mon to Fri.",
                            tone="Warm.")


def sol_jobs(w):
    return w.rows("SELECT * FROM ai_reply_jobs ORDER BY id")


def test_sol_queues_no_text_job_while_an_agent_holds_the_contact(w, monkeypatch):
    sol_on(w, monkeypatch)
    listening(w)
    text_in(w, "How much is it?")
    assert sol_jobs(w) == []   # the agent holds this contact: Sol stays quiet on texts
    assert len(open_jobs(w)) == 1


def test_sol_still_answers_chat_while_an_agent_listens(w, monkeypatch):
    sol_on(w, monkeypatch)
    listening(w)
    chat.set_chat(w.cap, w.owner, w.a, w.client, on=True, greeting="Hi")
    chat.visitor_send(w.cap, w.slug, None, "Hello from the website")
    assert [j["channel"] for j in sol_jobs(w)] == ["chat"]


def test_sol_is_back_after_listening_ends(w, monkeypatch):
    sol_on(w, monkeypatch)
    listening(w)
    with w.crm.transaction() as conn:
        conn.execute("UPDATE agent_jobs SET status = 'skipped' WHERE status = 'listening'")
    text_in(w, "Do you clean drains?")
    assert [j["channel"] for j in sol_jobs(w)] == ["sms"]


def test_agents_list_counts_handed_over_this_month(w):
    wf = flow(w, keep())
    start(w, wf, lee(w))
    agents.run_due(w.msg)
    w.sdk.replies.append(written(hand_over=True, hand_over_reason="They want a refund"))
    text_in(w, "I want a refund")
    agents.run_due(w.msg)
    [row] = agents.agents(w.crm, w.owner, w.a, w.client)
    assert row["handed_over_this_month"] == 1
    with w.crm.transaction() as conn:   # a handover from an earlier month does not count
        conn.execute("UPDATE workflow_runs SET finished_at = '2026-10-01T00:00:00'")
    [row] = agents.agents(w.crm, w.owner, w.a, w.client)
    assert row["handed_over_this_month"] == 0


def test_a_draft_card_names_a_deal_move_only_when_there_is_a_stage(w):
    contact = first_sent(w)   # no open deal at draft time
    reply_turn(w, written(label="Interested", deal="next"))
    [draft] = waiting(w)
    assert draft["actions"] == {"label": "Interested", "deal": "next", "deal_stage": ""}   # Send still tries the move
    templates = Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates" / "agency"
    card = (templates / "_agent_actions.html").read_text("utf-8")   # one card line, shared by the three pages
    assert "{% if acts.deal_stage %}Move deal to" in card and "{% if acts.deal %}Move deal to" not in card
    for name, var in (("_agent_drafts.html", "d"), ("ai_agents.html", "d"), ("conversation.html", "draft")):
        page = (templates / name).read_text("utf-8")
        assert f'{{% with acts = {var}.actions %}}{{% include "agency/_agent_actions.html" %}}' in page
        assert "Move deal to" not in page


# ---------------------------------------------------------------- final review fixes
@pytest.mark.parametrize("message,extra", [("Hello there, happy to help.", {"hand_over": True, "no_contact": True}),
                                           ("", {"hand_over": True, "hand_over_reason": "A person should"}),
                                           ("", {"no_contact": True})])
def test_replies_zero_ignores_actions(w, message, extra):
    wf = flow(w, ai("ai_email") | {"replies": 0, "listen_days": 3}, {"type": "email", "subject": "Next", "body": "Second."})
    contact = lee(w)
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[contact])
    engine.run_due(w.msg)
    w.sdk.replies.append(written(message=message, label="Interested", deal="lost", **extra))
    agents.run_due(w.msg)
    assert "Labels you may use" not in _last_content(w) and "Next stage" not in _last_content(w)
    assert tags_of(w, contact) == []
    assert w.rows("SELECT 1 FROM consents WHERE status = 'opted_out'") == []
    assert activity(w, "agent.label") == [] and activity(w, "agent.handover") == [] and activity(w, "agent.no_contact") == []
    assert [r["status"] for r in jobs(w)] == ["sent" if message else "skipped"]   # never listening at replies 0
    engine.run_due(w.msg)
    assert runs(w)[0]["status"] != "stopped"
    assert len(sent(w)) == (2 if message else 1)   # the run went on to its next step


def test_replies_zero_deal_is_not_moved(w):
    wf = flow(w, ai("ai_email") | {"replies": 0, "listen_days": 3})
    contact = lee(w)
    workflows.enroll_list(w.crm, w.owner, w.a, w.client, wf, contact_ids=[contact])
    engine.run_due(w.msg)
    _stage_deal(w, contact, "Contacted")
    w.sdk.replies.append(written(deal="lost"))
    agents.run_due(w.msg)
    assert stage_of(w) == {"name": "Contacted", "status": "open"}


def test_sol_still_queues_for_a_turn_zero_agent_draft(w, monkeypatch):
    sol_on(w, monkeypatch)
    listening(w, approve=True)   # the first message waits as a turn 0 draft
    assert [j["status"] for j in jobs(w)] == ["draft"]
    text_in(w, "How much is it?")
    assert [j["channel"] for j in sol_jobs(w)] == ["sms"]


def test_sol_still_queues_when_the_listening_time_has_passed(w, monkeypatch):
    sol_on(w, monkeypatch)
    listening(w)
    with w.crm.transaction() as conn:
        conn.execute("UPDATE agent_jobs SET listen_until = '2020-01-01T00:00:00' WHERE status = 'listening'")
    text_in(w, "Do you clean drains?")
    assert [j["channel"] for j in sol_jobs(w)] == ["sms"]


def test_infinite_replies_and_listen_days_fall_back_to_the_defaults(w):
    wf = flow(w, ai("ai_email") | {"replies": float("inf"), "listen_days": float("inf")})
    step = workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)["steps"][0]
    assert (step["replies"], step["listen_days"]) == (0, 3)


def test_history_shows_the_customers_first_name_as_the_placeholder():
    """Live 2026-12-07: the customer "Lyre Test" of the business "Lyre Test (agent test)": the history read "Hi [name],
    thanks for being a customer of [name] [name]", Claude copied [name] and the reply was held back. The customer's
    first name is shown as {first_name} (the one placeholder an agent may use) and the business's own name is kept;
    other names, emails and phones stay removed."""
    items = [{"direction": "out", "body": "Hi Lyre, thanks for being a customer of Lyre Test. Call Bob Smith at "
                                          "951-234-6831 or bob@x.example."},
             {"direction": "in", "body": "Hi! This is lyre. How can I help?"}]
    text = agents._content({"name": "Lyre Test (agent test)"}, "", "Say hi", "email", [], items, ["Lyre", "Test"],
                           "", "", turn=1, replies=3)
    history = text.split("oldest first", 1)[1]
    assert "Business: Hi {first_name}, thanks for being a customer of Lyre Test." in history
    assert "Customer: Hi! This is {first_name}. How can I help?" in history
    assert "Bob Smith" in history   # not the customer's name: only theirs is removed
    assert "[phone]" in history and "[email]" in history and "951" not in history


def test_history_still_removes_the_customers_last_name():
    items = [{"direction": "in", "body": "This is Ann Lee from Valley Plumbing"}]
    text = agents._content({"name": "Valley Plumbing"}, "", "Say hi", "email", [], items, ["Ann", "Lee"], "", "",
                           turn=1, replies=3)
    assert "Customer: This is {first_name} [name] from Valley Plumbing" in text


def test_the_prompt_has_the_reply_script_and_keeps_the_rules():
    """2026-12-11 (owner: replies "too plain"): the reply script gives a voice, stages and examples; every rule stays."""
    from gambit.automations import reply_script
    text = agents.system_prompt()
    assert reply_script.SCRIPT in text
    assert text.index("Reply script") < text.index("Rules:")   # the rules come last and still win
    for rule in ("Never claim to be a person", "Never: made-up deadlines", "A clear no is respected",
                 "Never make up prices", "Do not add an opt out line", "60 to 140 words"):
        assert rule in text
    assert "friendly and plain" not in text
    assert "Belfort" not in text and "Straight Line" not in text
    for pushy in ("filling up fast", "don't miss out"):   # only ever shown as what not to write
        assert text.count(pushy) == 1 and "Too pushy" in text


def test_emails_get_more_thought_than_texts():
    assert agents.effort_for("Business: B\nWrite: an email\nThe business's instructions") == "medium"
    assert agents.effort_for("Business: B\nWrite: a text message\nThe business's instructions") == "low"


def test_the_script_has_no_placeholder_but_first_name():
    import re
    from gambit.automations import reply_script
    assert set(re.findall(r"\{[^}]*\}", reply_script.SCRIPT)) == {"{first_name}"}
    assert not re.search(r"\[(name|email|phone|address|link)\]", reply_script.SCRIPT)


def test_a_reply_turn_shows_how_the_team_answered_similar_messages(w):
    """2026-12-11: agents learn from the team's sent replies (messaging/learned_answers.py)."""
    wf = flow(w, keep())
    contact = lee(w)
    start(w, wf, contact)
    agents.run_due(w.msg)
    past = w.contact(first_name="Bea", last_name="Cole", phone="559-555-0177")
    with w.crm.transaction() as conn:
        conv = conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, created_at) "
                            "VALUES (?, ?, ?, 'tpast', '2026-01-01T00:00:00')", (w.a, w.client, past)).lastrowid
        for direction, body, who, state, at in (("in", "How much is a water heater flush?", "", "received", "2026-01-01T09:00:00"),
                                                ("out", "A water heater flush is $95, Bea.", "user:1", "sent", "2026-01-01T09:05:00")):
            conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, status, actor, at) "
                         "VALUES (?, ?, ?, 'sms', ?, ?, ?, ?, ?)", (w.a, w.client, conv, direction, body, state, who, at))
    text_in(w, "How much is the water heater flush?")
    agents.run_due(w.msg)
    content = _last_content(w)
    assert "How the team answered similar messages before" in content and "$95" in content and "Bea" not in content
