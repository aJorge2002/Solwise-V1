"""Start outreach from one agent (2026-12-11): recipient email, review the first email, Send & enable replies, and the
same agent answers the replies in that conversation. Fakes only: a fake Claude SDK, fake SES, no network, no key."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from test_agent_skills import email_in, keep
from test_agents import advance, flow, jobs, runs, w, written  # noqa: F401  (w: the agents world)

from gambit.automations import agents, engine, outreach
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.messaging import email_inbound, email_send, outbox
from gambit.messaging.service import MessagingService, Providers

ANN = "ann@x.example"


def two_agents(w, approve=False):
    a = flow(w, keep(approve=approve) | {"prompt": "Agent A: introduce Valley Plumbing drain cleaning."})
    b = flow(w, keep() | {"prompt": "Agent B: ask for a review."})
    return a, b


def begin(w, wf, email=ANN, **names):
    run = outreach.start(w.msg, w.owner, w.a, w.client, wf, email, **names)
    engine.run_due(w.msg)   # the run reaches the agent's step
    agents.run_due(w.msg)   # the agent writes its first email
    return run


def page(w, wf, run):
    return outreach.view(w.msg, w.owner, w.a, w.client, wf, run)


def send(w, wf, run, subject=None, body=None):
    draft = page(w, wf, run)["draft"]
    return outreach.send(w.msg, w.owner, w.a, w.client, wf, run, draft["id"],
                         draft["subject"] if subject is None else subject, draft["body"] if body is None else body)


@pytest.fixture(autouse=True)
def ses(monkeypatch):
    monkeypatch.setitem(outbox.SENDERS, "email", email_send.send_row)   # as email_inbound.register does at start


def deliver(w):
    """The worker's outbox pass, with fake SES."""
    with w.crm.transaction() as conn:
        due = outbox.claim_due(conn, w.msg.now())
    for row in due:
        outbox.send_one(w.msg, row)


def outbox_rows(w):
    return w.rows("SELECT status, idempotency_key FROM outbox WHERE kind = 'message' ORDER BY id")


def sent_and_listening(w, approve=False):
    a, b = two_agents(w, approve)
    run = begin(w, a)
    send(w, a, run)
    return a, b, run


# ------------------------------------------------------------------ ownership and the first email
def test_the_first_email_waits_for_review_even_when_the_agent_sends_by_itself(w):
    a, _b = two_agents(w)
    run = begin(w, a, first_name="Ann")
    got = page(w, a, run)
    assert got["status"] == outreach.ATTENTION and got["draft"]["body"].startswith("Hi Ann")
    assert got["sender"] == "Valley Plumbing <hello@valleyplumbing.example>" and got["contact"]["email"] == ANN
    assert outbox_rows(w) == []   # nothing goes before the member presses Send


def test_agent_a_keeps_the_outreach_and_answers_the_reply_with_its_own_words_and_facts(w):
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO ai_reply_settings (client_id, agency_id, knows, updated_at) VALUES (?, ?, ?, 'now') "
                     "ON CONFLICT(client_id) DO UPDATE SET knows = excluded.knows",
                     (w.client, w.a, "Drain cleaning is $149. We serve Fresno."))
    a, b, run = sent_and_listening(w)
    assert [(j["workflow_id"], j["status"]) for j in jobs(w)] == [(a, "sent"), (a, "listening")]
    assert page(w, a, run)["status"] == outreach.SENDING
    deliver(w)
    assert page(w, a, run)["status"] == outreach.AWAITING
    email_in(w, "How much is a drain cleaning?")
    assert page(w, a, run)["status"] == outreach.RESPONDING
    agents.run_due(w.msg)
    content = w.sdk.calls[-1]["messages"][0]["content"]
    content = content if isinstance(content, str) else str(content)
    assert "Agent A: introduce" in content and "Agent B" not in content and "$149" in content
    assert {j["workflow_id"] for j in jobs(w)} == {a} and runs(w)[0]["workflow_id"] == a
    assert [r["status"] for r in outbox_rows(w)] == ["sent", "queued"]   # one first email, one answer


def test_one_send_makes_one_message_and_a_second_press_changes_nothing(w):
    a, _b = two_agents(w)
    run = begin(w, a)
    assert outreach.start(w.msg, w.owner, w.a, w.client, a, ANN.upper()) == run   # Start pressed again
    draft = page(w, a, run)["draft"]
    send(w, a, run)
    with pytest.raises(Invalid):
        outreach.send(w.msg, w.owner, w.a, w.client, a, run, draft["id"], draft["subject"], draft["body"])
    assert len(outbox_rows(w)) == 1 and len(w.rows("SELECT id FROM contacts")) == 1


def test_a_reply_arriving_before_the_email_has_even_left_finds_the_agent(w):
    a, _b, run = sent_and_listening(w)
    assert outbox_rows(w)[0]["status"] == "queued"   # not sent yet
    email_in(w, "Yes, tell me more")
    assert [j["status"] for j in jobs(w)][-1] == "queued"


def test_a_restarted_worker_keeps_the_assignment_and_answers(w):
    a, _b, run = sent_and_listening(w)
    deliver(w)
    fresh = MessagingService(w.crm, lambda agency_id, client_id=None: Providers(w.twilio, w.aws))   # a new process
    agents.configure(fresh, client=w.claude, ledger=w.ledger, limits=object())
    w.msg = fresh
    email_in(w, "Do you come Saturdays?")
    agents.run_due(fresh)
    assert [j["status"] for j in jobs(w)] == ["sent", "sent", "listening"]
    assert {j["workflow_id"] for j in jobs(w)} == {a}


# ------------------------------------------------------------------ pause, take over, opt out, hand over
def test_take_over_before_a_queued_answer_goes_cancels_it_and_the_agent_stays_quiet(w):
    a, _b, run = sent_and_listening(w)
    deliver(w)
    email_in(w, "How much?")
    agents.run_due(w.msg)   # the answer is queued in the outbox, not yet sent
    outreach.take_over(w.msg, w.owner, w.a, w.client, a, run)
    assert [r["status"] for r in w.rows("SELECT status FROM outbox ORDER BY id")] == ["sent", "cancelled"]
    email_in(w, "Hello?", key="mail/2")
    agents.run_due(w.msg)
    assert page(w, a, run)["status"] == outreach.PAUSED
    assert all(j["status"] in ("sent", "skipped") for j in jobs(w))
    outreach.resume(w.msg, w.owner, w.a, w.client, a, run)
    assert jobs(w)[-1]["status"] == "listening" and page(w, a, run)["status"] == outreach.AWAITING


def test_take_over_while_the_agent_is_writing_sends_nothing(w):
    a, _b, run = sent_and_listening(w)
    deliver(w)
    email_in(w, "How much?")
    job = jobs(w)[-1]
    real = agents._write

    def taken_over_meanwhile(msg, eng, job_id, now):
        outreach.take_over(w.msg, w.owner, w.a, w.client, a, run)
        real(msg, eng, job_id, now)
    agents._write = taken_over_meanwhile
    try:
        agents._work(w.msg, job["id"])
    finally:
        agents._write = real
    assert len(outbox_rows(w)) == 1


def test_the_unsubscribe_link_stops_the_agent_at_once_and_blocks_a_new_outreach(w):
    a, _b, run = sent_and_listening(w)
    contact = runs(w)[0]["contact_id"]
    rt = SimpleNamespace(crm=w.crm, msg=w.msg)
    assert email_inbound.unsubscribe(rt, email_send.unsubscribe_token(w.msg.secret, w.client, contact))
    assert runs(w)[0]["status"] == "stopped" and jobs(w)[-1]["status"] == "skipped"
    assert page(w, a, run)["status"] == outreach.PAUSED
    with pytest.raises(Invalid, match="opted out"):
        outreach.start(w.msg, w.owner, w.a, w.client, a, ANN)


def test_a_missing_fact_hands_over_with_only_the_holding_reply_and_an_alert(w):
    """Live 2026-12-11: "Speak to a human." was handed over, but the reviewed first email had made the reply job look
    approve-each, so the customer got no holding reply."""
    a, _b, run = sent_and_listening(w)
    assert jobs(w)[-1]["approve"] == 0   # the agent sends by itself; only its first email was reviewed
    deliver(w)
    email_in(w, "Can you do it for $50?")
    w.sdk.replies.append(written(message="Zebra words", hand_over=True, hand_over_reason="price not in the facts"))
    agents.run_due(w.msg)
    got = page(w, a, run)
    assert got["status"] == outreach.ATTENTION and "price not in the facts" in got["detail"]
    keys = [r["idempotency_key"] for r in outbox_rows(w)]
    assert len(keys) == 2 and keys[1].startswith("agent-hold:")   # the holding reply, never Claude's words
    assert "Zebra" not in str(w.rows("SELECT body FROM messages"))
    assert len(w.rows("SELECT id FROM outbox WHERE channel = 'notify_email'")) == 1   # the team is alerted


def test_an_approve_each_outreach_agent_still_sends_no_holding_reply(w):
    a, _b = two_agents(w, approve=True)
    run = begin(w, a)
    send(w, a, run, subject="Drain cleaning in Fresno", body="Hi Ann, we clean drains in Fresno. Interested?")
    assert jobs(w)[-1]["approve"] == 1
    deliver(w)
    email_in(w, "Can you do it for $50?")
    w.sdk.replies.append(written(message="", hand_over=True, hand_over_reason="price not in the facts"))
    agents.run_due(w.msg)
    assert len(outbox_rows(w)) == 1


def test_when_claude_cannot_write_the_member_writes_the_first_email(w):
    a, _b = two_agents(w)
    w.sdk.error = RuntimeError("down")
    run = begin(w, a)
    got = page(w, a, run)
    assert got["draft"]["body"] == "" and "write it yourself" in got["draft"]["reason"]
    w.sdk.error = None
    send(w, a, run, subject="Drain cleaning in Fresno", body="Hi Ann, we clean drains in Fresno. Interested?")
    assert [j["status"] for j in jobs(w)] == ["sent", "listening"]


def test_a_first_email_never_pretends_to_be_a_reply(w):
    a, _b = two_agents(w)
    w.sdk.replies.append(written(subject="Re: your drain"))
    run = begin(w, a)
    assert page(w, a, run)["draft"]["subject"] == "your drain"


def test_the_first_email_carries_the_offer_line_address_and_unsubscribe(w):
    a, _b, run = sent_and_listening(w)
    deliver(w)
    raw = w.aws.sent[0]["raw"].decode()
    assert "This is a business offer from Valley Plumbing." in raw and "1 Main St, Fresno" in raw and "/u/e/" in raw
    assert f"Reply-To: c" in raw


# ------------------------------------------------------------------ readiness and other accounts
def test_problems_name_what_to_fix(w):
    a, _b = two_agents(w)
    one_shot = flow(w, keep() | {"replies": 0})
    with w.crm._reading() as conn:
        assert outreach.problems(conn, w.a, w.client, a) == []
        assert outreach.problems(conn, w.a, w.client, one_shot)[0][1] == "rules"
    with pytest.raises(Invalid):
        outreach.start(w.msg, w.owner, w.a, w.client, one_shot, ANN)
    with pytest.raises(Invalid):
        outreach.start(w.msg, w.owner, w.a, w.client, a, "not an email")


def test_another_agency_cannot_see_or_touch_the_outreach(w):
    a, _b, run = sent_and_listening(w)
    for call in (lambda: outreach.view(w.msg, w.owner_b, w.b, w.client, a, run),
                 lambda: outreach.view(w.msg, w.owner_b, w.a, w.client, a, run),
                 lambda: outreach.take_over(w.msg, w.owner_b, w.b, w.client, a, run),
                 lambda: outreach.start(w.msg, w.owner_b, w.b, w.client, a, ANN)):
        with pytest.raises((NotFound, Forbidden)):
            call()
    assert runs(w)[0]["status"] == "active"


def test_an_ordinary_list_run_is_not_an_outreach_page(w):
    a, _b = two_agents(w)
    from test_agents import ann, start
    start(w, a, ann(w))
    with pytest.raises(NotFound):
        page(w, a, runs(w)[0]["id"])


# ------------------------------------------------------------------ the pages
from test_agency_web import text  # noqa: E402
from test_agents_web import env, world  # noqa: E402,F401  (fixtures)
from test_agents import ENV, FakeLedger, FakeSdk  # noqa: E402

from gambit.automations import workflows  # noqa: E402


def csrf_of(client):
    client.get("/agency")
    with client.session_transaction() as s:
        return s["csrf"]


def test_click_the_agent_start_outreach_review_and_send(env, world):
    client, agency, actor, c, rt = world
    agents.configure(rt.msg, client=agents.client_from_env(ENV, sdk=FakeSdk()), ledger=FakeLedger(), limits=object())
    wf = workflows.add_workflow(env.svc, actor, agency, c, name="Sales helper", trigger="list", active=True,
                                steps=[{"type": "ai_email", "prompt": "Introduce us.", "approve": False, "replies": 3}])
    listing = text(client.get(f"/agency/c/{c}/ai-agents"))
    assert f"/agency/agents-hub/{c}/{wf}" in listing   # each agent opens its own page
    agent_page = text(client.get(f"/agency/agents-hub/{c}/{wf}"))
    assert "Start outreach" in agent_page and "hello@valleyplumbing.example" in agent_page
    token = csrf_of(client)
    got = client.post(f"/agency/agents-hub/{c}/{wf}/outreach", data={"csrf": token, "email": "ann@x.example"})
    where = got.headers["Location"]
    assert "/outreach/" in where and "writing the first email" in text(client.get(where))
    engine.run_due(rt.msg)
    agents.run_due(rt.msg)
    review = text(client.get(where))
    assert "Send &amp; enable replies" in review or "Send & enable replies" in review
    assert "After sending, Sales helper will automatically respond to replies in this conversation." in review
    job = rt.crm.store.connect().execute("SELECT id FROM agent_jobs WHERE status = 'draft'").fetchone()[0]
    for _ in range(2):   # a double click
        client.post(where, data={"csrf": token, "op": "send", "job": job, "subject": "Drains in Fresno",
                                 "body": "Hi Ann, we clean drains in Fresno. Would that help?"})
    done = text(client.get(where))
    assert "Awaiting reply" in done or "Sending" in done
    assert "Pause and take over" in done and "Drains in Fresno" in done
    assert rt.crm.store.connect().execute("SELECT COUNT(*) FROM outbox WHERE kind = 'message'").fetchone()[0] == 1


def test_a_missing_sending_address_is_explained_with_a_link(env, world):
    client, agency, actor, c, rt = world
    with rt.crm.store.connect() as conn:
        conn.execute("DELETE FROM email_domains")
    wf = workflows.add_workflow(env.svc, actor, agency, c, name="Sales helper", trigger="list", active=True,
                                steps=[{"type": "ai_email", "prompt": "Introduce us.", "approve": False, "replies": 3}])
    agent_page = text(client.get(f"/agency/agents-hub/{c}/{wf}"))
    assert "no verified address to send email from" in agent_page and f"/agency/c/{c}/messaging" in agent_page
    assert "Write the first email" not in agent_page


def test_readiness_lists_what_the_business_still_lacks(w):
    with w.crm.transaction() as conn:
        found = outreach.readiness(conn, w.client, "email")
        assert [where for _text, where in found] == ["website", "facts"]   # the world has a sender and an address
        conn.execute("UPDATE client_accounts SET website = '', address = '' WHERE id = ?", (w.client,))
        conn.execute("DELETE FROM email_domains")
        conn.execute("DELETE FROM phone_numbers")
        assert [where for _t, where in outreach.readiness(conn, w.client, "email")] == ["website", "facts", "email", "client"]
        assert [where for _t, where in outreach.readiness(conn, w.client, "text")] == ["website", "facts", "text"]
        conn.execute("UPDATE client_accounts SET website = 'valleyplumbing.example' WHERE id = ?", (w.client,))
        conn.execute("INSERT INTO ai_reply_settings (client_id, agency_id, knows, updated_at) VALUES (?, ?, 'Drains.', 'now') "
                     "ON CONFLICT(client_id) DO UPDATE SET knows = excluded.knows", (w.client, w.a))
        assert [where for _t, where in outreach.readiness(conn, w.client, "text")] == ["text"]


SALES_WORDS = ("Introduce Solwise to local service businesses: an AI agent that answers leads and texts back missed "
               "calls. Offer a 15 minute call. Keep it under 120 words.")


def test_recreate_the_solwise_sales_agent_from_one_page(env, world):
    """Done (2026-12-11): Agents, Make an agent, fill one page, Make the agent, Turn on, Start outreach."""
    client, agency, actor, c, rt = world
    hub_page = text(client.get("/agency/agents-hub"))
    assert "/agency/agents-hub/new" in hub_page
    new = text(client.get(f"/agency/agents-hub/new?client={c}"))
    assert "Make the agent" in new and "What starts it" in new and "I start it for a list or one person" in new
    assert agents.CARDS["win_back"]["prompt"] in new   # the template's words are prefilled
    assert "Still missing" in new and f"/agency/c/{c}/sol-replies" in new   # no facts yet: links to What Sol knows
    token = csrf_of(client)
    made = client.post("/agency/agents-hub/new", data={
        "csrf": token, "client": str(c), "name": "Solwise sales", "start": "list", "channel": "email",
        "prompt": SALES_WORDS, "approve": "0", "replies": "3"})
    where = made.headers["Location"]
    wf = int(where.rstrip("/").rsplit("/", 1)[1])
    got = workflows.get_workflow(env.svc, actor, agency, c, wf)
    assert (got["name"], got["trigger"], got["active"]) == ("Solwise sales", "list", 0)
    assert got["steps"] == [{"type": "ai_email", "prompt": SALES_WORDS, "approve": False, "replies": 3, "listen_days": 3}]
    page = text(client.get(where))
    assert ("When you start it for a list or one person, it writes an email and sends it by itself. It answers up to 3 "
            "replies.") in page
    assert agents.CARDS["win_back"]["description"] not in page and f"/agency/c/{c}/automations/{wf}" not in page
    assert "This agent is off" in page and 'id="agent-settings"' in page
    client.post(f"/agency/c/{c}/ai-agents", data={"csrf": token, "op": "on", "workflow": wf, "back": where})
    page = text(client.get(where))
    assert "Write the first email" in page and "hello@valleyplumbing.example" in page
    # change it in place: fewer replies and asking first, never the automation editor
    client.post(where, data={"csrf": token, "op": "save", "name": "Solwise sales", "start": "list", "channel": "email",
                             "prompt": SALES_WORDS, "approve": "1", "replies": "2"})
    step = workflows.get_workflow(env.svc, actor, agency, c, wf)["steps"][0]
    assert (step["approve"], step["replies"]) == (True, 2)
    assert "It answers up to 2 replies." in text(client.get(where))


def test_staff_cannot_make_or_change_an_agent(env, world):
    from test_messaging_web import staff_client
    client, agency, actor, c, rt = world
    wf = agents.make_simple(env.svc, actor, agency, c, name="Sales", start="list", channel="email", prompt="Hi.",
                            approve=True, replies=3)
    staff = staff_client(env, agency)
    assert staff.get("/agency/agents-hub/new").status_code == 404
    staff.get("/agency")
    with staff.session_transaction() as s:
        token = s["csrf"]
    assert staff.post(f"/agency/agents-hub/{c}/{wf}", data={"csrf": token, "op": "save", "name": "x", "start": "list",
                                                           "channel": "text", "prompt": "y", "replies": "0"}).status_code == 404
    assert 'id="agent-settings"' not in text(staff.get(f"/agency/agents-hub/{c}/{wf}"))
    assert workflows.get_workflow(env.svc, actor, agency, c, wf)["name"] == "Sales"


def test_another_agencys_outreach_page_is_404(env, world):
    client, agency, actor, c, rt = world
    assert client.get(f"/agency/agents-hub/{c}/999/outreach/1").status_code == 404
    other = env.svc.create_agency("Other Agency", "boss@other.com")
    them = env.signed_in("boss@other.com")
    assert them.get(f"/agency/agents-hub/{c}/1/outreach/1").status_code == 404 and other


# 2026-12-11 (owner): delete an agent
def test_an_agent_is_deleted_only_when_off_and_nothing_is_open(w):
    from gambit.automations import workflows as wfs
    a, b, run = sent_and_listening(w)
    with pytest.raises(Invalid, match="Turn the agent off first"):
        agents.delete_agent(w.crm, w.owner, w.a, w.client, a)
    with w.crm.transaction() as conn:   # off, but still listening to Ann
        conn.execute("UPDATE workflows SET active = 0 WHERE id = ?", (a,))
    with pytest.raises(Invalid, match="1 conversation or draft open"):
        agents.delete_agent(w.crm, w.owner, w.a, w.client, a)
    outreach.take_over(w.msg, w.owner, w.a, w.client, a, run)
    sent_before = w.rows("SELECT COUNT(*) n FROM messages")[0]["n"]
    name = w.rows("SELECT name FROM workflows WHERE id = ?", a)[0]["name"]
    assert agents.delete_agent(w.crm, w.owner, w.a, w.client, a) == name
    assert w.rows("SELECT id FROM workflows WHERE id = ?", a) == []
    assert w.rows("SELECT id FROM workflow_runs WHERE workflow_id = ?", a) == []
    assert w.rows("SELECT id FROM agent_jobs WHERE workflow_id = ?", a) == []
    assert w.rows("SELECT COUNT(*) n FROM messages")[0]["n"] == sent_before   # what it sent stays in the inbox
    assert w.rows("SELECT id FROM workflows WHERE id = ?", b) != []   # the other agent is untouched
    assert any(r["summary"].startswith("Agent deleted:") for r in w.rows("SELECT summary FROM activity"))


def test_another_agency_or_a_plain_automation_cannot_be_deleted_as_an_agent(w):
    from gambit.automations import workflows as wfs
    a, _b = two_agents(w)
    with w.crm.transaction() as conn:
        conn.execute("UPDATE workflows SET active = 0 WHERE id = ?", (a,))
    with pytest.raises((NotFound, Forbidden)):
        agents.delete_agent(w.crm, w.owner_b, w.b, w.client, a)
    plain = wfs.add_workflow(w.crm, w.owner, w.a, w.client, name="Plain", trigger="list", active=False,
                             steps=[{"type": "email", "subject": "Hi", "body": "Hello"}])
    with pytest.raises(NotFound):
        agents.delete_agent(w.crm, w.owner, w.a, w.client, plain)


def test_click_delete_on_the_agent_page(env, world):
    client, agency, actor, c, rt = world
    on = workflows.add_workflow(env.svc, actor, agency, c, name="Pedro", trigger="form", active=True,
                                steps=[{"type": "ai_email", "prompt": "Hi.", "approve": False, "replies": 3}])
    page_on = text(client.get(f"/agency/agents-hub/{c}/{on}"))
    assert "Delete this agent" in page_on and "Turn it off first" in page_on
    with rt.crm.store.connect() as conn:
        conn.execute("UPDATE workflows SET active = 0 WHERE id = ?", (on,))
    page_off = text(client.get(f"/agency/agents-hub/{c}/{on}"))
    assert "Delete Pedro" in page_off and "cannot be undone" in page_off
    token = csrf_of(client)
    got = client.post(f"/agency/c/{c}/ai-agents", data={"csrf": token, "op": "delete", "workflow": on})
    assert got.status_code == 302
    assert rt.crm.store.connect().execute("SELECT COUNT(*) FROM workflows WHERE id = ?", (on,)).fetchone()[0] == 0
    assert "Pedro was deleted" in text(client.get(got.headers["Location"]))
