"""Webhook checks (project 2): Twilio signatures, SNS signatures, event store, public routes."""

from __future__ import annotations

import base64
import datetime as dt
import json
import logging

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from flask import Flask

from gambit.crm.store import CrmStore
from gambit.messaging import verify
from gambit.messaging.events import EventStore
from gambit.web.hooks_routes import HookDeps, register_hook_routes

DOC_URL = "https://mycompany.com/myapp.php?foo=1&bar=2"


def test_twilio_signature_documented_examples():
    old = {"CallSid": "CA1234567890ABCDE", "Caller": "+12349013030", "Digits": "1234", "From": "+12349013030",
           "To": "+18005551212"}
    new = {"CallSid": "CA1234567890ABCDE", "Caller": "+14158675310", "Digits": "1234", "From": "+14158675310",
           "To": "+18005551212"}
    assert verify.twilio_ok(DOC_URL, old, "0/KCTR6DLpKmkAf8muzZqo1nDgQ=", "12345")
    assert verify.twilio_ok(DOC_URL, new, "GvWf1cFY/Q7PnoempGyD5oXAezc=", "12345")


def test_altered_field_or_wrong_token_fails():
    form = {"From": "+15595550101", "Body": "hi"}
    good = verify.twilio_signature(DOC_URL, form, "tok")
    assert not verify.twilio_ok(DOC_URL, {**form, "Body": "hello"}, good, "tok")
    assert not verify.twilio_ok(DOC_URL, form, good, "other")
    assert not verify.twilio_ok(DOC_URL, form, "", "tok")


@pytest.fixture(scope="module")
def sns_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sns.amazonaws.com")])
    now = dt.datetime.now(dt.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + dt.timedelta(days=1)).sign(key, hashes.SHA256()))
    return key, cert.public_bytes(serialization.Encoding.PEM)


CERT_URL = "https://sns.us-west-2.amazonaws.com/SimpleNotificationService-abc123.pem"


def signed(message, key, version="2"):
    message = {**message, "SignatureVersion": version, "SigningCertURL": message.get("SigningCertURL", CERT_URL)}
    algorithm = hashes.SHA1() if version == "1" else hashes.SHA256()
    message["Signature"] = base64.b64encode(key.sign(verify.sns_canonical(message), padding.PKCS1v15(), algorithm)).decode()
    return message


NOTE = {"Type": "Notification", "MessageId": "m-1", "TopicArn": "arn:aws:sns:us-west-2:1:solwise-inbound",
        "Message": '{"x": 1}', "Timestamp": "2026-11-22T12:00:00.000Z"}


def test_sns_signature_v1_and_v2(sns_key):
    key, pem = sns_key
    verify._cert_cache.clear()
    for version in ("1", "2"):
        assert verify.sns_ok(signed(NOTE, key, version), lambda url: pem)
    tampered = signed(NOTE, key)
    tampered["Message"] = '{"x": 2}'
    assert not verify.sns_ok(tampered, lambda url: pem)


def test_sns_cert_host_refused(sns_key):
    key, pem = sns_key
    bad = signed({**NOTE, "SigningCertURL": "https://evil.example/SimpleNotificationService-x.pem"}, key)
    assert not verify.sns_ok(bad, lambda url: pem)


def test_duplicate_event_ignored(tmp_path):
    events = EventStore(CrmStore(tmp_path / "crm.db"))
    assert events.record("twilio", "sms:SM1", "sms", {}) is not None
    assert events.record("twilio", "sms:SM1", "sms", {}) is None


@pytest.fixture
def hooks(tmp_path, sns_key):
    _key, pem = sns_key
    handled = []

    def handle(kind, payload):
        handled.append((kind, payload))
        if payload.get("Body") == "boom":
            raise RuntimeError("handler broke")
        return "<Response><Say>hi</Say></Response>" if kind == "voice" else None

    app = Flask(__name__)
    deps = HookDeps(events=EventStore(CrmStore(tmp_path / "crm.db")), public_url="https://solwise.example",
                    token_for=lambda sid: "tok" if sid == "AC1" else None, fetch_cert=lambda url: pem, handle=handle,
                    sns_account_ok=lambda account: account == "1")
    register_hook_routes(app, deps=lambda: deps)
    return app.test_client(), handled


def post_twilio(client, path, form, token="tok"):
    sig = verify.twilio_signature("https://solwise.example" + path, form, token)
    return client.post(path, data=form, headers={"X-Twilio-Signature": sig})


def test_hooks_are_public_signed_and_no_store(hooks):
    client, handled = hooks
    form = {"AccountSid": "AC1", "CallSid": "CA1", "CallStatus": "ringing", "From": "+15595550101"}
    assert client.post("/hooks/twilio/voice", data=form).status_code == 403
    assert post_twilio(client, "/hooks/twilio/voice", {**form, "AccountSid": "AC9"}, "tok").status_code == 403
    response = post_twilio(client, "/hooks/twilio/voice", form)
    assert response.status_code == 200 and b"<Say>hi</Say>" in response.data
    assert response.headers["Cache-Control"] == "no-store"
    assert post_twilio(client, "/hooks/twilio/voice", form).data.endswith(b"<Response/>")   # duplicate: ignored
    assert len(handled) == 1


def test_voice_handler_failure_answers_500_for_fallback(hooks):
    client, _ = hooks
    form = {"AccountSid": "AC1", "CallSid": "CA2", "CallStatus": "ringing", "Body": "boom"}
    assert post_twilio(client, "/hooks/twilio/voice", form).status_code == 500
    sms = {"AccountSid": "AC1", "MessageSid": "SM2", "Body": "boom"}
    assert post_twilio(client, "/hooks/twilio/sms", sms).status_code == 200


def test_sns_route(hooks, sns_key):
    client, handled = hooks
    key, _ = sns_key
    assert client.post("/hooks/ses/inbound", data=json.dumps(NOTE)).status_code == 403
    assert client.post("/hooks/ses/inbound", data=json.dumps(signed({**NOTE, "MessageId": "m-9"}, key))).status_code == 200
    assert handled[-1][0] == "ses_inbound"


def test_body_never_logged_on_refusal(hooks, caplog):
    client, _ = hooks
    caplog.set_level(logging.INFO)
    client.post("/hooks/twilio/sms", data={"AccountSid": "AC1", "From": "+15595550177", "Body": "my secret words"})
    assert "secret words" not in caplog.text and "5550177" not in caplog.text
