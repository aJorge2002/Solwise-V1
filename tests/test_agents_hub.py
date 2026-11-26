"""Agents as their own section (2026-11-26): the agency wide Agents page, the agent page, Make an agent for several
businesses, Turn off and drafts through the existing per business route. Fakes only."""

from __future__ import annotations

from contextlib import closing

import pytest

from test_agency_web import text
from test_agents_web import a_draft, env, world  # noqa: F401  (fixtures)
from test_messaging_web import staff_client
from ui_helpers import main_choices

from gambit.automations import agents


def csrf_of(client):
    client.get("/agency")
    with client.session_transaction() as s:
        return s["csrf"]


def test_the_top_bar_has_agents_and_the_hub_lists_every_business(env, world):
    client, agency, actor, c, rt = world
    other = env.svc.create_client(actor, agency, name="Hill Dental")
    agents.make_agent(env.svc, actor, agency, c, "missed_call", "", "", "text", True)
    agents.make_agent(env.svc, actor, agency, other, "review", "", "", "text", True)
    today = text(client.get("/agency"))
    assert ">Agents<" in today and "/agency/agents-hub" in today
    page = text(client.get("/agency/agents-hub"))
    assert "Missed call follow up" in page and "Valley Plumbing" in page and "Review after the job" in page and "Hill Dental" in page
    assert "Outreach research agent" in page and main_choices(page) <= 5


def test_drafts_send_through_the_business_route_and_come_back(env, world):
    client, agency, actor, c, rt = world
    wf, ann, draft = a_draft(env, world)
    page = text(client.get("/agency/agents-hub"))
    assert "Okay to send?" in page and "to Ann Lee" in page
    response = client.post(f"/agency/c/{c}/ai-agents", data={"csrf": csrf_of(client), "op": "skip", "job": draft["id"],
                                                             "back": "/agency/agents-hub"})
    assert response.headers["Location"].endswith("/agency/agents-hub")
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT status FROM agent_jobs WHERE id = ?", (draft["id"],)).fetchone()[0] == "skipped"


def test_turn_off_from_the_hub_and_the_agent_page(env, world):
    client, agency, actor, c, rt = world
    wf, ann, draft = a_draft(env, world)
    detail = text(client.get(f"/agency/agents-hub/{c}/{wf}"))
    assert "Warm, short, offer 10 percent off." in detail and "What it did" in detail
    client.post(f"/agency/c/{c}/ai-agents", data={"csrf": csrf_of(client), "op": "off", "workflow": wf, "back": "/agency/agents-hub"})
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT active FROM workflows WHERE id = ?", (wf,)).fetchone()[0] == 0


def test_make_an_agent_for_two_businesses(env, world):
    client, agency, actor, c, rt = world
    other = env.svc.create_client(actor, agency, name="Hill Dental")
    response = client.post("/agency/agents-hub", data={"csrf": csrf_of(client), "card": "missed_call", "channel": "text",
                                                       "approve": "1", "clients": [str(c), str(other)]})
    assert response.status_code == 302
    assert len(agents.agents(env.svc, actor, agency, c)) == 1 and len(agents.agents(env.svc, actor, agency, other)) == 1


def test_staff_see_no_make_and_the_section_is_off_without_agents(env, world, monkeypatch):
    client, agency, actor, c, rt = world
    staff = staff_client(env, agency)
    assert "Make an agent" not in text(staff.get("/agency/agents-hub"))
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "off")
    assert client.get("/agency/agents-hub").status_code == 404
    assert "/agency/agents-hub" not in text(client.get("/agency"))


def test_another_agencys_agent_page_is_404(env, world):
    client, agency, actor, c, rt = world
    assert client.get(f"/agency/agents-hub/{c}/999").status_code == 404


# ---- review fixes (2026-11-26)
def test_review_i1_staff_see_no_cost_and_cannot_make(env, world):
    client, agency, actor, c, rt = world
    agents.make_agent(env.svc, actor, agency, c, "missed_call", "", "", "text", True)
    staff = staff_client(env, agency)
    page = text(staff.get("/agency/agents-hub"))
    assert "AI agent messages this month" not in page
    staff.get("/agency")
    with staff.session_transaction() as s:
        token = s["csrf"]
    assert staff.post("/agency/agents-hub", data={"csrf": token, "card": "review", "channel": "text",
                                                  "clients": [str(c)]}).status_code in (403, 404)


def test_review_m3_m4_a_double_press_makes_one_and_a_refusal_names_the_business(env, world):
    client, agency, actor, c, rt = world
    data = {"csrf": csrf_of(client), "card": "missed_call", "channel": "text", "approve": "1", "clients": [str(c)]}
    client.post("/agency/agents-hub", data=data)
    client.post("/agency/agents-hub", data=data)
    assert len(agents.agents(env.svc, actor, agency, c)) == 1
    client.post("/agency/agents-hub", data={**data, "card": "quote_follow_up"})
    assert "Valley Plumbing:" in text(client.get("/agency/agents-hub"))
