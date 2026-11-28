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
    before = text(client.get("/work/outreach"))   # no agency yet: the same shell (2026-11-27), without picker or Search
    assert 'class="ui-topbar' in before and 'class="ui-picker"' not in before and "data-find" not in before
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
    assert "office@altec.example" in contacts   # a shared inbox gets no owner name (review M7)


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


# ---- review fixes (2026-11-26)
def _member_with_lead(env, email="office@altec.example"):
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    client.post("/agency/start", data={"csrf": csrf, "name": "Valley Marketing"})
    pid, did = add_lead(store, owner, run_id, email=email)
    return client, csrf, run_id, owner, store, pid


def test_review_i1_i2_a_refused_won_is_a_notice_and_a_name_match_is_reused(env):
    client, csrf, run_id, owner, store, pid = _member_with_lead(env)
    first = client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf}).headers["Location"]
    det = store.prospect(owner, pid)["details"]
    det.pop("client_id", None)   # as if the first press's record was lost
    store.set_prospect_details(owner, pid, json.dumps(det))
    second = client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf}).headers["Location"]
    assert first == second   # the agency's client with the same name is reused, never a second client
    html = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert 'action="/work/outreach/prospects/' not in html or "data-busy-form" in html


def test_review_i3_the_client_survives_a_details_rewrite(env):
    from gambit.outreach.details import details_from_json
    client, csrf, run_id, owner, store, pid = _member_with_lead(env)
    client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf})
    det = store.prospect(owner, pid)["details"]
    rewritten = details_from_json(json.dumps(det)).to_json()
    assert json.loads(rewritten)["client_id"] == det["client_id"] and json.loads(rewritten)["client_agency_id"]


def test_review_i4_a_deleted_client_lets_won_run_again(env):
    client, csrf, run_id, owner, store, pid = _member_with_lead(env)
    det = store.prospect(owner, pid)["details"]
    store.set_prospect_details(owner, pid, json.dumps({**det, "client_id": 9999, "client_agency_id": 1}))
    response = client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf})
    assert response.status_code == 302 and not response.headers["Location"].endswith("/9999")


def test_review_m6_m7_the_note_cites_and_a_role_inbox_gets_no_owner_name(env):
    from gambit.web.outreach_routes import _brief_note
    det = {"brief": {"owner": {"text": "Mike Alvarez", "source_url": "https://altec.example/"}},
           "phones": [{"value": "(561) 747-1990", "source_url": "https://www.yelp.com/biz/altec"}],
           "email_from": {"how": "typed", "source_url": ""}}
    note = _brief_note({"organization": "Altec", "contact_email": "office@altec.example"}, det)
    assert "Owner: Mike Alvarez (https://altec.example/)" in note and "(561) 747-1990 (https://www.yelp.com/biz/altec)" in note
    assert "you added it" in note
    client, csrf, run_id, owner, store, pid = _member_with_lead(env)
    cid = int(client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf}).headers["Location"].rsplit("/", 1)[1])
    contacts = text(client.get(f"/agency/c/{cid}/contacts"))
    assert "Mike" not in contacts and "office@altec.example" in contacts


def test_review_m10_won_only_for_leads(env):
    client, csrf, run_id, owner, store, pid = _member_with_lead(env)
    det = store.prospect(owner, pid)["details"]
    store.set_prospect_details(owner, pid, json.dumps({**det, "lead": False}))
    assert client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf}).status_code == 404
