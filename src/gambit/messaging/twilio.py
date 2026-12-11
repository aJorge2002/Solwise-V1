"""Twilio REST, as thin methods over ``messaging.http.request`` (basic auth, form encoded, JSON replies).

Request shapes follow Twilio's public REST API (2010-04-01 core, Messaging v1, Trust Hub v1, Numbers v1). The A2P and
porting shapes are the ones most likely to need adjusting at the first live test; each is one method here."""

from __future__ import annotations

import base64
import json
import re
import secrets
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode
from xml.sax.saxutils import quoteattr

from gambit.messaging.http import Opener, request

CORE = "https://api.twilio.com/2010-04-01"
MESSAGING = "https://messaging.twilio.com/v1"
TRUSTHUB = "https://trusthub.twilio.com/v1"
NUMBERS = "https://numbers.twilio.com/v1"
NUMBERS_UPLOAD = "https://numbers-upload.twilio.com/v1"
# Where Twilio redirects media and recording downloads (its CDN or Amazon S3); followed once, without credentials.
MEDIA_HOSTS = re.compile(r"^([a-z0-9-]+\.)*(twiliocdn\.com|twilio\.com|amazonaws\.com)$")
SECONDARY_PROFILE_POLICY = "RNdfbf3fae0e1107f8aded0e7cead80bf5"   # ISV secondary customer profile
A2P_PROFILE_POLICY = "RNb0d4771c2c98518d916a3d4cd70a8f8b"         # A2P messaging profile trust product
STARTER_PROFILE_POLICY = "RN806dd6cd175f314e1f96a9727ee271f4"     # sole proprietor starter customer profile
SOLE_PROP_TRUST_POLICY = "RN670d5d2e282a6130ae063b234b6019c8"     # sole proprietor A2P trust bundle
TWIMLETS = "https://twimlets.com"
HANGUP_URL = f"{TWIMLETS}/echo?{urlencode({'Twiml': '<Response><Hangup/></Response>'})}"


def fallback_voice_url(retell_number: str | None, recording_url: str = "") -> str:
    """What Twilio runs when Solwise does not answer a call: forward to the Retell number, else take a voicemail. The
    voicemail's ``action`` hangs up (without it Twilio fetches the same document again and the message loops), and
    its recording is reported to ``recording_url`` (Solwise's status hook) when given."""
    if retell_number:
        return f"{TWIMLETS}/forward?{urlencode({'PhoneNumber': retell_number})}"
    callback = f" recordingStatusCallback={quoteattr(recording_url)}" if recording_url else ""
    twiml = ("<Response><Say>Sorry we missed your call. Please leave a message after the tone.</Say>"
             f"<Record maxLength=\"120\" playBeep=\"true\" action={quoteattr(HANGUP_URL)}{callback}/></Response>")
    return f"{TWIMLETS}/echo?{urlencode({'Twiml': twiml})}"


FALLBACK_SMS_URL = f"{TWIMLETS}/echo?{urlencode({'Twiml': '<Response/>'})}"


class TwilioApi:
    MAX_PAGES = 10   # 1,000 a page: up to 10,000 texts or calls a day per client before back-fill stops reading

    def __init__(self, opener: Opener, account_sid: str, auth_token: str) -> None:
        self._open, self.sid, self._token = opener, account_sid, auth_token

    # ------------------------------------------------------------------ plumbing
    def _call(self, method: str, url: str, form: dict[str, Any] | None = None) -> dict[str, Any]:
        auth = base64.b64encode(f"{self.sid}:{self._token}".encode()).decode()
        _status, _headers, body = request(self._open, method, url, form=form,
                                          headers={"Authorization": f"Basic {auth}", "Accept": "application/json"})
        return json.loads(body.decode("utf-8")) if body.strip() else {}

    def _send(self, method: str, url: str, body: bytes, content_type: str) -> dict[str, Any]:
        auth = base64.b64encode(f"{self.sid}:{self._token}".encode()).decode()
        _status, _headers, reply = request(self._open, method, url, body=body,
                                           headers={"Authorization": f"Basic {auth}", "Accept": "application/json",
                                                    "Content-Type": content_type})
        return json.loads(reply.decode("utf-8")) if reply.strip() else {}

    def _acct(self, path: str) -> str:
        return f"{CORE}/Accounts/{self.sid}/{path}"

    # ------------------------------------------------------------------ accounts and numbers
    def create_subaccount(self, name: str) -> dict[str, Any]:
        return self._call("POST", f"{CORE}/Accounts.json", {"FriendlyName": name})

    def search_numbers(self, area_code: str, limit: int = 10) -> list[dict[str, Any]]:
        q = urlencode({"AreaCode": area_code, "SmsEnabled": "true", "VoiceEnabled": "true", "PageSize": limit})
        return self._call("GET", self._acct(f"AvailablePhoneNumbers/US/Local.json?{q}")).get("available_phone_numbers", [])

    def buy_number(self, number: str, *, voice_url: str, voice_fallback_url: str, sms_url: str, sms_fallback_url: str,
                   status_url: str) -> dict[str, Any]:
        return self._call("POST", self._acct("IncomingPhoneNumbers.json"), {
            "PhoneNumber": number, "VoiceUrl": voice_url, "VoiceFallbackUrl": voice_fallback_url, "VoiceMethod": "POST",
            "SmsUrl": sms_url, "SmsFallbackUrl": sms_fallback_url, "SmsMethod": "POST", "StatusCallback": status_url})

    def update_number(self, sid: str, **urls: str) -> dict[str, Any]:
        names = {"voice_url": "VoiceUrl", "voice_fallback_url": "VoiceFallbackUrl", "sms_url": "SmsUrl",
                 "sms_fallback_url": "SmsFallbackUrl", "status_url": "StatusCallback"}
        return self._call("POST", self._acct(f"IncomingPhoneNumbers/{sid}.json"), {names[k]: v for k, v in urls.items()})

    def find_number(self, number: str) -> str:
        """The IncomingPhoneNumber SID (PN...) of a number on this account, or "" (a port-in's own SID is PU...)."""
        q = urlencode({"PhoneNumber": number})
        found = self._call("GET", self._acct(f"IncomingPhoneNumbers.json?{q}")).get("incoming_phone_numbers") or []
        return str(found[0].get("sid", "")) if found and isinstance(found[0], dict) else ""

    def release_number(self, sid: str) -> None:
        self._call("DELETE", self._acct(f"IncomingPhoneNumbers/{sid}.json"))

    # ------------------------------------------------------------------ messages and calls
    def send_sms(self, *, to: str, body: str, messaging_service_sid: str, status_url: str) -> dict[str, Any]:
        return self._call("POST", self._acct("Messages.json"), {"To": to, "Body": body,
                                                                 "MessagingServiceSid": messaging_service_sid,
                                                                 "StatusCallback": status_url})

    def send_alert(self, *, to: str, from_: str, body: str) -> dict[str, Any]:
        """A text to the agency's own team (2026-12-11): from one of its numbers, not a client's messaging service."""
        return self._call("POST", self._acct("Messages.json"), {"To": to, "From": from_, "Body": body})

    def _pages(self, url: str, key: str) -> list[dict[str, Any]]:
        """Every page of a list (phase 2), following Twilio's ``next_page_uri`` (a path on api.twilio.com), at most
        ``MAX_PAGES`` pages so one busy account cannot hold the worker."""
        found: list[dict[str, Any]] = []
        for _ in range(self.MAX_PAGES):
            reply = self._call("GET", url)
            found.extend(reply.get(key, []) or [])
            following = str(reply.get("next_page_uri") or "")
            if not following.startswith("/2010-04-01/"):
                break
            url = CORE.removesuffix("/2010-04-01") + following
        return found

    def list_messages(self, *, since: datetime) -> list[dict[str, Any]]:
        q = urlencode({"DateSent>": since.strftime("%Y-%m-%d"), "PageSize": 1000})
        return self._pages(self._acct(f"Messages.json?{q}"), "messages")

    def list_calls(self, *, since: datetime) -> list[dict[str, Any]]:
        q = urlencode({"StartTime>": since.strftime("%Y-%m-%d"), "PageSize": 1000})
        return self._pages(self._acct(f"Calls.json?{q}"), "calls")

    def get_message(self, sid: str) -> dict[str, Any]:
        return self._call("GET", self._acct(f"Messages/{sid}.json"))

    def get_call(self, sid: str) -> dict[str, Any]:
        return self._call("GET", self._acct(f"Calls/{sid}.json"))

    def delete_message(self, sid: str) -> None:
        self._call("DELETE", self._acct(f"Messages/{sid}.json"))

    def delete_call(self, sid: str) -> None:
        self._call("DELETE", self._acct(f"Calls/{sid}.json"))

    def delete_recording(self, sid: str) -> None:
        self._call("DELETE", self._acct(f"Recordings/{sid}.json"))

    def fetch_recording(self, sid: str) -> bytes:
        auth = base64.b64encode(f"{self.sid}:{self._token}".encode()).decode()
        return request(self._open, "GET", self._acct(f"Recordings/{sid}.mp3"), headers={"Authorization": f"Basic {auth}"},
                       limit=25 * 1024 * 1024, follow_to=MEDIA_HOSTS)[2]

    def fetch_media(self, url: str) -> tuple[str, bytes]:
        auth = base64.b64encode(f"{self.sid}:{self._token}".encode()).decode()
        _s, headers, body = request(self._open, "GET", url, headers={"Authorization": f"Basic {auth}"}, limit=5 * 1024 * 1024,
                                  follow_to=MEDIA_HOSTS)
        return headers.get("content-type", "application/octet-stream"), body

    def place_test_call(self, *, to: str, from_: str, twiml: str) -> dict[str, Any]:
        return self._call("POST", self._acct("Calls.json"), {"To": to, "From": from_, "Twiml": twiml})

    # ------------------------------------------------------------------ messaging service and A2P
    def create_messaging_service(self, name: str, inbound_url: str, status_url: str) -> dict[str, Any]:
        return self._call("POST", f"{MESSAGING}/Services", {"FriendlyName": name, "InboundRequestUrl": inbound_url,
                                                             "StatusCallback": status_url, "UseInboundWebhookOnNumber": "true"})

    def add_number_to_service(self, service_sid: str, number_sid: str) -> dict[str, Any]:
        return self._call("POST", f"{MESSAGING}/Services/{service_sid}/PhoneNumbers", {"PhoneNumberSid": number_sid})

    def create_customer_profile(self, name: str, email: str, *,
                                policy_sid: str = SECONDARY_PROFILE_POLICY) -> dict[str, Any]:
        return self._call("POST", f"{TRUSTHUB}/CustomerProfiles", {"FriendlyName": name, "Email": email,
                                                                   "PolicySid": policy_sid})

    def create_trust_product(self, name: str, email: str, *, policy_sid: str = A2P_PROFILE_POLICY) -> dict[str, Any]:
        return self._call("POST", f"{TRUSTHUB}/TrustProducts", {"FriendlyName": name, "Email": email,
                                                                "PolicySid": policy_sid})

    def create_supporting_document(self, name: str, kind: str, attributes: dict[str, Any]) -> dict[str, Any]:
        """A Trust Hub supporting document, e.g. ``customer_profile_address`` with {"address_sids": "AD..."}."""
        return self._call("POST", f"{TRUSTHUB}/SupportingDocuments", {"FriendlyName": name, "Type": kind,
                                                                      "Attributes": json.dumps(attributes)})

    def create_evaluation(self, bundle_sid: str, policy_sid: str, *, trust_product: bool = False) -> dict[str, Any]:
        """Twilio checks the bundle against its policy; done before asking for review."""
        kind = "TrustProducts" if trust_product else "CustomerProfiles"
        return self._call("POST", f"{TRUSTHUB}/{kind}/{bundle_sid}/Evaluations", {"PolicySid": policy_sid})

    def create_end_user(self, kind: str, name: str, attributes: dict[str, Any]) -> dict[str, Any]:
        return self._call("POST", f"{TRUSTHUB}/EndUsers", {"Type": kind, "FriendlyName": name,
                                                           "Attributes": json.dumps(attributes)})

    def create_address(self, *, name: str, street: str, city: str, region: str, postal_code: str) -> dict[str, Any]:
        return self._call("POST", self._acct("Addresses.json"), {"CustomerName": name, "Street": street, "City": city,
                                                                  "Region": region, "PostalCode": postal_code,
                                                                  "IsoCountry": "US"})

    def attach(self, bundle_sid: str, object_sid: str, *, trust_product: bool = False) -> dict[str, Any]:
        kind = "TrustProducts" if trust_product else "CustomerProfiles"
        return self._call("POST", f"{TRUSTHUB}/{kind}/{bundle_sid}/EntityAssignments", {"ObjectSid": object_sid})

    def submit_bundle(self, bundle_sid: str, *, trust_product: bool = False) -> dict[str, Any]:
        kind = "TrustProducts" if trust_product else "CustomerProfiles"
        return self._call("POST", f"{TRUSTHUB}/{kind}/{bundle_sid}", {"Status": "pending-review"})

    def create_brand(self, profile_sid: str, a2p_profile_sid: str, *, sole_proprietor: bool) -> dict[str, Any]:
        form = {"CustomerProfileBundleSid": profile_sid, "A2PProfileBundleSid": a2p_profile_sid}
        if sole_proprietor:
            form["BrandType"] = "SOLE_PROPRIETOR"
        return self._call("POST", f"{MESSAGING}/a2p/BrandRegistrations", form)

    def get_brand(self, sid: str) -> dict[str, Any]:
        return self._call("GET", f"{MESSAGING}/a2p/BrandRegistrations/{sid}")

    def resend_sole_prop_code(self, brand_sid: str) -> dict[str, Any]:
        return self._call("POST", f"{MESSAGING}/a2p/BrandRegistrations/{brand_sid}/SmsOtp")

    def create_campaign(self, service_sid: str, brand_sid: str, *, description: str, message_flow: str,
                        samples: list[str], use_case: str) -> dict[str, Any]:
        return self._call("POST", f"{MESSAGING}/Services/{service_sid}/Compliance/Usa2p", {
            "BrandRegistrationSid": brand_sid, "Description": description, "MessageFlow": message_flow,
            "MessageSamples": samples, "UsAppToPersonUsecase": use_case, "HasEmbeddedLinks": "false",
            "HasEmbeddedPhone": "false"})

    def get_campaign(self, service_sid: str, sid: str) -> dict[str, Any]:
        return self._call("GET", f"{MESSAGING}/Services/{service_sid}/Compliance/Usa2p/{sid}")

    # ------------------------------------------------------------------ porting
    def upload_document(self, *, name: str, content: bytes, document_type: str = "utility_bill") -> str:
        """A copy of a recent bill for a port-in (multipart upload); returns the document SID."""
        boundary = "solwise-" + secrets.token_hex(12)
        crlf = chr(13) + chr(10)
        head = "".join(f"--{boundary}{crlf}Content-Disposition: form-data; name=\"{k}\"{crlf}{crlf}{v}{crlf}"
                       for k, v in (("document_type", document_type), ("friendly_name", name)))
        head += (f"--{boundary}{crlf}Content-Disposition: form-data; name=\"File\"; filename=\"{name}\"{crlf}"
                 f"Content-Type: application/pdf{crlf}{crlf}")
        body = head.encode() + content + f"{crlf}--{boundary}--{crlf}".encode()
        return str(self._send("POST", f"{NUMBERS_UPLOAD}/Documents", body,
                              f"multipart/form-data; boundary={boundary}").get("sid", ""))

    def create_port_in(self, **fields: Any) -> dict[str, Any]:
        return self._send("POST", f"{NUMBERS}/Porting/PortIn", json.dumps(fields).encode(), "application/json")

    def get_port_in(self, sid: str) -> dict[str, Any]:
        return self._call("GET", f"{NUMBERS}/Porting/PortIn/{quote(sid)}")
