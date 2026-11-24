"""Texting (project 2): A2P registration (EIN and sole proprietor), sending, receiving, STOP/START, back-fill, media."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.crm.service import Forbidden, Invalid, NotFound
from gambit.messaging import a2p, numbers, outbox, sms
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.worker import Worker

NUMBER = "+15595550000"
STANDARD = {"kind": "standard", "legal_name": "Valley Plumbing LLC", "ein": "12-3456789", "business_type": "LLC",
            "street": "1 Main St", "city": "Fresno", "region": "CA", "postal_code": "93721",
            "website": "https://valleyplumbing.example", "contact_name": "Val Lee", "contact_email": "val@valley.example",
            "contact_phone": "559-555-9999", "sample_1": "Sorry we missed your call! How can we help? Reply STOP to opt out.",
            "sample_2": "Your appointment is tomorrow at 9am. Reply STOP to opt out.",
            "opt_in": "Customers text us first, call us, or tick the box on our quote form.",
            # 2026-11-23: Twilio now requires the industry and an authorized representative
            "industry": "CONSTRUCTION", "rep_first_name": "Val", "rep_last_name": "Lee", "rep_email": "val@valley.example",
            "rep_phone": "559-555-9999", "rep_title": "Owner", "rep_position": "CEO"}
SOLE = {"kind": "sole_proprietor", "first_name": "Val", "last_name": "Lee", "street": "1 Main St", "city": "Fresno",
        "region": "CA", "postal_code": "93721", "mobile": "559-555-9999", "email": "val@valley.example",
        "sample_1": STANDARD["sample_1"], "sample_2": STANDARD["sample_2"], "opt_in": STANDARD["opt_in"],
        "industry": "CONSTRUCTION"}


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.demo.invalid", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg, world.twilio = world.rt.msg, world.rt.fake_twilio
    numbers.buy(world.rt, world.owner, world.a, world.client, NUMBER)
    return world


def approve(w):
    a2p.submit(w.rt, w.owner, w.a, w.client, STANDARD)
    w.twilio.brand_status, w.twilio.campaign_status = "APPROVED", "VERIFIED"
    a2p.refresh(w.rt, w.a, w.client)   # brand approved: campaign created
    a2p.refresh(w.rt, w.a, w.client)   # campaign verified
    assert w.rows("SELECT a2p_status FROM messaging_accounts")[0]["a2p_status"] == "approved"


def inbound(w, body, sid="SMin1", caller="+15595550101", **extra):
    return sms.handle_inbound(w.rt, {"AccountSid": "ACfake", "MessageSid": sid, "From": caller, "To": NUMBER,
                                     "Body": body, **extra})


def test_standard_needs_ein_sole_prop_does_not(w):
    with pytest.raises(Invalid):
        a2p.submit(w.rt, w.owner, w.a, w.client, {**STANDARD, "ein": ""})
    a2p.submit(w.rt, w.owner, w.a, w.client, SOLE)
    assert w.twilio.called("create_brand")[0]["sole_proprietor"] is True
    assert w.rows("SELECT a2p_status, a2p_kind FROM messaging_accounts")[0] == {"a2p_status": "waiting_for_code",
                                                                                "a2p_kind": "sole_proprietor"}


def test_ein_stored_sealed_and_masked(w):
    a2p.submit(w.rt, w.owner, w.a, w.client, STANDARD)
    assert b"123456789" not in w.crm.store.path.read_bytes() and b"12-3456789" not in w.crm.store.path.read_bytes()
    assert a2p.summary(w.rt, w.owner, w.a, w.client)["ein"] == "*****6789"


def test_submit_request_order(w):
    a2p.submit(w.rt, w.owner, w.a, w.client, STANDARD)
    order = [name for name, _ in w.twilio.calls if name in ("create_customer_profile", "submit_bundle",
                                                             "create_trust_product", "create_brand",
                                                             "create_messaging_service", "add_number_to_service")]
    assert order == ["create_messaging_service", "add_number_to_service", "create_customer_profile", "submit_bundle",
                     "create_trust_product", "submit_bundle", "create_brand"]
    assert not w.twilio.called("create_campaign")   # only after the brand is approved


def test_refresh_rejected_shows_reason(w):
    a2p.submit(w.rt, w.owner, w.a, w.client, STANDARD)
    w.twilio.brand_status = "FAILED"
    a2p.refresh(w.rt, w.a, w.client)
    row = w.rows("SELECT a2p_status, a2p_reason FROM messaging_accounts")[0]
    assert row["a2p_status"] == "rejected" and "EIN" in row["a2p_reason"]


def test_staff_cannot_submit(w):
    with pytest.raises(Forbidden):
        a2p.submit(w.rt, w.staff(), w.a, w.client, STANDARD)


def test_cannot_send_until_approved_but_inbound_arrives(w):
    inbound(w, "Do you fix water heaters?")
    contact = w.rows("SELECT id FROM contacts WHERE phone = '+15595550101'")[0]["id"]
    with pytest.raises(Invalid):
        w.msg.queue(w.owner, w.a, w.client, contact, channel="sms", body="Yes we do")
    approve(w)
    w.msg.queue(w.owner, w.a, w.client, contact, channel="sms", body="Yes we do")
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    [sent] = w.twilio.called("send_sms")
    assert sent["to"] == "+15595550101" and sent["body"] == "Yes we do" and sent["messaging_service_sid"]
    assert w.rows("SELECT status FROM messages WHERE direction = 'out'")[0]["status"] == "sent"


def test_stop_then_start(w):
    inbound(w, "STOP", sid="SM1")
    contact = w.rows("SELECT id FROM contacts WHERE phone = '+15595550101'")[0]["id"]
    history = w.crm.get_contact(w.owner, w.a, w.client, contact)["consent_history"]
    assert history[0]["status"] == "opted_out" and history[0]["source"] == "stop" and history[0]["evidence"] == "STOP"
    inbound(w, "start", sid="SM2")
    assert w.crm.current_consent(w.owner, w.a, w.client, contact)["sms"] == "opted_in"


def test_stop_inside_a_sentence_is_not_an_opt_out(w):
    inbound(w, "Please don't stop by before noon", sid="SM1")
    contact = w.rows("SELECT id FROM contacts WHERE phone = '+15595550101'")[0]["id"]
    assert w.crm.current_consent(w.owner, w.a, w.client, contact)["sms"] == "unknown"


def test_status_callback_moves_status(w):
    approve(w)
    inbound(w, "hi")
    contact = w.rows("SELECT id FROM contacts WHERE phone = '+15595550101'")[0]["id"]
    w.msg.queue(w.owner, w.a, w.client, contact, channel="sms", body="Hello")
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()
    sid = w.rows("SELECT provider_id FROM messages WHERE direction = 'out'")[0]["provider_id"]
    sms.handle_status(w.rt, {"AccountSid": "ACfake", "MessageSid": sid, "MessageStatus": "delivered"})
    assert w.rows("SELECT status FROM messages WHERE direction = 'out'")[0]["status"] == "delivered"
    assert w.rows("SELECT kind, quantity FROM usage WHERE kind = 'sms_out'")[0]["quantity"] == 1


def test_backfill_adds_missed_inbound_once(w):
    w.twilio.add_inbound(from_="+15595550133", to=NUMBER, body="Are you open Sunday?")
    sms.backfill_sms(w.msg, w.a, w.client, w.rt.providers(w.a, w.client), since=None)
    sms.backfill_sms(w.msg, w.a, w.client, w.rt.providers(w.a, w.client), since=None)
    assert [r["body"] for r in w.rows("SELECT body FROM messages WHERE direction = 'in'")] == ["Are you open Sunday?"]


def test_mms_media_proxied_for_members_only(w):
    inbound(w, "Here is the leak", NumMedia="1", MediaUrl0="https://api.twilio.com/2010-04-01/Accounts/AC/Messages/M/Media/ME1")
    message_id = w.rows("SELECT id FROM messages WHERE direction = 'in'")[0]["id"]
    kind, data = sms.media_bytes(w.rt, w.owner, w.a, w.client, message_id, 0)
    assert kind == "image/jpeg" and data
    with pytest.raises(NotFound):
        sms.media_bytes(w.rt, w.owner_b, w.b, w.client, message_id, 0)
    with pytest.raises(NotFound):
        sms.media_bytes(w.rt, w.owner, w.a, w.client, message_id, 5)


def test_finder_recognizes_a_sent_text(w):
    approve(w)
    inbound(w, "hi")
    contact = w.rows("SELECT id FROM contacts WHERE phone = '+15595550101'")[0]["id"]
    row = w.msg.queue(w.owner, w.a, w.client, contact, channel="sms", body="Hello there")
    w.twilio.send_sms(to="+15595550101", body="Hello there", messaging_service_sid="MG", status_url="u")
    with w.crm._reading() as conn:
        found = outbox.FINDERS["sms"](conn, dict(conn.execute("SELECT * FROM outbox WHERE id = ?", (row,)).fetchone()),
                                       w.msg)
    assert found and found.startswith("SM")
