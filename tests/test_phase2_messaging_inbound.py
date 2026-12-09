"""Phase 2 messaging fixes (2026-11-23): STOP cannot be undone by "unknown", back-fill reads only recent mail and
skips a bad object, Twilio lists follow their pages, SNS certificates come from one exact address (failures cached),
and unmatched emails can be opened and assigned (SPF and DKIM both failed: never matched by itself)."""

from __future__ import annotations

import base64
import datetime as dt
import json
import logging
from email.message import EmailMessage

import pytest
from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from messaging_support import World

from gambit.crm.service import Invalid
from gambit.integrations.http import ProviderError
from gambit.messaging import email_inbound, sms, verify
from gambit.messaging.aws import AwsApi
from gambit.messaging.config import MessagingConfig
from gambit.messaging.runtime import MessagingRuntime
from gambit.messaging.twilio import TwilioApi

BUCKET = "solwise-inbound"
NUMBER = "+15595550000"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.solwise.example", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg, world.aws, world.twilio = world.rt.msg, world.rt.fake_aws, world.rt.fake_twilio
    world.crm.set_agency_messaging(world.a, world.rt.sealer, bucket=BUCKET, aws_account="1")
    world.ready_sms()
    world.bo = world.contact(first_name="Bo", email="bo@customer.example", phone="559-555-0101")
    return world


# ---------------------------------------------------------------- 2. STOP holds until START or a recorded opt-in
def text_in(w, body, sid):
    sms.handle_inbound(w.rt, {"AccountSid": w.twilio.sid, "MessageSid": sid, "From": "+15595550101", "To": NUMBER,
                              "Body": body})


def test_phase2_unknown_after_stop_never_allows_texts(w):
    text_in(w, "STOP", "SM1")
    with w.crm.transaction() as conn:   # a row stored before 2026-11-23, when members could still set "unknown" after STOP
        w.crm._write_consent(conn, "b", "manual", w.a, w.client, w.bo, "sms", "unknown", "manual", "")
    with pytest.raises(Invalid) as err:
        w.msg.queue(w.owner, w.a, w.client, w.bo, channel="sms", body="Hi again")
    assert "opted out" in str(err.value)
    assert w.msg.reply_options(w.owner, w.a, w.client, w.bo)["sms"] == "opted out"


def test_phase2_start_after_stop_allows_texts_again(w):
    text_in(w, "STOP", "SM1")
    with w.crm.transaction() as conn:   # a row stored before 2026-11-23, when members could still set "unknown" after STOP
        w.crm._write_consent(conn, "b", "manual", w.a, w.client, w.bo, "sms", "unknown", "manual", "")
    text_in(w, "START", "SM2")
    assert w.msg.queue(w.owner, w.a, w.client, w.bo, channel="sms", body="Welcome back")


# ---------------------------------------------------------------- 4. Twilio lists follow pages; S3 reads recent mail
class Reply:
    def __init__(self, body: bytes) -> None:
        self.body, self.status, self.headers = body, 200, {}

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_phase2_twilio_list_follows_next_page(monkeypatch):
    seen = []

    def opener(req, timeout=None):
        seen.append(req.full_url)
        page = len(seen)
        nxt = f"/2010-04-01/Accounts/AC1/Messages.json?Page={page}&PageToken=PA{page}" if page < 3 else None
        return Reply(json.dumps({"messages": [{"sid": f"SM{page}"}], "next_page_uri": nxt}).encode())
    got = TwilioApi(opener, "AC1", "tok").list_messages(since=dt.datetime(2026, 11, 22))
    assert [m["sid"] for m in got] == ["SM1", "SM2", "SM3"]
    assert seen[1].startswith("https://api.twilio.com/2010-04-01/Accounts/AC1/Messages.json?Page=1")


def test_phase2_twilio_list_stops_at_the_page_cap():
    calls = []

    def opener(req, timeout=None):
        calls.append(1)
        return Reply(json.dumps({"calls": [{"sid": "CA"}], "next_page_uri": "/2010-04-01/Accounts/AC1/Calls.json?Page=9"})
                     .encode())
    TwilioApi(opener, "AC1", "tok").list_calls(since=dt.datetime(2026, 11, 22))
    assert len(calls) == TwilioApi.MAX_PAGES


def test_phase2_s3_list_reads_pages_and_keeps_recent():
    pages = [b"<ListBucketResult><IsTruncated>true</IsTruncated><NextContinuationToken>t1</NextContinuationToken>"
             b"<Contents><Key>old</Key><LastModified>2026-11-01T10:00:00.000Z</LastModified></Contents>"
             b"<Contents><Key>new1</Key><LastModified>2026-11-23T10:00:00.000Z</LastModified></Contents>"
             b"</ListBucketResult>",
             b"<ListBucketResult><IsTruncated>false</IsTruncated>"
             b"<Contents><Key>new2</Key><LastModified>2026-11-23T11:00:00.000Z</LastModified></Contents>"
             b"</ListBucketResult>"]
    urls = []

    def opener(req, timeout=None):
        urls.append(req.full_url)
        return Reply(pages[len(urls) - 1])
    aws = AwsApi(opener, "AKIA", "secret", now=lambda: dt.datetime(2026, 11, 23, 12))
    assert aws.list_recent(BUCKET, since=dt.datetime(2026, 11, 22, 12)) == ["new1", "new2"]
    assert "continuation-token=t1" in urls[1]


def stored(w, key, sender="bo@customer.example", to="hello@valleyplumbing.example", auth=None):
    mail = EmailMessage()
    if auth:
        mail["Authentication-Results"] = auth
    mail["From"], mail["To"], mail["Subject"] = sender, to, "Question"
    mail.set_content("Can you come Tuesday?")
    w.aws.objects[(BUCKET, key)] = mail.as_bytes()


def test_phase2_backfill_skips_old_and_bad_objects(w, monkeypatch, caplog):
    stored(w, "mail/old")
    stored(w, "mail/bad")
    stored(w, "mail/good")
    w.aws.modified[(BUCKET, "mail/old")] = dt.datetime(2026, 11, 1)
    real = w.aws.get_object

    def get_object(bucket, key):
        if key == "mail/bad":
            raise ProviderError("malformed")
        return real(bucket, key)
    monkeypatch.setattr(w.aws, "get_object", get_object)
    with caplog.at_level(logging.WARNING):
        email_inbound.backfill_email(w.msg, w.a, w.rt.providers(w.a))
    assert [r["provider_id"] for r in w.rows("SELECT provider_id FROM messages WHERE direction = 'in'")] == ["s3:mail/good"]
    assert any("malformed" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
    assert "bo@customer.example" not in caplog.text


# ---------------------------------------------------------------- 5. SNS certificate address and failure cache
@pytest.fixture(scope="module")
def sns_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sns.amazonaws.com")])
    now = dt.datetime.now(dt.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + dt.timedelta(days=1)).sign(key, hashes.SHA256()))
    return key, cert.public_bytes(serialization.Encoding.PEM)


NOTE = {"Type": "Notification", "MessageId": "m-1", "TopicArn": "arn:aws:sns:us-west-2:1:solwise-inbound",
        "Message": '{"x": 1}', "Timestamp": "2026-11-22T12:00:00.000Z", "SignatureVersion": "2"}


def signed(key, url):
    message = {**NOTE, "SigningCertURL": url}
    message["Signature"] = base64.b64encode(key.sign(verify.sns_canonical(message), padding.PKCS1v15(),
                                                     hashes.SHA256())).decode()
    return message


@pytest.mark.parametrize("url", [
    "https://sns.us-east-1.amazonaws.com/SimpleNotificationService-0123abcd.pem",
    "https://sns.us-west-2.amazonaws.com/SimpleNotificationService-not.hex.pem",
    "https://sns.us-west-2.amazonaws.com/SimpleNotificationService-XYZ123.pem",
    "https://sns.us-west-2.amazonaws.com/x/SimpleNotificationService-0123abcd.pem",
])
def test_phase2_sns_cert_address_must_be_exact(sns_key, url):
    key, pem = sns_key
    fetched = []
    assert not verify.sns_ok(signed(key, url), lambda u: fetched.append(u) or pem)
    assert fetched == []


def test_phase2_sns_cert_failure_is_cached_briefly(sns_key, monkeypatch):
    key, pem = sns_key
    verify._cert_cache.clear()
    url = "https://sns.us-west-2.amazonaws.com/SimpleNotificationService-00ff11ee.pem"
    clock = [1000.0]
    monkeypatch.setattr(verify, "_clock", lambda: clock[0])
    tries = []

    def broken(u):
        tries.append(u)
        raise ProviderError("network")
    assert not verify.sns_ok(signed(key, url), broken)
    assert not verify.sns_ok(signed(key, url), broken)
    assert len(tries) == 1
    clock[0] += verify.FAILURE_TTL + 1
    assert verify.sns_ok(signed(key, url), lambda u: tries.append(u) or pem)
    assert verify.sns_ok(signed(key, url), lambda u: tries.append(u) or pem)
    assert len(tries) == 2


# ---------------------------------------------------------------- 9. SPF and DKIM both failed: not matched
def notification(key, spf="PASS", dkim="PASS"):
    return {"Type": "Notification", "MessageId": "sns-" + key, "TopicArn": "arn:aws:sns:us-west-2:1:solwise-inbound",
            "Message": json.dumps({"notificationType": "Received",
                                   "receipt": {"spfVerdict": {"status": spf}, "dkimVerdict": {"status": dkim},
                                               "action": {"type": "S3", "bucketName": BUCKET, "objectKey": key}},
                                   "mail": {"source": "bo@customer.example"}})}


def test_phase2_failed_spf_and_dkim_is_not_matched(w):
    stored(w, "mail/1")
    email_inbound.handle_notification(w.rt, notification("mail/1", spf="FAIL", dkim="FAIL"))
    assert w.rows("SELECT id FROM messages WHERE direction = 'in'") == []
    assert [r["s3_key"] for r in w.rows("SELECT s3_key FROM unmatched_email")] == ["mail/1"]


def test_phase2_one_passing_verdict_still_matches(w):
    stored(w, "mail/2")
    email_inbound.handle_notification(w.rt, notification("mail/2", spf="FAIL", dkim="PASS"))
    assert [r["provider_id"] for r in w.rows("SELECT provider_id FROM messages WHERE direction = 'in'")] == ["s3:mail/2"]


def test_phase2_backfill_reads_amazon_verdicts_from_headers(w):
    stored(w, "mail/3", auth="amazonses.com; spf=fail (spfCheck: domain does not designate) smtp.mailfrom=x; "
                             "dkim=fail header.i=@customer.example")
    email_inbound.backfill_email(w.msg, w.a, w.rt.providers(w.a))
    assert w.rows("SELECT id FROM messages WHERE direction = 'in'") == []
    assert [r["s3_key"] for r in w.rows("SELECT s3_key FROM unmatched_email")] == ["mail/3"]


def test_phase2_unmatched_email_opened_and_assigned(w):
    stored(w, "mail/4", sender="stranger@x.example")
    email_inbound.handle_notification(w.rt, notification("mail/4"))
    [row] = w.rows("SELECT id FROM unmatched_email")
    opened = email_inbound.read_unmatched(w.rt, w.owner, w.a, row["id"])
    assert opened["sender"] == "stranger@x.example" and "Tuesday" in opened["body"]
    email_inbound.assign_unmatched(w.rt, w.owner, w.a, row["id"], w.client, "bo@customer.example")
    assert w.rows("SELECT id FROM unmatched_email") == []
    [msg] = w.rows("SELECT provider_id, body FROM messages WHERE direction = 'in'")
    assert msg["provider_id"] == "s3:mail/4" and "Tuesday" in msg["body"]


def test_phase2_unmatched_email_owner_admin_and_own_agency_only(w):
    from gambit.crm.service import Forbidden, NotFound
    stored(w, "mail/5", sender="stranger@x.example")
    email_inbound.handle_notification(w.rt, notification("mail/5"))
    [row] = w.rows("SELECT id FROM unmatched_email")
    with pytest.raises((Forbidden, NotFound)):
        email_inbound.read_unmatched(w.rt, w.staff(), w.a, row["id"])
    with pytest.raises((Forbidden, NotFound)):
        email_inbound.read_unmatched(w.rt, w.owner_b, w.b, row["id"])
    with pytest.raises(Invalid):
        email_inbound.assign_unmatched(w.rt, w.owner, w.a, row["id"], w.client, "nobody@nowhere.example")



# ---------------------------------------------------------------- 2026-12-08 security review M1 and M2
def notification_with(key, **verdicts):
    message = notification(key)
    body = json.loads(message["Message"])
    body["receipt"].update({k: {"status": v} for k, v in verdicts.items()})
    message["Message"] = json.dumps(body)
    return message


@pytest.mark.parametrize("verdicts, matched", [
    ({"spfVerdict": "PASS", "dkimVerdict": "GRAY", "dmarcVerdict": "GRAY"}, False),   # forged From, attacker's SPF
    ({"spfVerdict": "PASS", "dkimVerdict": "PASS", "dmarcVerdict": "FAIL"}, False),   # DMARC says forged
    ({"spfVerdict": "FAIL", "dkimVerdict": "FAIL", "dmarcVerdict": "PASS"}, True),    # DMARC pass wins
    ({"spfVerdict": "PASS", "dkimVerdict": "PASS", "dmarcVerdict": "GRAY"}, True),    # no DMARC policy, DKIM passes
])
def test_m1_only_an_authenticated_sender_is_matched(w, verdicts, matched):
    stored(w, "mail/m1")
    email_inbound.handle_notification(w.rt, notification_with("mail/m1", **verdicts))
    rows = w.rows("SELECT id FROM messages WHERE direction = 'in'")
    assert bool(rows) is matched


def test_m2_a_notification_from_another_agencys_account_is_refused(w):
    stored(w, "mail/m2")
    message = notification("mail/m2")
    message["TopicArn"] = "arn:aws:sns:us-west-2:999999999999:solwise-inbound"   # a valid topic, but not this agency's
    email_inbound.handle_notification(w.rt, message)
    assert w.rows("SELECT id FROM messages WHERE direction = 'in'") == []
