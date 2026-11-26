"""One product (2026-11-26): Leads in the agency frame, and Won, make them a client. Fakes only."""

from __future__ import annotations

import json
import re

import pytest

from test_agency_web import text
from test_outreach_pro_web import BRIEF, add_lead, owner_of
from test_outreach_web import OutEnv, setup_run
from test_outreach_claude_client import ENV


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path, extra_env={**ENV, "GAMBIT_AGENCY_SIGNUP": "open"})


def test_leads_page_is_in_the_agency_frame_for_members_and_won_makes_the_client(env):
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    assert 'class="ui-topbar' not in text(client.get("/work/outreach"))   # no agency yet: the workspace frame
    client.post("/agency/start", data={"csrf": csrf, "name": "Valley Marketing"})
    page = text(client.get("/work/outreach"))
    assert "ui-topbar" in page and ">Leads<" in page and "/static/workspace.css" not in page
    pid, did = add_lead(store, owner, run_id, email="office@altec.example")
    run_page = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "Won, make them a client" in run_page and "ui-topbar" in run_page
    response = client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf})
    assert response.status_code == 302 and re.search(r"/agency/c/\d+$", response.headers["Location"])
    client_id = int(response.headers["Location"].rsplit("/", 1)[1])
    home = text(client.get(response.headers["Location"]))
    assert "Altec Roofing" in home and "is now a client" in home
    det = store.prospect(owner, pid)["details"]
    assert det["client_id"] == client_id
    again = client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf})
    assert again.headers["Location"].endswith(f"/agency/c/{client_id}")   # a second press opens the same client
    about = text(client.get(f"/agency/c/{client_id}/about"))
    assert "(561) 747-1990" in about
    contacts = text(client.get(f"/agency/c/{client_id}/contacts"))
    assert "Mike" in contacts


def test_won_needs_an_agency_and_is_owner_scoped(env):
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, _ = add_lead(store, owner, run_id, email="office@altec.example")
    assert client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf}).status_code == 404   # no agency
    other = env.signed_in("other@agency.com")
    ocsrf = env.csrf(other)
    other.post("/agency/start", data={"csrf": ocsrf, "name": "Other"})
    assert other.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": ocsrf}).status_code == 404
    assert client.post(f"/work/outreach/prospects/{pid}/won", data={}).status_code in (400, 403)
