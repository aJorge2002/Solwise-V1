"""Phase 2 messaging fixes against Twilio's and Amazon's current docs (2026-11-23): A2P (ISV secondary profile, sole
proprietor starter flow, campaign checks, errors, fees), port-in completion and rejection, the fallback recording,
SES bounce lookup by message id, S3 listing details, and the inbound text price."""

from __future__ import annotations

import datetime as dt
import json
import urllib.parse

import pytest
from cryptography.fernet import Fernet
from messaging_support import World

from gambit.crm.service import Invalid
from gambit.messaging import a2p, email_inbound, numbers, porting, sms
from gambit.messaging.aws import AwsApi
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.service import Providers
from gambit.messaging.twilio import TWIMLETS, TwilioApi, fallback_voice_url

NUMBER = "+15595550000"
SAMPLE_1 = "Sorry we missed your call! How can we help? Reply STOP to opt out."
SAMPLE_2 = "Your appointment is tomorrow at 9am. Reply STOP to opt out."
FLOW = "Customers text us first, call us, or tick the box on our quote form."
STANDARD = {"kind": "standard", "legal_name": "Valley Plumbing LLC", "ein": "12-3456789", "business_type": "LLC",
            "industry": "CONSTRUCTION", "street": "1 Main St", "city": "Fresno", "region": "CA", "postal_code": "93721",
            "website": "https://valleyplumbing.example", "contact_name": "Val Lee", "contact_email": "val@valley.example",
            "contact_phone": "559-555-9999", "rep_first_name": "Val", "rep_last_name": "Lee",
            "rep_email": "val@valley.example", "rep_phone": "559-555-9999", "rep_title": "Owner", "rep_position": "CEO",
            "sample_1": SAMPLE_1, "sample_2": SAMPLE_2, "opt_in": FLOW}
SOLE = {"kind": "sole_proprietor", "first_name": "Val", "last_name": "Lee", "industry": "CONSTRUCTION",
        "street": "1 Main St", "city": "Fresno", "region": "CA", "postal_code": "93721", "mobile": "559-555-9999",
        "email": "val@valley.example", "sample_1": SAMPLE_1, "sample_2": SAMPLE_2, "opt_in": FLOW}


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.solwise.example", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg, world.twilio, world.aws = world.rt.msg, world.rt.fake_twilio, world.rt.fake_aws
    numbers.buy(world.rt, world.owner, world.a, world.client, NUMBER)
    return world


def end_users(w, kind):
    return [c for c in w.twilio.called("create_end_user") if c["kind"] == kind]


def attached(w, bundle):
    return [c["object_sid"] for c in w.twilio.called("attach") if c["bundle_sid"] == bundle]


# ---------------------------------------------------------------- A2P items 1 to 3: the standard secondary profile
def test_phase2_standard_profile_matches_isv_flow(w):
    a2p.submit(w.rt, w.owner, w.a, w.client, STANDARD)
    [profile] = w.twilio.called("create_customer_profile")
    assert profile["policy_sid"] == a2p.SECONDARY_PROFILE_POLICY
    profile_sid = w.rows("SELECT a2p_profile_sid FROM messaging_accounts")[0]["a2p_profile_sid"]
    [doc] = w.twilio.called("create_supporting_document")
    assert doc["kind"] == "customer_profile_address" and doc["attributes"]["address_sids"].startswith("AD")
    objects = attached(w, profile_sid)
    assert any(o.startswith("RD") for o in objects) and not any(o.startswith("AD") for o in objects)
    [business] = end_users(w, "customer_profile_business_information")
    assert business["attributes"]["business_industry"] == "CONSTRUCTION"
    assert business["attributes"]["business_regions_of_operation"] == "USA_AND_CANADA"
    assert business["attributes"]["business_registration_identifier"] == "EIN"
    [rep] = end_users(w, "authorized_representative_1")
    assert rep["attributes"] == {"first_name": "Val", "last_name": "Lee", "email": "val@valley.example",
                                 "phone_number": "+15595559999", "business_title": "Owner", "job_position": "CEO"}
    assert a2p.DEMO_PRIMARY_PROFILE in objects   # the ISV's primary profile (demo placeholder)
    names = [n for n, _ in w.twilio.calls if n in ("create_evaluation", "submit_bundle")]
    assert names == ["create_evaluation", "submit_bundle", "create_evaluation", "submit_bundle"]
    assert [e["policy_sid"] for e in w.twilio.called("create_evaluation")] == [a2p.SECONDARY_PROFILE_POLICY,
                                                                               a2p.A2P_PROFILE_POLICY]


def test_phase2_live_needs_the_primary_profile(w):
    w.rt.config = MessagingConfig("live", "reply.solwise.example", "https://s.example", w.rt.config.key, None)
    w.rt.providers = lambda agency_id, client_id=None: Providers(w.twilio, w.aws)
    with pytest.raises(Invalid) as err:
        a2p.submit(w.rt, w.owner, w.a, w.client, STANDARD)
    assert "primary" in str(err.value).lower()
    assert not w.twilio.called("create_customer_profile")


def test_phase2_standard_needs_industry_and_representative(w):
    for missing in ("industry", "rep_title", "rep_position"):
        with pytest.raises(Invalid):
            a2p.submit(w.rt, w.owner, w.a, w.client, {**STANDARD, missing: ""})
    with pytest.raises(Invalid):
        a2p.submit(w.rt, w.owner, w.a, w.client, {**STANDARD, "rep_position": "Boss"})


# ---------------------------------------------------------------- A2P item 4: the sole proprietor branch
def test_phase2_sole_proprietor_uses_starter_profile(w):
    a2p.submit(w.rt, w.owner, w.a, w.client, SOLE)
    [profile] = w.twilio.called("create_customer_profile")
    [trust] = w.twilio.called("create_trust_product")
    assert profile["policy_sid"] == a2p.STARTER_PROFILE_POLICY and trust["policy_sid"] == a2p.SOLE_PROP_TRUST_POLICY
    [starter] = end_users(w, "starter_customer_profile_information")
    assert starter["attributes"] == {"first_name": "Val", "last_name": "Lee", "email": "val@valley.example",
                                     "phone_number": "+15595559999"}
    [info] = end_users(w, "sole_proprietor_information")
    assert info["attributes"] == {"brand_name": "Valley Plumbing", "vertical": "CONSTRUCTION",
                                  "mobile_phone_number": "+15595559999"}
    assert not end_users(w, "customer_profile_business_information")
    assert w.twilio.called("create_brand")[0]["sole_proprietor"] is True


# ---------------------------------------------------------------- A2P item 5: campaign checks and use case
def test_phase2_campaign_text_checked_before_twilio(w):
    with pytest.raises(Invalid) as err:
        a2p.submit(w.rt, w.owner, w.a, w.client, {**STANDARD, "opt_in": "They text us first."})
    assert "40" in str(err.value)
    with pytest.raises(Invalid):
        a2p.submit(w.rt, w.owner, w.a, w.client, {**STANDARD, "sample_1": "Hi. Reply STOP."})
    assert not w.twilio.called("create_customer_profile")


def approve_brand(w, form):
    a2p.submit(w.rt, w.owner, w.a, w.client, form)
    w.twilio.brand_status = "APPROVED"
    a2p.refresh(w.rt, w.a, w.client)
    return w.twilio.called("create_campaign")[0]


def test_phase2_sole_proprietor_campaign_use_case(w):
    assert approve_brand(w, SOLE)["use_case"] == "SOLE_PROPRIETOR"


def test_phase2_standard_campaign_use_case(w):
    campaign = approve_brand(w, STANDARD)
    assert campaign["use_case"] == "CUSTOMER_CARE" and len(campaign["description"]) >= 40
    assert len(campaign["message_flow"]) >= 40 and 2 <= len(campaign["samples"]) <= 5


# ---------------------------------------------------------------- A2P item 6: errors
def test_phase2_brand_errors_are_the_reason(w):
    a2p.submit(w.rt, w.owner, w.a, w.client, STANDARD)
    w.twilio.brand_status = "FAILED"
    w.twilio.brand_errors = [{"code": 30794, "description": "TAX ID does not match the business name"}]
    a2p.refresh(w.rt, w.a, w.client)
    assert "TAX ID" in w.rows("SELECT a2p_reason FROM messaging_accounts")[0]["a2p_reason"]


def test_phase2_campaign_errors_are_the_reason(w):
    approve_brand(w, STANDARD)
    w.twilio.campaign_status = "FAILED"
    w.twilio.campaign_errors = [{"code": 30896, "description": "Opt in flow is not clear"}]
    a2p.refresh(w.rt, w.a, w.client)
    row = w.rows("SELECT a2p_status, a2p_reason FROM messaging_accounts")[0]
    assert row["a2p_status"] == "rejected" and "Opt in flow" in row["a2p_reason"]


# ---------------------------------------------------------------- A2P item 7: fees
def test_phase2_registration_fee_by_kind(w):
    a2p.submit(w.rt, w.owner, w.a, w.client, SOLE)
    assert w.rows("SELECT cost_micro FROM usage WHERE kind = 'a2p'")[0]["cost_micro"] == 19_500_000
    other = w.crm.create_client(w.owner, w.a, name="Hill Electric")
    numbers.buy(w.rt, w.owner, w.a, other, "+15595550002")
    a2p.submit(w.rt, w.owner, w.a, other, STANDARD)
    assert w.rows("SELECT cost_micro FROM usage WHERE kind = 'a2p' AND client_id = ?", other)[0]["cost_micro"] == 61_000_000


def test_phase2_campaign_monthly_fee(w):
    approve_brand(w, SOLE)
    w.twilio.campaign_status = "VERIFIED"
    a2p.refresh(w.rt, w.a, w.client)
    a2p.charge_campaigns(w.msg)
    a2p.charge_campaigns(w.msg)
    assert w.rows("SELECT quantity, cost_micro FROM usage WHERE kind = 'a2p_monthly'") == [
        {"quantity": 1, "cost_micro": 2_000_000}]
    from gambit.messaging import worker as worker_mod
    assert a2p.charge_campaigns in worker_mod.PERIODIC


# ---------------------------------------------------------------- porting items 8 and 9
PORT = {"carrier": "AT&T", "account_number": "123456", "pin": "1111", "billing_name": "Valley Plumbing",
        "street": "1 Main St", "city": "Fresno", "region": "CA", "postal_code": "93721", "authorized_name": "Val Lee",
        "authorized_email": "val@valley.example", "number": "559-555-0123", "cell_phone": "559-555-9999"}
BILL = b"%PDF-1.4 fake bill"


def test_phase2_completed_port_looks_up_the_incoming_number(w):
    port_id = porting.submit(w.rt, w.owner, w.a, w.client, PORT, bill=BILL)
    w.twilio.port_status = "Completed"
    assert porting.refresh(w.rt, w.a, w.client, port_id) == "completed"
    assert w.twilio.called("find_number") == [{"number": "+15595550123"}]
    sid = w.rows("SELECT twilio_sid FROM phone_numbers WHERE number = '+15595550123'")[0]["twilio_sid"]
    assert sid.startswith("PN") and not sid.startswith("PU")
    assert w.twilio.called("update_number")[-1]["sid"] == sid


def test_phase2_port_rejection_reason_is_per_number(w):
    port_id = porting.submit(w.rt, w.owner, w.a, w.client, PORT, bill=BILL)
    w.twilio.port_status, w.twilio.port_reason = "Action Required", "Account number does not match"
    porting.refresh(w.rt, w.a, w.client, port_id)
    assert w.rows("SELECT reason FROM port_requests")[0]["reason"] == "Account number does not match"
    assert w.twilio.get_port_in("KW1")["phone_numbers"][0]["rejection_reason"] == "Account number does not match"


def test_phase2_twilio_find_number_reads_incoming_numbers():
    seen = []

    class Reply:
        status, headers = 200, {}

        def __init__(self, body):
            self.body = body

        def read(self, n=-1):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout=None):
        seen.append(req.full_url)
        return Reply(json.dumps({"incoming_phone_numbers": [{"sid": "PN77", "phone_number": "+15595550123"}]}).encode())
    assert TwilioApi(opener, "AC1", "t").find_number("+15595550123") == "PN77"
    assert "IncomingPhoneNumbers.json?PhoneNumber=%2B15595550123" in seen[0]


# ---------------------------------------------------------------- fallback voicemail ends and reports its recording
def test_phase2_fallback_voicemail_hangs_up_and_reports_recording():
    url = fallback_voice_url(None, recording_url="https://solwise.example/hooks/twilio/status")
    twiml = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["Twiml"][0]
    assert 'recordingStatusCallback="https://solwise.example/hooks/twilio/status"' in twiml
    action = twiml.split('action="')[1].split('"')[0]
    assert action.startswith(TWIMLETS + "/echo?")
    assert "<Hangup/>" in urllib.parse.unquote(action.replace("&amp;", "&"))


def test_phase2_bought_number_fallback_has_the_recording_hook(w):
    [bought] = w.twilio.called("buy_number")
    assert "recordingStatusCallback" in urllib.parse.unquote(bought["voice_fallback_url"])


# ---------------------------------------------------------------- SES bounce found by message id alone
def test_phase2_bounce_found_by_message_id_with_custom_mail_from(w):
    w.ready_email()
    with w.crm.transaction() as conn:
        conv = w.msg.conversation_for(conn, w.a, w.client, w.contact(first_name="Bo", email="bo@customer.example"))
        conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, provider_id, "
                     "status, at) VALUES (?, ?, ?, 'email', 'out', 'ses-1', 'sent', 'now')", (w.a, w.client, conv))
    bounce = {"Type": "Notification", "MessageId": "b1", "TopicArn": "arn:aws:sns:us-west-2:1:solwise-events",
              "Message": json.dumps({"eventType": "Bounce", "mail": {"source": "bounce@mail.valleyplumbing.example",
                                                                     "messageId": "ses-1"},
                                     "bounce": {"bounceType": "Permanent",
                                                "bouncedRecipients": [{"emailAddress": "bo@customer.example"}]}})}
    w.crm.set_agency_messaging(w.a, w.rt.sealer, aws_account="1")   # the SES route needs the agency's own AWS account
    forged = dict(bounce, TopicArn="arn:aws:sns:us-west-2:2:solwise-events")   # 2026-12-08 M2: another agency's account
    email_inbound.handle_event(w.rt, forged)
    assert w.rows("SELECT address FROM undeliverable") == []
    email_inbound.handle_event(w.rt, bounce)
    assert w.rows("SELECT address FROM undeliverable") == [{"address": "bo@customer.example"}]


# ---------------------------------------------------------------- S3 keys unescaped, SES setup object skipped
def test_phase2_s3_keys_unescaped_and_setup_object_skipped():
    body = (b"<ListBucketResult><IsTruncated>false</IsTruncated>"
            b"<Contents><Key>AMAZON_SES_SETUP_NOTIFICATION</Key><LastModified>2026-11-23T10:00:00.000Z</LastModified>"
            b"</Contents><Contents><Key>mail/a&amp;b</Key><LastModified>2026-11-23T10:00:00.000Z</LastModified>"
            b"</Contents></ListBucketResult>")

    class Reply:
        status, headers = 200, {}

        def read(self, n=-1):
            return body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    aws = AwsApi(lambda req, timeout=None: Reply(), "AKIA", "s", now=lambda: dt.datetime(2026, 11, 23, 12))
    assert aws.list_objects("solwise-inbound") == ["mail/a&b"]


# ---------------------------------------------------------------- inbound text price
def test_phase2_inbound_text_price_includes_carrier_fee():
    assert sms.SMS_IN_MICRO == 11_300
