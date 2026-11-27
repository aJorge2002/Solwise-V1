"""Stage 2 (2026-11-27): the Get started card on Today, Dismiss, and Try or Remove the sample data, through the pages."""

from __future__ import annotations

from contextlib import closing

import pytest
from test_agency_web import AgencyEnv
from ui_helpers import card_of, plain_text

from gambit.crm import onboarding
from gambit.crm.access import Actor


def text(response):
    return response.get_data(as_text=True)


@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path)


@pytest.fixture
def owner(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    return client, agency, env.owner_actor(client, "owner@agency.com")


def links(node):
    return [n.attrs.get("href") for n in node.descendants() if n.tag == "a"]


def meter(node):
    return next(n.attrs for n in node.descendants() if n.tag == "meter")


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def test_a_new_agency_sees_get_started_with_four_one_click_steps(env, owner):
    client, _agency, _actor = owner
    html = text(client.get("/agency"))
    card = card_of(html, "Get started")
    words = plain_text(card)
    assert "0 of 4 done" in words
    for step in ("Find your first leads", "Send your first email", "Add your first client", "Turn on an AI agent or booking"):
        assert step in words, step
    assert "/work/outreach#or-find" in links(card) and "/agency/clients/new" in links(card)
    assert meter(card)["value"] == "0" and meter(card)["max"] == "4"


def test_steps_tick_and_link_to_the_first_client(env, owner):
    client, agency, actor = owner
    cid = env.svc.create_client(actor, agency, name="Valley Plumbing")
    card = card_of(text(client.get("/agency")), "Get started")
    assert "1 of 4 done" in plain_text(card)
    assert f"/agency/c/{cid}/setup" in links(card)


def test_dismiss_hides_the_card_for_good(env, owner):
    client, _agency, _actor = owner
    response = post(env, client, "/agency/get-started/dismiss")
    assert response.status_code == 302
    client.get("/agency")   # the notice once
    assert 'id="gs-title"' not in text(client.get("/agency"))


def test_dismiss_needs_csrf(env, owner):
    client, agency, _actor = owner
    assert client.post("/agency/get-started/dismiss", data={"csrf": "wrong"}).status_code in (400, 403)
    assert onboarding.card_open(env.svc, agency, leads=0, sent=0)


def test_try_sample_then_remove_it(env, owner):
    client, agency, actor = owner
    html = text(client.get("/agency"))
    assert "Try it with sample data" in html
    response = post(env, client, "/agency/sample")
    assert response.status_code == 302
    html = text(client.get("/agency"))
    assert "Valley Plumbing (Sample)" in html and "Remove sample data" in html
    assert "1 of 4 done" not in plain_text(card_of(html, "Get started"))   # the sample never ticks a step
    post(env, client, "/agency/sample/remove")
    assert env.svc.visible_clients(actor, agency) == []
    assert "Valley Plumbing (Sample)" not in text(client.get("/agency"))


def test_staff_see_no_card_and_cannot_add_the_sample(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner_client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner_client, "owner@agency.com")
    env.svc.add_member(agency, "staff@agency.com", "staff")
    staff = env.signed_in("staff@agency.com")
    html = text(staff.get("/agency"))
    assert "Get started" not in html and "Try it with sample data" not in html
    assert post(env, staff, "/agency/sample").status_code in (403, 404)
    assert onboarding.sample_id(env.svc, agency) is None


def test_this_month_band_leaves_the_sample_out(env, owner):
    client, agency, _actor = owner
    onboarding.add_sample(env.svc, agency)
    band = plain_text(card_of(text(client.get("/agency")), "This month"))
    assert "0 New clients" in band.replace("\n", " ") or "New clients" in band and "1 New clients" not in band


def test_sample_data_never_sends_even_on_a_press(tmp_path):
    from cryptography.fernet import Fernet
    from test_messaging_web import approved_number

    from gambit.crm.errors import Invalid
    menv = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = menv.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = menv.signed_in("owner@agency.com")
    actor = menv.owner_actor(client, "owner@agency.com")
    rt = menv.app.config["MESSAGING_RUNTIME"]
    sample = onboarding.add_sample(menv.svc, agency)
    approved_number((client, agency, actor, sample, rt))
    with closing(rt.crm.store.connect()) as conn:
        contact = conn.execute("SELECT id FROM contacts WHERE client_id = ? ORDER BY id LIMIT 1", (sample,)).fetchone()[0]
    for channel, subject in (("email", "Hello"), ("sms", "")):
        with pytest.raises(Invalid, match="sample data never sends"):
            rt.msg.queue(actor, agency, sample, contact, channel=channel, body="On our way", subject=subject)
    with closing(rt.crm.store.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0
