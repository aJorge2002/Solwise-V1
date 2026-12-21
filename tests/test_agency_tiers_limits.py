"""Agency tiers (plan 2026-11-27, Task 4; one plan since 2026-12-21): the client limit, monthly leads and paid research."""

from __future__ import annotations

import datetime as dt

import pytest
from test_agency_tiers_checkout import owner_of_new_agency, tier_env
from test_agency_tiers_gate import give, post

from gambit.billing import agency_tiers
from gambit.crm.access import Actor
from gambit.crm.errors import Invalid
from gambit.outreach.store import OutreachStore
from gambit.web import agency_tier_pages as atp


@pytest.fixture
def env(tmp_path):
    return tier_env(tmp_path)


def names(env, uid, agency):
    return [c["name"] for c in env.svc.visible_clients(Actor.user(uid), agency)]


def test_the_plan_allows_three_clients(env):
    client, agency, uid = owner_of_new_agency(env)
    give(env, uid, "solwise")
    for n in range(3):
        assert post(env, client, "/agency/clients/new", name=f"Co {n}").status_code == 302
    response = post(env, client, "/agency/clients/new", name="Fourth Co")
    assert response.status_code == 302
    with client.session_transaction() as sess:
        assert sess.get("agency_notice") == "Your Solwise plan has room for 3 clients."
    assert names(env, uid, agency) == ["Co 0", "Co 1", "Co 2"]


def test_archiving_frees_a_place(env):
    client, agency, uid = owner_of_new_agency(env)
    give(env, uid, "solwise")
    for n in range(3):
        post(env, client, "/agency/clients/new", name=f"Co {n}")
    first = env.svc.visible_clients(Actor.user(uid), agency)[0]["id"]
    env.svc.archive_client(Actor.user(uid), agency, first)
    post(env, client, "/agency/clients/new", name="Fourth Co")
    assert "Fourth Co" in names(env, uid, agency)
    assert env.svc.active_client_count(agency) == 3


def test_an_old_agency_pro_account_over_the_cap_keeps_its_clients_and_adds_no_new_ones(env):
    """2026-12-21: Agency Pro had room for 10; on the one plan (3 clients) every client stays readable."""
    client, agency, uid = owner_of_new_agency(env)
    for n in range(7):
        env.svc.create_client(Actor.user(uid), agency, name=f"Co {n}")
    give(env, uid, "agency_pro")
    assert len(names(env, uid, agency)) == 7
    for c in env.svc.visible_clients(Actor.user(uid), agency):
        assert client.get(f"/agency/c/{c['id']}").status_code == 200
    post(env, client, "/agency/clients/new", name="Eighth")
    with client.session_transaction() as sess:
        assert sess.get("agency_notice") == "Your Solwise plan has room for 3 clients."
    assert "Eighth" not in names(env, uid, agency)


def test_won_respects_the_client_limit(env):
    """Won goes through the same create_client with the tier's room (the route passes it)."""
    _client, agency, uid = owner_of_new_agency(env)
    env.svc.create_client(Actor.user(uid), agency, name="First", room=(1, "full"))
    with pytest.raises(Invalid, match="full"):
        env.svc.create_client(Actor.user(uid), agency, name="Second", room=(1, "full"))
    import inspect
    from gambit.web import outreach_routes
    assert "room=" in inspect.getsource(outreach_routes)


def test_room_messages():
    (tier,) = agency_tiers.TIERS
    assert atp.room_message(tier) == "Your Solwise plan has room for 3 clients."


def test_search_stops_at_the_monthly_leads():
    tier = agency_tiers.get("solwise")
    today = dt.date(2026, 11, 27)
    assert atp.lead_refusal(tier, used=240, wanted=10, today=today) is None
    message = atp.lead_refusal(tier, used=245, wanted=10, today=today)
    assert message == ("Your Solwise plan finds about 250 leads a month and 245 are used. Ask for 5 or fewer, "
                       "or wait until December 1.")
    assert "Wait until December 1" in atp.lead_refusal(tier, used=250, wanted=1, today=today)
    assert atp.lead_refusal(None, used=0, wanted=5, today=today) == "Choose a plan for your agency to find leads."


def test_paid_research_is_capped_each_month():
    """2026-12-21 (owner): paid research for about 50 leads a month ($4.50), across the agency."""
    tier = agency_tiers.get("solwise")
    today = dt.date(2026, 12, 21)
    assert atp.research_left(tier, spent=0, wanted=1_000_000, today=today) == (1_000_000, None)
    assert atp.research_left(tier, spent=4_000_000, wanted=1_000_000, today=today) == (500_000, None)
    allowed, refusal = atp.research_left(tier, spent=4_500_000, wanted=1_000_000, today=today)
    assert allowed == 0 and refusal == ("Your Solwise plan's paid research for this month (about 50 leads) is used. "
                                        "Run a free search, or wait until January 1.")
    assert atp.research_left(tier, spent=9_000_000, wanted=0, today=today) == (0, None)   # a free search is never stopped
    assert atp.research_left(None, spent=0, wanted=1_000_000, today=today) == (1_000_000, None)


def test_research_spend_counts_this_months_searches_only(tmp_path):
    clock = {"now": "2026-11-30T23:00:00"}
    store = OutreachStore(tmp_path / "outreach.db", clock=lambda: clock["now"])
    from gambit.outreach.buyers import RunInputs
    inputs = RunInputs.parse({"service": "web design", "cities": "Fresno", "buyer_kind": "trades", "count": "5",
                              "next_step": "a call", "research": "1", "budget": "1"})
    run = store.create_run("u1", inputs)
    assert store.reserve_run_spend("u1", run, 300_000, 1_000_000)
    assert store.research_spend_since(["u1"], "2026-11-01") == 300_000
    assert store.research_spend_since(["u1", "u2"], "2026-12-01") == 0
    assert store.research_spend_since([], "2026-11-01") == 0


def test_leads_reset_on_the_first_of_the_month(tmp_path):
    clock = {"now": "2026-11-30T23:00:00"}
    store = OutreachStore(tmp_path / "outreach.db", clock=lambda: clock["now"])
    from gambit.outreach.qualify import Decision
    from gambit.outreach.buyers import RunInputs
    inputs = RunInputs.parse({"service": "web design", "cities": "Fresno", "buyer_kind": "trades", "count": "5",
                              "next_step": "a call"})
    run = store.create_run("u1", inputs)
    for n in range(3):
        store.add_prospect("u1", run, f"Org {n}", f"org{n}.example", f"https://org{n}.example", "osm",
                           Decision("qualified", "fits"))
    store.add_prospect("u1", run, "Skip", "skip.example", "https://skip.example", "osm", Decision("skipped", "no"))
    assert store.leads_since(["u1"], "2026-11-01") == 3
    assert store.leads_since(["u2"], "2026-11-01") == 0
    assert store.leads_since(["u1"], "2026-12-01") == 0
