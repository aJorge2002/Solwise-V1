"""Messaging pages (project 2, Task 9): setup checklist, inbox and replies, call log and recordings, usage, health."""

from __future__ import annotations

import pytest
from test_agency_web import AgencyEnv, text

from gambit.messaging import a2p, numbers

NUMBER = "+15595550001"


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
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    rt = env.app.config["MESSAGING_RUNTIME"]
    return client, agency, actor, c, rt


def approved_number(world):
    _client, agency, actor, c, rt = world
    numbers.buy(rt, actor, agency, c, NUMBER)
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO messaging_accounts (client_id, agency_id, messaging_service_sid, a2p_status, updated_at) "
                     "VALUES (?, ?, 'MGsvc', 'approved', 'now') ON CONFLICT(client_id) DO UPDATE SET "
                     "a2p_status = 'approved', messaging_service_sid = 'MGsvc'", (c, agency))


def texted_in(world, body="Need a plumber", sid="SMin1", caller="+15595550101"):
    from gambit.messaging import sms
    _client, _agency, _actor, _c, rt = world
    sms.handle_inbound(rt, {"AccountSid": rt.fake_twilio.sid, "MessageSid": sid, "From": caller, "To": NUMBER,
                            "Body": body})
    return rt.crm.store.connect().execute("SELECT id FROM conversations").fetchone()[0]


def post(client, env, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def staff_client(env, agency, email="sam@agency.com"):
    env.svc.add_member(agency, email, "staff")
    staff = env.signed_in(email)
    staff.get("/agency")
    return staff


# ---------------------------------------------------------------- setup page
def test_setup_page_owner_only(env, world):
    client, agency, _actor, c, _rt = world
    page = text(client.get(f"/agency/c/{c}/messaging"))
    for step in ("Phone number", "Where calls go", "Forwarding", "Texting registration", "Email domain"):
        assert step in page
    staff = staff_client(env, agency)
    assert staff.get(f"/agency/c/{c}/messaging").status_code == 404
    assert post(staff, env, f"/agency/c/{c}/messaging", op="search", area_code="559").status_code == 404


def test_buy_flow_with_fake(env, world):
    client, _agency, _actor, c, rt = world
    page = text(post(client, env, f"/agency/c/{c}/messaging", op="search", area_code="559"))
    assert "+15595550001" in page
    response = post(client, env, f"/agency/c/{c}/messaging", op="buy", number="+15595550001")
    assert response.status_code == 302
    page = text(client.get(f"/agency/c/{c}/messaging"))
    assert "(559) 555-0001" in page or "+15595550001" in page
    assert rt.fake_twilio.called("buy_number")
    number_id = rt.crm.store.connect().execute("SELECT id FROM phone_numbers").fetchone()[0]
    post(client, env, f"/agency/c/{c}/messaging", op="routing", number_id=str(number_id), mode="forwarding",
         business_phone="559-555-7777", ring_seconds="20", retell_number="", textback="", recording="", screening="1")
    assert rt.crm.store.connect().execute("SELECT business_phone FROM phone_numbers").fetchone()[0] == "+15595557777"
    post(client, env, f"/agency/c/{c}/messaging", op="test_call", number_id=str(number_id))
    assert rt.fake_twilio.called("place_test_call")
    assert "AT&amp;T" in text(client.get(f"/agency/c/{c}/messaging"))   # carrier forwarding instructions


def test_a2p_and_domain_steps(env, world):
    client, _agency, _actor, c, rt = world
    numbers.buy(rt, world[2], world[1], c, NUMBER)
    response = post(client, env, f"/agency/c/{c}/messaging", op="a2p_submit", kind="sole_proprietor", first_name="Val",
                    last_name="Lee", street="1 Main St", city="Fresno", region="CA", postal_code="93721",
                    mobile="559-555-9999", email="val@valley.example", sample_1="Hi. Reply STOP to opt out.",
                    sample_2="Your visit is tomorrow. Reply STOP to opt out.", opt_in="Customers text us first.")
    assert response.status_code == 302
    assert "code" in text(client.get(f"/agency/c/{c}/messaging")).lower()
    post(client, env, f"/agency/c/{c}/messaging", op="domain_add", domain="valleyplumbing.example",
         from_name="Valley Plumbing", local_part="hello")
    page = text(client.get(f"/agency/c/{c}/messaging"))
    assert "_domainkey.valleyplumbing.example" in page
    rt.fake_aws.identities["valleyplumbing.example"] = "SUCCESS"
    post(client, env, f"/agency/c/{c}/messaging", op="domain_check")
    assert rt.crm.store.connect().execute("SELECT status FROM email_domains").fetchone()[0] == "verified"


def test_release_needs_the_number_typed(env, world):
    client, _agency, _actor, c, rt = world
    approved_number(world)
    number_id = rt.crm.store.connect().execute("SELECT id FROM phone_numbers").fetchone()[0]
    post(client, env, f"/agency/c/{c}/messaging", op="release", number_id=str(number_id), confirm="nope")
    assert not rt.fake_twilio.called("release_number")
    post(client, env, f"/agency/c/{c}/messaging", op="release", number_id=str(number_id), confirm=NUMBER)
    assert rt.fake_twilio.called("release_number")


# ---------------------------------------------------------------- inbox
def test_inbox_lists_and_marks_read(env, world):
    client, _agency, _actor, c, _rt = world
    approved_number(world)
    conv = texted_in(world)
    page = text(client.get(f"/agency/c/{c}/inbox"))
    assert "Need a plumber" in page and '<span class="ui-pill">New</span>' in page   # R20 (3a): the "1 unread" pill is now "New"
    assert "Need a plumber" not in text(client.get(f"/agency/c/{c}/inbox?unread=1&channel=email"))
    page = text(client.get(f"/agency/c/{c}/inbox/{conv}"))
    assert "Need a plumber" in page
    assert '<span class="ui-pill">New</span>' not in text(client.get(f"/agency/c/{c}/inbox"))


def test_reply_sends_through_the_queue(env, world):
    client, _agency, _actor, c, rt = world
    approved_number(world)
    conv = texted_in(world)
    response = post(client, env, f"/agency/c/{c}/inbox/{conv}", channel="sms", body="On our way")
    assert response.status_code == 302
    assert rt.crm.store.connect().execute("SELECT status FROM outbox").fetchone()[0] == "queued"
    assert "On our way" in text(client.get(f"/agency/c/{c}/inbox/{conv}"))


def test_reply_box_hidden_for_opted_out_channel(env, world):
    client, _agency, _actor, c, _rt = world
    approved_number(world)
    conv = texted_in(world)
    assert 'name="channel" value="sms"' in text(client.get(f"/agency/c/{c}/inbox/{conv}"))
    texted_in(world, body="STOP", sid="SMin2")
    page = text(client.get(f"/agency/c/{c}/inbox/{conv}"))
    assert 'name="channel" value="sms"' not in page and "opted out" in page.lower()


def test_sms_reply_refused_until_approved_with_message(env, world):
    client, agency, actor, c, rt = world
    numbers.buy(rt, actor, agency, c, NUMBER)   # bought, texting not registered yet
    conv = texted_in(world)
    page = text(client.get(f"/agency/c/{c}/inbox/{conv}"))
    assert "texting not approved yet" in page.lower()
    response = post(client, env, f"/agency/c/{c}/inbox/{conv}", channel="sms", body="Hi")
    assert response.status_code == 302
    assert "not approved" in text(client.get(f"/agency/c/{c}/inbox/{conv}")).lower()
    assert rt.crm.store.connect().execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0


def test_other_client_conversation_and_recording_404(env, world):
    client, agency, actor, c, rt = world
    approved_number(world)
    conv = texted_in(world)
    other = env.svc.create_client(actor, agency, name="Other Co")
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO calls (agency_id, client_id, twilio_sid, outcome, recording_sid, at) "
                     "VALUES (?, ?, 'CA1', 'answered', 'RE1', 'now')", (agency, c))
    call = rt.crm.store.connect().execute("SELECT id FROM calls").fetchone()[0]
    assert client.get(f"/agency/c/{c}/calls/{call}/recording").data == b"ID3fake-mp3"
    for url in (f"/agency/c/{other}/inbox/{conv}", f"/agency/c/{other}/calls/{call}/recording",
                f"/agency/c/{other}/inbox/{conv}/media/1/0"):
        assert client.get(url).status_code == 404, url
    boss_agency = env.svc.create_agency("Rival", "boss@rival.com")
    boss = env.signed_in("boss@rival.com")
    env.owner_actor(boss, "boss@rival.com")
    assert boss_agency
    for url in (f"/agency/c/{c}/inbox", f"/agency/c/{c}/inbox/{conv}", f"/agency/c/{c}/calls",
                f"/agency/c/{c}/calls/{call}/recording", f"/agency/c/{c}/usage", f"/agency/c/{c}/messaging"):
        assert boss.get(url).status_code == 404, url


def test_call_log_filters(env, world):
    client, agency, _actor, c, rt = world
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO calls (agency_id, client_id, twilio_sid, from_number, outcome, recording_sid, at) VALUES "
                     "(?, ?, 'CA1', '+15595550101', 'answered', 'RE1', '2026-11-22T10:00:00'), "
                     "(?, ?, 'CA2', '+15595550102', 'voicemail', '', '2026-11-22T11:00:00')", (agency, c, agency, c))
    page = text(client.get(f"/agency/c/{c}/calls"))
    assert "(559) 555-0101" in page and "(559) 555-0102" in page
    missed = text(client.get(f"/agency/c/{c}/calls?show=missed"))
    assert "(559) 555-0102" in missed and "(559) 555-0101" not in missed
    recorded = text(client.get(f"/agency/c/{c}/calls?show=recorded"))
    assert "(559) 555-0101" in recorded and "(559) 555-0102" not in recorded


def test_mms_picture_is_proxied(env, world):
    client, _agency, _actor, c, rt = world
    approved_number(world)
    from gambit.messaging import sms
    sms.handle_inbound(rt, {"AccountSid": rt.fake_twilio.sid, "MessageSid": "SMpic", "From": "+15595550101",
                            "To": NUMBER, "Body": "", "NumMedia": "1",
                            "MediaUrl0": "https://api.twilio.com/2010-04-01/Accounts/AC/Messages/MM/Media/ME1"})
    conv, message = rt.crm.store.connect().execute("SELECT conversation_id, id FROM messages").fetchone()
    response = client.get(f"/agency/c/{c}/inbox/{conv}/media/{message}/0")
    assert response.status_code == 200 and response.mimetype == "image/jpeg"
    assert f"/inbox/{conv}/media/{message}/0" in text(client.get(f"/agency/c/{c}/inbox/{conv}"))


def test_unread_dot_in_nav(env, world):
    client, _agency, _actor, c, _rt = world
    assert "nav-dot" not in text(client.get("/agency"))
    approved_number(world)
    texted_in(world)
    assert "nav-dot" in text(client.get("/agency"))


def test_contact_page_shows_the_conversation(env, world):
    client, _agency, _actor, c, rt = world
    approved_number(world)
    conv = texted_in(world)
    contact = rt.crm.store.connect().execute("SELECT id FROM contacts").fetchone()[0]
    page = text(client.get(f"/agency/c/{c}/contacts/{contact}"))
    assert "Need a plumber" in page and f"/inbox/{conv}" in page


# ---------------------------------------------------------------- usage and health
def test_usage_totals(env, world):
    client, agency, _actor, c, rt = world
    from gambit.messaging.numbers import add_usage
    with rt.crm.transaction() as conn:
        add_usage(conn, agency, c, rt.msg.now()[:7], "sms_out", 12_300, quantity=2)
        add_usage(conn, agency, c, rt.msg.now()[:7], "number", 1_150_000)
    page = text(client.get(f"/agency/c/{c}/usage"))
    assert "$1.16" in page and "Texts sent" in page
    assert "$1.16" in text(client.get("/agency/usage"))
    staff = staff_client(env, agency)
    assert staff.get(f"/agency/c/{c}/usage").status_code == 404 and staff.get("/agency/usage").status_code == 404


def test_health_page_owner_only_no_secrets(env, world):
    client, agency, _actor, c, rt = world
    rt.crm.set_agency_messaging(agency, rt.sealer, twilio_sid="ACmain", twilio_token="tok-health-secret",
                                aws_key_id="AKIAHEALTH", aws_secret="aws-health-secret")
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO unmatched_email (agency_id, s3_key, sender, subject, received_at) "
                     "VALUES (?, 'k1', 'stranger@x.example', 'Question', 'now')", (agency,))
    page = text(client.get("/agency/health"))
    assert "Worker" in page and "stranger@x.example" in page
    for secret in ("tok-health-secret", "AKIAHEALTH", "aws-health-secret"):
        assert secret not in page
    staff = staff_client(env, agency)
    assert staff.get("/agency/health").status_code == 404


def test_post_needs_csrf(env, world):
    client, _agency, _actor, c, _rt = world
    approved_number(world)
    conv = texted_in(world)
    for op in ("search", "buy", "routing", "test_call", "a2p_submit", "a2p_code", "a2p_refresh", "domain_add",
               "domain_check", "release"):
        assert client.post(f"/agency/c/{c}/messaging", data={"op": op}).status_code == 403, op
    assert client.post(f"/agency/c/{c}/inbox/{conv}", data={"channel": "sms", "body": "x"}).status_code == 403


def test_pages_404_when_messaging_is_off(tmp_path):
    env = AgencyEnv(tmp_path)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    for url in (f"/agency/c/{c}/inbox", f"/agency/c/{c}/messaging", "/agency/usage", "/agency/health"):
        assert client.get(url).status_code == 404, url
    assert "/inbox" not in text(client.get(f"/agency/c/{c}"))


def test_staff_reads_inbox_but_no_setup_tabs(env, world):
    client, agency, _actor, c, _rt = world
    approved_number(world)
    texted_in(world)
    staff = staff_client(env, agency)
    page = text(staff.get(f"/agency/c/{c}/inbox"))
    # R20 (UI revamp 2.7): the menu is gone, so the "no setup link" half reads Client More, where the links now live
    assert "Need a plumber" in page and f"/agency/c/{c}/messaging" not in text(staff.get(f"/agency/c/{c}/more"))
    owner_page = text(client.get(f"/agency/c/{c}/more"))   # R20 (UI revamp 2.7): the menu links moved to Client More
    assert f"/agency/c/{c}/messaging" in owner_page and f"/agency/c/{c}/calls" in owner_page
    assert a2p   # imported for the setup flow helpers


# ---------------------------------------------------------------- Task 10: client delete and porting on the pages
def test_client_delete_page_releases_numbers(env, world):
    client, _agency, _actor, c, rt = world
    approved_number(world)
    page = text(client.get(f"/agency/c/{c}/about"))
    assert "phone numbers are released" in page
    post(client, env, f"/agency/c/{c}/delete", confirm_name="Valley Plumbing")
    assert rt.fake_twilio.called("release_number")
    assert rt.crm.store.connect().execute("SELECT COUNT(*) FROM client_accounts").fetchone()[0] == 0


def test_port_flow_on_setup_page(env, world):
    import io
    client, _agency, _actor, c, rt = world
    approved_number(world)
    form = {"op": "port_submit", "number": "559-555-4444", "carrier": "AT&T", "account_number": "ACCT-1", "pin": "4321",
            "billing_name": "Valley Plumbing LLC", "street": "1 Main St", "city": "Fresno", "region": "CA",
            "postal_code": "93721", "authorized_name": "Val Lee", "authorized_email": "val@valley.example",
            "cell_phone": "559-555-9999", "csrf": env.csrf(client), "bill": (io.BytesIO(b"%PDF-1.4 bill"), "bill.pdf")}
    response = client.post(f"/agency/c/{c}/messaging", data=form, content_type="multipart/form-data")
    assert response.status_code == 302
    page = text(client.get(f"/agency/c/{c}/messaging"))
    assert "(559) 555-4444" in page and "Submitted" in page and "4321" not in page
    rt.fake_twilio.port_status = "Waiting for Signature"
    port_id = rt.crm.store.connect().execute("SELECT id FROM port_requests").fetchone()[0]
    post(client, env, f"/agency/c/{c}/messaging", op="port_refresh", port_id=str(port_id))
    assert "signature" in text(client.get(f"/agency/c/{c}/messaging")).lower()
    assert client.post(f"/agency/c/{c}/messaging", data={"op": "port_submit"}).status_code == 403
