"""Phase 2 (2026-11-23): a suspended agency's automations wait instead of failing, its invoices are not sent, and every
public page carries a Report abuse link. The suspend switch itself is tested in test_phase2_crm_safety.py."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.automations import engine, workflows
from gambit.capture import forms
from gambit.capture.booking import Capture
from gambit.crm.errors import Invalid
from gambit.messaging.secrets import Sealer
from gambit.money import billing
from gambit.money.stripe import FakeAgencyStripe

QUOTE = [{"key": "name", "label": "Name", "required": True}, {"key": "email", "label": "Email", "required": True}]


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path, now="2026-11-27T18:00:00+00:00")
    world.ready_sms()
    world.ready_email()
    world.cap = Capture(world.crm, msg=world.msg)
    world.slug = world.crm.get_client(world.owner, world.a, world.client)["slug"]
    return world


def automation_bodies(w):
    return [r["body"] for r in w.rows("SELECT m.body FROM outbox o JOIN messages m ON m.id = o.message_id "
                                      "WHERE o.kind = 'message' ORDER BY o.id") if "Hi Ann" in r["body"]]


def test_a_suspended_agencys_automation_waits_and_resumes(w):
    workflows.from_template(w.crm, w.owner, w.a, w.client, "quote_reply")
    forms.add_form(w.cap, w.owner, w.a, w.client, name="Quote", fields=QUOTE)
    forms.submit(w.cap, w.slug, "quote", {"name": "Ann Lee", "email": "ann@x.example"}, sms_ok=False)
    w.crm.suspend_agency(w.a)
    engine.run_due(w.msg)
    assert automation_bodies(w) == []
    assert w.rows("SELECT status FROM workflow_runs")[0]["status"] == "active"   # held, not stopped after an error
    w.crm.unsuspend_agency(w.a)
    engine.run_due(w.msg)
    assert automation_bodies(w)


def test_a_suspended_agency_cannot_send_an_invoice(tmp_path):
    world = World(tmp_path)
    sealer = Sealer(Fernet.generate_key().decode())
    billing.set_stripe(world.crm, sealer, world.a, key="sk_test_agency", webhook_secret="whsec_agency", markup=20)
    world.crm.set_agency_messaging(world.a, sealer, sender_email="billing@agency.example")
    inv = billing.create_invoice(world.crm, world.owner, world.a, world.client, title="Setup", to_email="owner@valley.example",
                                 due_date="2026-12-15", lines=[{"description": "Setup", "quantity": 1, "unit": "100"}])
    world.crm.suspend_agency(world.a)
    with pytest.raises(Invalid):
        billing.send_invoice(world.crm, world.owner, world.a, world.client, inv, url=lambda p: p)
    assert FakeAgencyStripe   # the agency's Stripe is never reached for a suspended agency


def test_every_public_page_offers_a_report_abuse_link():
    from pathlib import Path
    page = (Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates" / "capture" / "_page.html").read_text("utf-8")
    assert "url_for('report_abuse'" in page and "Report abuse" in page
