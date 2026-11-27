"""Money pages (project 7): a client's billing page, an invoice, the public pay pages, the Stripe webhook, the agency's
money page and the set-stripe command."""

from __future__ import annotations

import json

import pytest
from test_agency_web import AgencyEnv, text

from gambit.money import billing


@pytest.fixture
def env(tmp_path):
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    money = env.app.config["MONEY"]
    billing.set_stripe(money["crm"], money["sealer"], agency, key="sk_test_x", webhook_secret="whsec_x", markup=10)
    return client, agency, actor, c, money


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def test_invoice_flow_from_page_to_payment(env, world):
    client, agency, _actor, c, _money = world
    # R20 (UI revamp 3d, spec 8.9): old words "Invoices", new "Send an invoice"
    assert "Send an invoice" in text(client.get(f"/agency/c/{c}/billing"))
    response = post(env, client, f"/agency/c/{c}/billing", op="invoice", title="Setup", to_email="owner@valley.example",
                    due_date="2026-12-15", desc_1="Website setup", qty_1="1", unit_1="1,500", desc_2="", qty_2="", unit_2="")
    assert response.status_code == 302
    inv = env.svc.store.connect().execute("SELECT id, pay_token FROM invoices").fetchone()
    page = text(client.get(f"/agency/c/{c}/billing/invoices/{inv[0]}"))
    assert "Website setup" in page and "$1,500.00" in page
    post(env, client, f"/agency/c/{c}/billing/invoices/{inv[0]}", op="send")
    visitor = env.app.test_client()
    pay = text(visitor.get(f"/pay/{inv[1]}"))
    # R20 (UI revamp 5, spec 8.14): old words "Pay by card", new "Pay $1,500.00 by card"
    assert "$1,500.00" in pay and "Pay $1,500.00 by card" in pay
    go = visitor.post(f"/pay/{inv[1]}")
    assert go.status_code == 303 and go.headers["Location"].startswith("https://checkout.stripe.example/")
    event = {"type": "checkout.session.completed", "data": {"object": {"id": "cs_test_1", "mode": "payment",
             "payment_status": "paid", "amount_total": 150000, "metadata": {"invoice": inv[1], "agency": str(agency)}}}}
    assert visitor.post(f"/hooks/stripe/{agency}", data=json.dumps(event), headers={"Stripe-Signature": "bad"}).status_code == 400
    assert visitor.post(f"/hooks/stripe/{agency}", data=json.dumps(event), headers={"Stripe-Signature": "ok"}).status_code == 200
    assert "Paid" in text(visitor.get(f"/pay/{inv[1]}"))


def test_retainer_and_money_page(env, world):
    client, agency, _actor, c, _money = world
    post(env, client, f"/agency/c/{c}/billing", op="retainer", name="Monthly care", monthly="497")
    token = env.svc.store.connect().execute("SELECT pay_token FROM retainers").fetchone()[0]
    visitor = env.app.test_client()
    assert "$497.00 a month" in text(visitor.get(f"/pay/r/{token}"))
    assert visitor.post(f"/pay/r/{token}").status_code == 303
    page = text(client.get("/agency/money"))
    assert "Owed to you" in page and "Monthly recurring" in page


def test_staff_and_other_agencies_see_no_money(env, world):
    client, agency, _actor, c, _money = world
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert staff.get(f"/agency/c/{c}/billing").status_code == 404 and staff.get("/agency/money").status_code == 404
    visitor = env.app.test_client()
    assert visitor.get("/pay/nope").status_code == 404 and visitor.get("/pay/r/nope").status_code == 404
    assert client.post(f"/agency/c/{c}/billing", data={"op": "invoice"}).status_code == 403


def test_set_stripe_command(tmp_path, monkeypatch, capsys):
    from cryptography.fernet import Fernet

    from gambit.crm.admin import main as admin
    monkeypatch.setenv("GAMBIT_INTEGRATIONS_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("SK", "sk_live_secret")
    monkeypatch.setenv("WH", "whsec_secret")
    db = str(tmp_path / "crm.db")
    admin(["--db", db, "new-agency", "--name", "A", "--owner-email", "o@a.com"])
    assert admin(["--db", db, "set-stripe", "--agency", "1", "--key", "env:SK", "--webhook-secret", "env:WH",
                  "--markup", "15"]) == 0
    raw = (tmp_path / "crm.db").read_bytes()
    assert b"sk_live_secret" not in raw and b"whsec_secret" not in raw
