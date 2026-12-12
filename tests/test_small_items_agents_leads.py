"""Held back small items (2026-11-26, owner: "do whatever you can without me"): the agent page lists its own drafts with
Send and Skip, Okay to send keeps one main Send, a renamed agent keeps its template description, and Leads keeps the
agency frame for a member whose chosen agency is a client login. Fakes only."""

from __future__ import annotations

import re
from contextlib import closing

from test_agency_web import text
from test_agents_hub import csrf_of
from test_agents_web import a_draft, env, world  # noqa: F401  (fixtures)
from ui_helpers import main_choices

from gambit.automations import agents, engine, workflows


def test_the_agent_page_lists_its_drafts_with_send_and_skip(env, world):
    client, agency, actor, c, rt = world
    wf, ann, draft = a_draft(env, world)
    page = text(client.get(f"/agency/agents-hub/{c}/{wf}"))
    assert "Okay to send?" in page and "to Ann Lee" in page
    assert f'name="job" value="{draft["id"]}"' in page and 'value="send"' in page and 'value="skip"' in page
    assert f'name="back" value="/agency/agents-hub/{c}/{wf}"' in page   # comes back to this agent's page
    assert main_choices(page) <= 5
    response = client.post(f"/agency/c/{c}/ai-agents", data={"csrf": csrf_of(client), "op": "skip", "job": draft["id"],
                                                             "back": f"/agency/agents-hub/{c}/{wf}"})
    assert response.headers["Location"].endswith(f"/agency/agents-hub/{c}/{wf}")
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT status FROM agent_jobs WHERE id = ?", (draft["id"],)).fetchone()[0] == "skipped"
    assert "Nothing to send." in text(client.get(f"/agency/agents-hub/{c}/{wf}"))


def test_okay_to_send_has_one_main_send_however_many_drafts(env, world):
    client, agency, actor, c, rt = world
    wf, ann, _draft = a_draft(env, world)
    for first in ("Bo", "Cy", "Di"):
        k = env.svc.create_contact(actor, agency, c, first_name=first, last_name="Lee", email=f"{first.lower()}@x.example")
        workflows.enroll_list(env.svc, actor, agency, c, wf, contact_ids=[k])
    engine.run_due(rt.msg)
    agents.run_due(rt.msg)
    assert len(agents.drafts(env.svc, actor, agency, c)) == 4
    for url in ("/agency/agents-hub", f"/agency/agents-hub/{c}/{wf}"):
        page = text(client.get(url))
        sends = re.findall(r'<button class="ui-button ([^"]*)" type="submit" name="op" value="send">', page)
        assert len(sends) == 4 and sends.count("ui-button--primary") == 1 and sends[0] == "ui-button--primary", (url, sends)
        assert main_choices(page) <= 5, url


def test_an_agent_is_described_by_what_it_does_not_its_template(env, world):   # 2026-12-11 (one page agents)
    client, agency, actor, c, rt = world
    wf, _ann, _draft = a_draft(env, world)   # made from the win back template, named "Win back"
    page = text(client.get(f"/agency/agents-hub/{c}/{wf}"))
    assert agents.CARDS["win_back"]["description"] not in page
    assert ("When you start it for a list or one person, it writes an email and asks you before sending it. It answers "
            "up to 3 replies.") in page
    ai = [{"type": "ai_email", "prompt": "x", "approve": True}]
    assert agents.card_for("Anything", "list", ai) is agents.CARDS["win_back"]
    assert agents.card_for("Rebook no shows", "form", ai) is agents.CARDS["no_show"]   # the template's title wins
    assert agents.card_for("Mine", "manual", ai) is None and agents.card_for("Anything", "list") is None


def test_leads_keeps_the_agency_frame_when_the_chosen_agency_is_a_client_login(env, world):
    client, agency, actor, c, rt = world
    other = env.svc.create_agency("Other Agency", "boss@other.example")
    boss = env.signed_in("boss@other.example")
    boss_actor = env.owner_actor(boss, "boss@other.example")
    oc = env.svc.create_client(boss_actor, other, name="Hill Dental")
    boss.post(f"/agency/c/{oc}", data={"csrf": csrf_of(boss), "op": "invite_app", "email": "owner@agency.com"})
    with closing(env.svc.store.connect()) as conn:
        rows = {tuple(r) for r in conn.execute("SELECT agency_id, role FROM members WHERE email = 'owner@agency.com'")}
    assert rows >= {(agency, "owner"), (other, "client")}, rows
    with client.session_transaction() as s:
        s["agency_id"] = other
    page = text(client.get("/work/outreach"))
    assert "ui-topbar" in page and "Solwise Agency" in page and ">Leads<" in page
    assert "Hill Dental" not in page   # never the other agency's client list


# ---------------------------------------------------------------- review fixes (small items review: 2 Important, Minors)
def test_review_i1_leads_keeps_the_session_on_the_staff_agency(env, world):
    client, agency, actor, c, rt = world
    other = env.svc.create_agency("Other Agency", "boss@other.example")
    boss = env.signed_in("boss@other.example")
    oc = env.svc.create_client(env.owner_actor(boss, "boss@other.example"), other, name="Hill Dental")
    boss.post(f"/agency/c/{oc}", data={"csrf": csrf_of(boss), "op": "invite_app", "email": "owner@agency.com"})
    with client.session_transaction() as s:
        s["agency_id"] = other
    client.get("/work/outreach")
    with client.session_transaction() as s:
        assert s["agency_id"] == agency   # Leads, its frame links and Won now agree with /agency
    after = client.get(f"/agency/c/{c}")
    assert after.status_code == 200 and "/app" not in after.headers.get("Location", "")


def test_review_i2_a_hand_built_ai_automation_gets_no_template_description(env, world):
    client, agency, actor, c, rt = world
    wf = workflows.add_workflow(env.svc, actor, agency, c, name="My form helper", trigger="form",
                                steps=[{"type": "wait", "amount": 1, "unit": "hours"}, {"type": "ai_text", "prompt": "Say hi."}])
    page = text(client.get(f"/agency/agents-hub/{c}/{wf}"))
    assert agents.CARDS["new_leads"]["description"] not in page
    steps = [{"type": "ai_email", "prompt": "x", "approve": True}]
    assert agents.card_for("Renamed", "form", steps) is agents.CARDS["new_leads"]   # same shape as the template
    assert agents.card_for("Renamed", "form", [{"type": "wait", "amount": 1, "unit": "hours"}] + steps) is None


def test_review_m1_a_member_who_cannot_send_is_told_so(env, world):
    client, agency, actor, c, rt = world
    wf, _ann, _draft = a_draft(env, world)
    from gambit.automations import hub
    original = agents.drafts

    def refuse(*a, **k):
        from gambit.crm.errors import Forbidden
        raise Forbidden()
    try:
        agents.drafts = refuse
        detail = hub.agent_detail(env.svc, actor, agency, c, wf)
    finally:
        agents.drafts = original
    assert detail["drafts"] is None
    page_src = (__import__("pathlib").Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates" / "agency"
                / "agent_page.html").read_text(encoding="utf-8")
    assert "Waiting for someone who can send messages." in page_src
