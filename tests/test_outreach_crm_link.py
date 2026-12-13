"""Prospecting and the agency CRM working together (2026-12-08, phase II integration). Fakes and demo fixtures only."""

from __future__ import annotations

import sqlite3

import pytest

from gambit.outreach import runs
from gambit.outreach.sources import Candidate
from test_agency_web import text
from test_outreach_claude_client import ENV
from test_outreach_pro_run import make
from test_outreach_pro_web import add_lead, owner_of
from test_outreach_web import OutEnv, setup_run


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path, extra_env={**ENV, "GAMBIT_AGENCY_SIGNUP": "open"})


def _crm(env) -> sqlite3.Connection:
    import os
    conn = sqlite3.connect(os.environ["GAMBIT_CRM_DB_PATH"])
    conn.row_factory = sqlite3.Row
    return conn


def test_an_agency_client_is_never_researched_or_pitched(tmp_path):
    store, deps, researcher, writer, run = make(tmp_path)
    deps.known_clients = (frozenset({"altec roofing"}), frozenset({"lowfit.example"}))
    runs.execute("alice", run, store=store, deps=deps)
    orgs = {p["organization"] for p in store.prospects("alice", run)}
    assert "Altec Roofing" not in orgs and "Lowfit HVAC" not in orgs            # by name and by website domain
    assert "Altec Roofing" not in researcher.asked and "Lowfit HVAC" not in researcher.asked   # no paid research
    feed = " ".join(e["text"] for e in store.events("alice", run))
    assert "2 already your clients, left out." in feed


def test_run_start_passes_the_agency_clients_to_the_run(env, monkeypatch):
    seen = {}
    original = runs.execute

    def spy(owner, run_id, *, store, deps):
        seen["clients"] = deps.known_clients
        return original(owner, run_id, store=store, deps=deps)
    monkeypatch.setattr(runs, "execute", spy)
    client = env.signed_in("owner@agency.com")
    csrf = env.csrf(client)
    client.post("/agency/start", data={"csrf": csrf, "name": "Valley Marketing"})
    client.post("/agency/clients/new", data={"csrf": csrf, "name": "Valley Oak Property Group",
                                             "website": "https://www.valleypm.example/"})
    setup_run(env, client)
    names, domains = seen["clients"]
    assert "valley oak property group" in names and "valleypm.example" in domains


def test_outside_an_agency_nothing_is_left_out(env, monkeypatch):
    seen = {}
    original = runs.execute

    def spy(owner, run_id, *, store, deps):
        seen["clients"] = deps.known_clients
        return original(owner, run_id, store=store, deps=deps)
    monkeypatch.setattr(runs, "execute", spy)
    client = env.signed_in("solo@owner.com")
    setup_run(env, client)
    assert seen["clients"] == (frozenset(), frozenset())


def test_won_carries_an_outreach_unsubscribe_into_the_crm(env):
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    client.post("/agency/start", data={"csrf": csrf, "name": "Valley Marketing"})
    pid, _ = add_lead(store, owner, run_id, email="owner@altec.example")
    store.suppress(owner, "owner@altec.example", "unsubscribed")
    response = client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf})
    assert response.status_code == 302
    with _crm(env) as conn:
        row = conn.execute("SELECT c.status, c.source FROM consents c JOIN contacts k ON k.id = c.contact_id "
                           "WHERE k.email = ? AND c.channel = 'email' ORDER BY c.id DESC LIMIT 1",
                           ("owner@altec.example",)).fetchone()
    assert row is not None and row["status"] == "opted_out" and row["source"] == "outreach_unsubscribe"


def test_won_without_an_unsubscribe_records_no_consent(env):
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    client.post("/agency/start", data={"csrf": csrf, "name": "Valley Marketing"})
    pid, _ = add_lead(store, owner, run_id, email="owner@altec.example")
    client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf})
    with _crm(env) as conn:
        assert conn.execute("SELECT COUNT(*) FROM consents").fetchone()[0] == 0


def test_the_website_from_the_onboarding_brief_is_not_asked_again(env, monkeypatch):
    from gambit.web import app as app_module

    class Draft:
        answers = {"website": "https://myshop.example", "business_description": "We fix bikes."}

    class Drafts:
        def for_owner(self, owner):
            return Draft()
    monkeypatch.setattr(app_module, "DraftStore", Drafts)
    live = OutEnv(env.tmp_path / "live", extra_env={**ENV, "GAMBIT_OUTREACH_MODE": "live"})   # demo shows its sample site
    client = live.signed_in("new@owner.com")
    page = text(client.get("/work/outreach"))
    assert 'value="https://myshop.example"' in page and "We fix bikes." in page



def test_a_failed_approve_leaves_the_lead_held_so_it_can_be_retried(env, monkeypatch):
    import re
    plain = OutEnv(env.tmp_path / "classic")   # the classic run holds Cedar Court with its info@ address
    client = plain.signed_in("alice@test.co")
    csrf, run_id = setup_run(plain, client, count="25")
    owner, store = owner_of(plain, run_id)
    page = text(client.get(f"/work/outreach/runs/{run_id}"))
    pid = int(re.search(r'id="prospect-(\d+)">(?:(?!id="prospect-).)*?Cedar Court Apartments', page, re.S).group(1))   # held, info@
    real = runs.make_draft

    def broken(*args, **kwargs):
        raise RuntimeError("provider down")
    monkeypatch.setattr(runs, "make_draft", broken)
    client.post(f"/work/outreach/prospects/{pid}/approve", data={"csrf": csrf})
    assert store.prospect(owner, pid)["decision"] == "held"                       # not stuck as approved with no draft
    monkeypatch.setattr(runs, "make_draft", real)
    client.post(f"/work/outreach/prospects/{pid}/approve", data={"csrf": csrf})   # the retry now works
    assert any(d["prospect_id"] == pid for d in store.drafts(owner, run_id))
