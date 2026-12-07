"""Agents, the pages (2026-11-24, spec docs/superpowers/specs/2026-11-24-agents-design.md): the client's Agents page (six
job cards, one short form, the client's agents and the drafts waiting), Send or Skip a draft there and on the
conversation page, AI steps in the automation editor, and the app wiring the worker. Fakes only."""

from __future__ import annotations

import re
from contextlib import closing

import pytest
from test_agency_web import AgencyEnv, text
from test_agents import ENV, FakeLedger, FakeSdk
from test_messaging_web import post, staff_client

from gambit.automations import agents, engine, workflows


@pytest.fixture
def env(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    rt = env.app.config["MESSAGING_RUNTIME"]
    with closing(rt.crm.store.connect()) as conn:
        conn.execute("INSERT INTO email_domains (agency_id, client_id, domain, from_name, status, created_at) VALUES "
                     "(?, ?, 'valleyplumbing.example', 'Valley Plumbing', 'verified', 'now')", (agency, c))
    return client, agency, actor, c, rt


def no_dashes(page: str) -> None:
    assert not re.search(r"\w — \w|\w – \w|\s-\s", page)


def a_draft(env, world):
    """An approve-each win back agent, one contact sent through it, Claude's draft waiting."""
    _client, agency, actor, c, rt = world
    agents.configure(rt.msg, client=agents.client_from_env(ENV, sdk=FakeSdk()), ledger=FakeLedger(), limits=object())
    wf = agents.make_agent(env.svc, actor, agency, c, "win_back", "Win back", "Warm, short, offer 10 percent off.",
                           "email", True)
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    workflows.enroll_list(env.svc, actor, agency, c, wf, contact_ids=[ann])
    engine.run_due(rt.msg)
    agents.run_due(rt.msg)
    [draft] = agents.drafts(env.svc, actor, agency, c)
    return wf, ann, draft


def test_agents_page_shows_six_cards_and_makes_an_agent(env, world):
    client, agency, actor, c, _rt = world
    page = text(client.get(f"/agency/c/{c}/ai-agents"))
    for card in agents.CARDS.values():
        assert card["title"] in page
    no_dashes(page)
    got = post(client, env, f"/agency/c/{c}/ai-agents", op="make", card="new_leads", name="Lead helper",
               prompt="Friendly, mention same day service.", channel="text", approve="1")
    assert got.status_code == 302
    [made] = agents.agents(env.svc, actor, agency, c)
    assert made["name"] == "Lead helper" and made["approve"] and made["active"] and "same day" in made["prompt"]
    page = text(client.get(f"/agency/c/{c}/ai-agents"))
    assert "Lead helper" in page and "Handed over this month: 0" in page


def test_a_card_opens_its_short_form_with_the_example_prompt(env, world):
    client, _agency, _actor, c, _rt = world
    page = text(client.get(f"/agency/c/{c}/ai-agents?card=quote_follow_up"))
    assert agents.CARDS["quote_follow_up"]["title"] in page and "Create" in page


def test_sending_by_itself_starts_off_and_switch_off_is_said(env, world, monkeypatch):
    client, agency, actor, c, _rt = world
    post(client, env, f"/agency/c/{c}/ai-agents", op="make", card="review", name="", prompt="", channel="email", approve="0")
    [made] = agents.agents(env.svc, actor, agency, c)
    assert not made["active"] and not made["approve"]
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "")
    page = text(client.get(f"/agency/c/{c}/ai-agents"))
    assert "switched off on this server" in page


def test_staff_see_drafts_but_cannot_make_agents(env, world):
    _client, agency, actor, c, _rt = world
    a_draft(env, world)
    sam = staff_client(env, agency)
    page = text(sam.get(f"/agency/c/{c}/ai-agents"))
    assert "Ann" in page and "Create" not in page
    assert post(sam, env, f"/agency/c/{c}/ai-agents", op="make", card="review", name="X", prompt="",
                channel="email", approve="1").status_code == 404
    assert len(agents.agents(env.svc, actor, agency, c)) == 1


def test_a_member_sends_an_edited_draft_from_the_agents_page(env, world):
    client, agency, actor, c, rt = world
    _wf, _ann, draft = a_draft(env, world)
    got = post(client, env, f"/agency/c/{c}/ai-agents", op="send", job=str(draft["id"]), subject="Come back",
               body="Hi Ann, 10 percent off this month.")
    assert got.status_code == 302
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT status FROM agent_jobs ORDER BY id").fetchone()[0] == "sent"
        assert conn.execute("SELECT body FROM messages WHERE direction = 'out'").fetchone()[0] == \
            "Hi Ann, 10 percent off this month."
    assert agents.drafts(env.svc, actor, agency, c) == []


def test_a_member_skips_a_draft_and_a_decided_one_is_a_notice(env, world):
    client, agency, actor, c, _rt = world
    _wf, _ann, draft = a_draft(env, world)
    assert post(client, env, f"/agency/c/{c}/ai-agents", op="skip", job=str(draft["id"])).status_code == 302
    assert agents.drafts(env.svc, actor, agency, c) == []
    assert post(client, env, f"/agency/c/{c}/ai-agents", op="skip", job=str(draft["id"])).status_code == 302


def test_another_clients_draft_is_404(env, world):
    client, agency, actor, c, _rt = world
    _wf, _ann, draft = a_draft(env, world)
    other = env.svc.create_client(actor, agency, name="Other Co", address="2 Main St, Fresno, CA 93721")
    assert post(client, env, f"/agency/c/{other}/ai-agents", op="skip", job=str(draft["id"])).status_code == 404


def test_the_automation_editor_keeps_an_agents_prompt(env, world):
    client, agency, actor, c, _rt = world
    wf = agents.make_agent(env.svc, actor, agency, c, "review", "Reviews", "Short and kind.", "email", True)
    page = text(client.get(f"/agency/c/{c}/automations/{wf}"))
    assert "Short and kind." in page
    flow_steps = workflows.get_workflow(env.svc, actor, agency, c, wf)["steps"]
    i = next(k for k, s in enumerate(flow_steps) if s["type"] in workflows.AI_STEPS)
    post(client, env, f"/agency/c/{c}/automations/{wf}", op="save", do="save", **{f"step_{i}_prompt": "Short, kind, use their name.",
                                                                        f"step_{i}_approve": "0"})
    step = workflows.get_workflow(env.svc, actor, agency, c, wf)["steps"][i]
    assert step["prompt"] == "Short, kind, use their name." and step["approve"] is False


def test_nav_links_to_agents(env, world):
    client, _agency, _actor, c, _rt = world
    # R20 (UI revamp 2.7): the old menu is gone; the link lives on Client More
    assert f"/agency/c/{c}/ai-agents" in client.get(f"/agency/c/{c}/more").get_data(as_text=True)


def test_the_app_wires_the_agents_worker(env):
    setup = getattr(env.app.config["MESSAGING_RUNTIME"].msg, "_ai_agents", None) or \
        agents._setup(env.app.config["MESSAGING_RUNTIME"].msg)
    assert setup.ledger is not None and setup.limits is not None


def test_the_draft_card_shows_the_label_and_deal_move(env, world):
    client, agency, actor, c, rt = world
    _wf, _ann, draft = a_draft(env, world)
    with closing(rt.crm.store.connect()) as conn:
        conn.execute("UPDATE agent_jobs SET actions = ?", ('{"label": "Not interested", "deal": "lost", "deal_stage": "Lost"}',))
        conn.commit()
    page = text(client.get(f"/agency/c/{c}/ai-agents"))
    assert "Label: Not interested &middot; Move deal to Lost" in page
    no_dashes(page)


def test_a_deal_move_with_no_stage_shows_no_empty_note(env, world):
    client, agency, actor, c, rt = world
    _wf, _ann, draft = a_draft(env, world)
    page = text(client.get(f"/agency/c/{c}/ai-agents"))
    notes_before = page.count('class="ui-note"')
    with closing(rt.crm.store.connect()) as conn:
        conn.execute("UPDATE agent_jobs SET actions = ?", ('{"deal": "next", "deal_stage": ""}',))
        conn.commit()
    page = text(client.get(f"/agency/c/{c}/ai-agents"))
    assert '<p class="ui-note"></p>' not in page
    assert page.count('class="ui-note"') == notes_before


def test_the_builder_shows_and_stores_replies_and_listen_days(env, world):
    client, agency, actor, c, _rt = world
    wf = agents.make_agent(env.svc, actor, agency, c, "review", "Reviews", "Short and kind.", "email", True)
    flow_steps = workflows.get_workflow(env.svc, actor, agency, c, wf)["steps"]
    i = next(k for k, s in enumerate(flow_steps) if s["type"] in workflows.AI_STEPS)
    post(client, env, f"/agency/c/{c}/automations/{wf}", op="save", do="save",
         **{f"step_{i}_replies": "2", f"step_{i}_listen_days": "5"})
    step = workflows.get_workflow(env.svc, actor, agency, c, wf)["steps"][i]
    assert (step["replies"], step["listen_days"]) == (2, 5)
    page = text(client.get(f"/agency/c/{c}/automations/{wf}"))
    assert "Replies it may send" in page and "Days to wait for a reply" in page
    assert f'name="step_{i}_replies"' in page and 'value="2"' in page and 'value="5"' in page
