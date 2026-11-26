"""AI agents page (UI revamp phase 3e; spec 8.11, 10, R12, R19). Fakes only."""

from __future__ import annotations

from test_agency_web import text
from test_agents_web import a_draft, env, world  # noqa: F401 - fixtures (agents on, a verified email domain)
from test_messaging_web import post, staff_client
from ui_helpers import find_main, forms, parse, plain_text

from gambit.automations import agents, workflows


def notice_of(client):
    with client.session_transaction() as s:
        return s.get("agency_notice"), s.get("agency_notice_link"), s.get("agency_notice_undo")


def test_page_offers_the_jobs_with_start(env, world):
    client, _agency, _actor, c, _rt = world
    html = text(client.get(f"/agency/c/{c}/ai-agents"))
    words = plain_text(find_main(parse(html)))
    assert "Pick a job for an agent" in words
    starts = [f for f in forms(html, f"/agency/c/{c}/ai-agents") if f.fields.get("op") == ["start"]]
    assert sorted(f.fields["card"][0] for f in starts) == sorted(agents.CARDS)
    assert all([b.words for b in f.buttons] == ["Start"] for f in starts)


def test_start_turns_an_agent_on_and_a_double_click_makes_one(env, world):
    client, agency, actor, c, _rt = world
    got = post(client, env, f"/agency/c/{c}/ai-agents", op="start", card="new_leads")
    assert got.status_code == 302
    [made] = agents.agents(env.svc, actor, agency, c)
    assert made["active"] and made["approve"] and made["name"] == agents.CARDS["new_leads"]["title"]
    words, link, _undo = notice_of(client)
    assert words == "Your agent is on. It asks you before each message."
    assert link["text"] == "Change it" and link["href"].endswith(f"/automations/{made['id']}")
    post(client, env, f"/agency/c/{c}/ai-agents", op="start", card="new_leads")   # R12: within 60 seconds
    assert len(agents.agents(env.svc, actor, agency, c)) == 1
    post(client, env, f"/agency/c/{c}/ai-agents", op="start", card="win_back")
    words, link, _undo = notice_of(client)
    assert words == "Your agent is ready. Run it for a list on its page." and link["text"] == "Open it"


def test_turn_off_stops_its_people_says_the_counts_and_offers_turn_back_on(env, world):
    client, agency, actor, c, _rt = world
    wf, _ann, _draft = a_draft(env, world)
    got = post(client, env, f"/agency/c/{c}/ai-agents", op="off", workflow=str(wf))
    assert got.status_code == 302
    assert workflows.get_workflow(env.svc, actor, agency, c, wf)["active"] == 0
    words, _link, undo = notice_of(client)
    assert words.startswith("Turned off. 1 person it was working on was stopped.")
    assert words.endswith("New people start again. The 1 stopped person does not.")
    assert undo["word"] == "Turn back on" and undo["fields"] == {"op": "on", "workflow": wf}
    post(client, env, f"/agency/c/{c}/ai-agents", op="on", workflow=str(wf))
    assert workflows.get_workflow(env.svc, actor, agency, c, wf)["active"] == 1
    post(client, env, f"/agency/c/{c}/ai-agents", op="off", workflow=str(wf))
    assert notice_of(client)[0] == "Turned off. Nobody was waiting."


def test_turn_off_counts_waiting_messages_that_did_not_go(env, world):
    _client, agency, actor, c, rt = world
    wf, ann, draft = a_draft(env, world)
    agents.send_draft(rt.msg, actor, agency, c, draft["id"], draft["body"], subject=draft.get("subject", ""))
    with env.svc.transaction() as conn:   # held for the morning
        conn.execute("UPDATE outbox SET send_after = '2099-01-01T16:00:00' WHERE kind = 'message' AND status = 'queued'")
        queued = conn.execute("SELECT COUNT(*) FROM outbox WHERE kind = 'message' AND status = 'queued' AND "
                              "idempotency_key LIKE 'wf:%'").fetchone()[0]
    got = agents.turn_off(env.svc, actor, agency, c, wf)
    assert got["held"] == queued


def test_on_and_off_refuse_other_automations_and_staff(env, world):
    client, agency, actor, c, _rt = world
    plain = workflows.add_workflow(env.svc, actor, agency, c, name="Plain", trigger="list",
                                   steps=[{"type": "email", "subject": "a", "body": "b"}], active=True)
    for op in ("on", "off"):
        assert post(client, env, f"/agency/c/{c}/ai-agents", op=op, workflow=str(plain)).status_code == 404
    sam = staff_client(env, agency)
    assert post(sam, env, f"/agency/c/{c}/ai-agents", op="start", card="review").status_code == 404
    assert agents.agents(env.svc, actor, agency, c) == []


def test_agent_rows_say_on_or_off_and_drafts_waiting(env, world):
    client, _agency, _actor, c, _rt = world
    wf, _ann, _draft = a_draft(env, world)
    html = text(client.get(f"/agency/c/{c}/ai-agents"))
    rows = [n for n in parse(html).descendants() if n.tag == "li" and "ui-row" in (n.attrs.get("class") or "")]
    [row] = [r for r in rows if "Win back" in plain_text(r) and "Start" not in plain_text(r)]
    assert "On" in plain_text(row) and "1 draft waiting" in plain_text(row) and "Turn off" in plain_text(row)


# ---------------------------------------------------------------- 3e review fixes (C1, I1, I2)


def test_review_c1_turn_off_cancels_a_message_held_for_the_morning_after_the_run_ended(env, world):
    from gambit.automations import engine
    _client, agency, actor, c, rt = world
    wf, _ann, draft = a_draft(env, world)
    agents.send_draft(rt.msg, actor, agency, c, draft["id"], draft["body"], subject=draft.get("subject", ""))
    engine.run_due(rt.msg)   # the run moves past its last step and ends
    with env.svc.transaction() as conn:
        conn.execute("UPDATE outbox SET send_after = '2099-01-01T16:00:00' WHERE kind = 'message' AND status = 'queued' "
                     "AND idempotency_key LIKE 'wf:%'")
        held = conn.execute("SELECT COUNT(*) FROM outbox WHERE kind = 'message' AND status = 'queued' AND "
                            "idempotency_key LIKE 'wf:%'").fetchone()[0]
    assert held >= 1
    got = agents.turn_off(env.svc, actor, agency, c, wf)
    assert got["held"] == held
    with env.svc.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM outbox WHERE kind = 'message' AND status = 'queued' AND "
                            "idempotency_key LIKE 'wf:%'").fetchone()[0] == 0


def test_review_i1_a_double_press_never_brings_back_an_agent_that_is_off(env, world):
    client, agency, actor, c, _rt = world
    post(client, env, f"/agency/c/{c}/ai-agents", op="start", card="new_leads")
    [first] = agents.agents(env.svc, actor, agency, c)
    agents.turn_off(env.svc, actor, agency, c, first["id"])
    post(client, env, f"/agency/c/{c}/ai-agents", op="start", card="new_leads")
    made = agents.agents(env.svc, actor, agency, c)
    assert len(made) == 2 and sum(a["active"] for a in made) == 1


def test_review_i2_drafts_waiting_count_as_one_choice(env, world):
    from ui_helpers import main_choices
    client, agency, actor, c, rt = world
    a_draft(env, world)
    bo = env.svc.create_contact(actor, agency, c, first_name="Bo", last_name="Diaz", email="bo@x.example")
    from gambit.automations import engine
    wf = agents.agents(env.svc, actor, agency, c)[0]["id"]
    workflows.enroll_list(env.svc, actor, agency, c, wf, contact_ids=[bo])
    engine.run_due(rt.msg)
    agents.run_due(rt.msg)
    assert len(agents.drafts(env.svc, actor, agency, c)) == 2
    assert main_choices(text(client.get(f"/agency/c/{c}/ai-agents"))) <= 3
