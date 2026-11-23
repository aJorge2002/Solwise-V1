"""Twilio and Amazon clients (project 2): request shapes, host limits, SigV4, fakes match the real method names."""

from __future__ import annotations

import base64
import inspect
import io
import json
import urllib.parse
from datetime import datetime

import pytest

from gambit.integrations.http import ProviderError
from gambit.messaging import http
from gambit.messaging.aws import AwsApi
from gambit.messaging.fakes import FakeAws, FakeTwilio
from gambit.messaging.sigv4 import sign
from gambit.messaging.twilio import TwilioApi, fallback_voice_url


class Reply(io.BytesIO):
    status = 200

    def __init__(self, data: bytes, headers=None):
        super().__init__(data)
        self.headers = headers or {"Content-Type": "application/json"}


class Opener:
    def __init__(self, reply: bytes = b"{}"):
        self.reply, self.requests = reply, []

    def __call__(self, req, timeout):
        self.requests.append(req)
        return Reply(self.reply)


def form_of(req):
    return dict(urllib.parse.parse_qsl(req.data.decode()))


def test_refuses_other_hosts_and_http():
    opener = Opener()
    for url in ("http://api.twilio.com/x", "https://evil.example/x", "https://api.twilio.com.evil.example/x"):
        with pytest.raises(ProviderError):
            http.request(opener, "GET", url)
    assert opener.requests == []
    assert http.host_allowed("my-bucket.s3.us-west-2.amazonaws.com")
    assert not http.host_allowed("my-bucket.s3.us-east-1.amazonaws.com")


def test_sigv4_matches_aws_get_vanilla_vector():
    headers = sign("GET", "https://example.amazonaws.com/", region="us-east-1", service="service", body=b"", headers={},
                   key_id="AKIDEXAMPLE", secret="wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY",
                   now=datetime(2015, 8, 30, 12, 36, 0), include_content_sha=False)
    assert headers["Authorization"].endswith(
        "Signature=5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31")
    assert "SignedHeaders=host;x-amz-date" in headers["Authorization"]


def test_twilio_send_sms_shape():
    opener = Opener(b'{"sid": "SM1", "status": "queued"}')
    api = TwilioApi(opener, "AC123", "tok")
    assert api.send_sms(to="+15595550101", body="Hi", messaging_service_sid="MG1", status_url="https://s/hooks")["sid"] == "SM1"
    req = opener.requests[0]
    assert req.get_method() == "POST" and req.full_url == "https://api.twilio.com/2010-04-01/Accounts/AC123/Messages.json"
    assert req.get_header("Authorization") == "Basic " + base64.b64encode(b"AC123:tok").decode()
    assert form_of(req) == {"To": "+15595550101", "Body": "Hi", "MessagingServiceSid": "MG1",
                            "StatusCallback": "https://s/hooks"}


def test_twilio_buy_number_shape_and_fallback():
    opener = Opener(b'{"sid": "PN1"}')
    TwilioApi(opener, "AC1", "t").buy_number("+15595550199", voice_url="v", voice_fallback_url=fallback_voice_url("+15595550000"),
                                              sms_url="s", sms_fallback_url="sf", status_url="st")
    form = form_of(opener.requests[0])
    assert form["PhoneNumber"] == "+15595550199" and form["VoiceMethod"] == "POST"
    assert form["VoiceFallbackUrl"].startswith("https://twimlets.com/forward?PhoneNumber=%2B15595550000")
    assert "Record" in urllib.parse.unquote(fallback_voice_url(None))


def test_twilio_campaign_and_brand_shapes():
    opener = Opener(b'{"sid": "X"}')
    api = TwilioApi(opener, "AC1", "t")
    api.create_brand("BU1", "BU2", sole_proprietor=True)
    api.create_campaign("MG1", "BN1", description="d", message_flow="f", samples=["a", "b"], use_case="CUSTOMER_CARE")
    brand, campaign = opener.requests
    assert brand.full_url == "https://messaging.twilio.com/v1/a2p/BrandRegistrations"
    assert form_of(brand)["BrandType"] == "SOLE_PROPRIETOR"
    assert campaign.full_url == "https://messaging.twilio.com/v1/Services/MG1/Compliance/Usa2p"
    assert urllib.parse.parse_qs(campaign.data.decode())["MessageSamples"] == ["a", "b"]


def test_aws_send_raw_is_signed_json():
    opener = Opener(b'{"MessageId": "m-1"}')
    api = AwsApi(opener, "AKID", "secret", now=lambda: datetime(2026, 11, 22, 12, 0, 0))
    assert api.send_raw(from_="a@x.com", to="b@y.com", raw=b"Subject: hi\r\n\r\nbody") == "m-1"
    req = opener.requests[0]
    assert req.full_url == "https://email.us-west-2.amazonaws.com/v2/email/outbound-emails"
    assert req.get_header("Authorization").startswith("AWS4-HMAC-SHA256 Credential=AKID/20261122/us-west-2/ses/aws4_request")
    body = json.loads(req.data)
    assert body["Destination"] == {"ToAddresses": ["b@y.com"]} and base64.b64decode(body["Content"]["Raw"]["Data"])
    assert body["ConfigurationSetName"] == "solwise"   # bounces and complaints go to the solwise-events topic


def test_aws_get_object_uses_bucket_host():
    opener = Opener(b"raw email")
    assert AwsApi(opener, "K", "S").get_object("solwise-inbound", "mail/abc") == b"raw email"
    assert opener.requests[0].full_url == "https://solwise-inbound.s3.us-west-2.amazonaws.com/mail/abc"


def test_error_text_never_echoes_reply():
    import urllib.error

    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "secret-token-xyz in reply", {}, io.BytesIO(b"secret-token-xyz"))
    with pytest.raises(ProviderError) as err:
        TwilioApi(opener, "AC1", "secret-token-xyz").get_message("SM1")
    assert "secret" not in str(err.value) and err.value.code == "auth"


@pytest.mark.parametrize("real, fake", [(TwilioApi, FakeTwilio), (AwsApi, FakeAws)])
def test_fake_matches_real_method_names(real, fake):
    public = {n for n, _ in inspect.getmembers(real, inspect.isfunction) if not n.startswith("_")}
    assert public <= set(dir(fake))


def test_fake_fail_next():
    f = FakeTwilio()
    f.fail_next("rate")
    with pytest.raises(ProviderError):
        f.send_sms(to="+1", body="x", messaging_service_sid="MG", status_url="u")
    assert f.send_sms(to="+1", body="x", messaging_service_sid="MG", status_url="u")["status"] == "queued"


def test_twilio_port_in_document_upload_is_multipart_to_the_upload_host():
    opener = Opener(b'{"sid": "RD1"}')
    api = TwilioApi(opener, "AC1", "tok")
    assert api.upload_document(name="bill.pdf", content=b"%PDF-1.4 x") == "RD1"
    req = opener.requests[0]
    assert req.full_url == "https://numbers-upload.twilio.com/v1/Documents" and req.get_method() == "POST"
    assert req.get_header("Content-type").startswith("multipart/form-data; boundary=")
    assert b'name="document_type"' in req.data and b"utility_bill" in req.data and b"%PDF-1.4 x" in req.data
    assert req.get_header("Authorization").startswith("Basic ")


def test_twilio_port_in_shape():
    opener = Opener(b'{"port_in_request_sid": "KW1"}')
    TwilioApi(opener, "AC1", "tok").create_port_in(phone_numbers=[{"phone_number": "+15595554444", "pin": "1"}])
    req = opener.requests[0]
    assert req.full_url == "https://numbers.twilio.com/v1/Porting/PortIn"
    assert json.loads(req.data)["phone_numbers"][0]["phone_number"] == "+15595554444"
    assert req.get_header("Content-type") == "application/json"
