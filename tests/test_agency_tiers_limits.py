"""Agency tiers (plan 2026-11-27, Task 4): the client limit and the monthly leads per tier."""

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


def test_leads_tier_allows_one_client(env):
    client, agency, uid = owner_of_new_agency(env)
    give(env, uid, "leads")
    assert post(env, client, "/agency/clients/new", name="First Co").status_code == 302
    response = post(env, client, "/agency/clients/new", name="Second Co")
    assert response.status_code == 302
    with client.session_transaction() as sess:
        assert sess.get("agency_notice") == "Your Leads plan has room for 1 client. Agency has room for 3."
    assert names(env, uid, agency) == ["First Co"]


def test_archiving_frees_a_place(env):
    client, agency, uid = owner_of_new_agency(env)
    give(env, uid, "leads")
    post(env, client, "/agency/clients/new", name="First Co")
    first = env.svc.visible_clients(Actor.user(uid), agency)[0]["id"]
    env.svc.archive_client(Actor.user(uid), agency, first)
    post(env, client, "/agency/clients/new", name="Second Co")
    assert "Second Co" in names(env, uid, agency)
    assert env.svc.active_client_count(agency) == 1


def test_downgrade_keeps_clients_and_blocks_new_ones(env):
    client, agency, uid = owner_of_new_agency(env)
    give(env, uid, "agency_pro")
    for n in range(7):
        assert post(env, client, "/agency/clients/new", name=f"Co {n}").status_code == 302
    give(env, uid, "agency")   # same subscription, now on Agency (3 clients)
    assert len(names(env, uid, agency)) == 7
    for c in env.svc.visible_clients(Actor.user(uid), agency):
        assert client.get(f"/agency/c/{c['id']}").status_code == 200
    post(env, client, "/agency/clients/new", name="Eighth")
    with client.session_transaction() as sess:
        assert sess.get("agency_notice") == "Your Agency plan has room for 3 clients. Agency Pro has room for 10."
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
    leads, agency, pro = agency_tiers.TIERS
    assert atp.room_message(leads) == "Your Leads plan has room for 1 client. Agency has room for 3."
    assert atp.room_message(pro) == "Your Agency Pro plan has room for 10 clients."


def test_search_stops_at_the_monthly_leads():
    leads = agency_tiers.get("leads")
    today = dt.date(2026, 11, 27)
    assert atp.lead_refusal(leads, used=90, wanted=10, today=today) is None
    message = atp.lead_refusal(leads, used=95, wanted=10, today=today)
    assert message == ("Your Leads plan finds about 100 leads a month and 95 are used. Ask for 5 or fewer, "
                       "or wait until December 1.")
    assert "Wait until December 1" in atp.lead_refusal(leads, used=100, wanted=1, today=today)
    assert atp.lead_refusal(None, used=0, wanted=5, today=today) == "Choose a plan for your agency to find leads."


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
