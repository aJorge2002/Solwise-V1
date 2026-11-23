"""Consent history (project 1): append-only, latest wins, opt-in needs evidence, agents' opt-ins wait for a member."""

from __future__ import annotations

from contextlib import closing

import pytest
from agency_support import make_service, setup_two_agencies

from gambit.crm.access import Actor
from gambit.crm.service import Invalid, Queued


@pytest.fixture
def world(tmp_path):
    svc = make_service(tmp_path)
    a, _b, owner, _ = setup_two_agencies(svc)
    client = svc.create_client(owner, a, name="Acme")
    contact = svc.create_contact(owner, a, client, first_name="Ann", email="ann@x.com")
    return svc, a, owner, client, contact


def test_no_rows_means_unknown(world):
    svc, a, owner, client, contact = world
    assert svc.current_consent(owner, a, client, contact) == {"email": "unknown", "sms": "unknown", "call": "unknown"}


def test_latest_row_wins(world):
    svc, a, owner, client, contact = world
    svc.record_consent(owner, a, client, contact, channel="sms", status="opted_in", source="form", evidence="Quote form box")
    svc.record_consent(owner, a, client, contact, channel="sms", status="opted_out", source="reply", evidence="Replied STOP")
    assert svc.current_consent(owner, a, client, contact)["sms"] == "opted_out"
    view = svc.get_contact(owner, a, client, contact)
    assert view["consent"]["sms"] == "opted_out"
    assert [h["status"] for h in view["consent_history"]] == ["opted_out", "opted_in"]


def test_opt_in_needs_evidence(world):
    svc, a, owner, client, contact = world
    with pytest.raises(Invalid):
        svc.record_consent(owner, a, client, contact, channel="email", status="opted_in", source="manual", evidence=" ")


def test_bad_channel_or_status(world):
    svc, a, owner, client, contact = world
    with pytest.raises(Invalid):
        svc.record_consent(owner, a, client, contact, channel="fax", status="opted_out", source="manual")
    with pytest.raises(Invalid):
        svc.record_consent(owner, a, client, contact, channel="sms", status="maybe", source="manual")


def test_agent_opt_in_is_queued_opt_out_is_immediate(world):
    svc, a, owner, client, contact = world
    with closing(svc.store.connect()) as conn:
        agent_id = conn.execute("INSERT INTO agents (agency_id, name, allowed_actions, created_by, created_at) "
                                "VALUES (?, 'Bot', '[\"consent.record\"]', 't', 'now')", (a,)).lastrowid
    bot = Actor.agent(agent_id)
    with pytest.raises(Queued):
        svc.record_consent(bot, a, client, contact, channel="sms", status="opted_in", source="chat", evidence="Said yes")
    assert svc.current_consent(owner, a, client, contact)["sms"] == "unknown"
    svc.record_consent(bot, a, client, contact, channel="sms", status="opted_out", source="chat", evidence="Said stop")
    assert svc.current_consent(owner, a, client, contact)["sms"] == "opted_out"


def test_history_is_append_only(world):
    svc, a, owner, client, contact = world
    svc.record_consent(owner, a, client, contact, channel="email", status="opted_in", source="form", evidence="Signup box")
    svc.record_consent(owner, a, client, contact, channel="email", status="opted_in", source="form", evidence="Signup box")
    with closing(svc.store.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM consents").fetchone()[0] == 2
    assert svc.activity(owner, a, target=("contact", contact))[0]["action"] == "consent.record"


def test_filter_contacts_by_consent(world):
    svc, a, owner, client, contact = world
    other = svc.create_contact(owner, a, client, first_name="Bo")
    svc.record_consent(owner, a, client, contact, channel="sms", status="opted_out", source="reply", evidence="STOP")
    assert [r["id"] for r in svc.list_contacts(owner, a, client, consent=("sms", "opted_out"))[0]] == [contact]
    assert [r["id"] for r in svc.list_contacts(owner, a, client, consent=("sms", "unknown"))[0]] == [other]
