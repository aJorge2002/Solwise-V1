"""Fake Twilio and Amazon for demo mode and tests: same method names as the real clients, in memory, no network.

Every call is recorded in ``.calls`` as (method, kwargs). ``fail_next(code)`` makes the next call raise
``ProviderError(code)``. Helpers add inbound texts, calls and stored emails for the webhook and back-fill tests."""

from __future__ import annotations

import itertools
from datetime import datetime
from typing import Any

from gambit.integrations.http import ProviderError

_ids = itertools.count(1)


def _sid(prefix: str) -> str:
    return f"{prefix}{next(_ids):032x}"[:34]


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._fail: list[str] = []

    def fail_next(self, code: str = "network") -> None:
        self._fail.append(code)

    def _rec(self, _method: str, /, **kwargs: Any) -> None:
        self.calls.append((_method, kwargs))
        if self._fail:
            raise ProviderError(self._fail.pop(0))

    def called(self, name: str) -> list[dict[str, Any]]:
        return [k for n, k in self.calls if n == name]


class FakePush(_Recorder):
    """ntfy.sh in tests and demo mode: records each push, sends nothing."""

    def send_push(self, *, topic: str, title: str, body: str, link: str = "") -> dict[str, Any]:
        self._rec("send_push", topic=topic, title=title, body=body, link=link)
        return {"id": _sid("NT"), "event": "message"}


class FakeTwilio(_Recorder):
    def __init__(self, account_sid: str = "ACfake", auth_token: str = "fake-token") -> None:
        super().__init__()
        self.sid, self.token = account_sid, auth_token
        self.messages: dict[str, dict[str, Any]] = {}
        self.call_log: dict[str, dict[str, Any]] = {}
        self.brand_status, self.campaign_status = "PENDING", "PENDING"
        self.brand_errors: list[dict[str, Any]] = [{"code": 30794, "description": "Business name does not match EIN record"}]
        self.campaign_errors: list[dict[str, Any]] = []

    # numbers and accounts
    def create_subaccount(self, name: str) -> dict[str, Any]:
        self._rec("create_subaccount", name=name)
        return {"sid": _sid("AC"), "auth_token": "sub-" + _sid("tk")}

    def search_numbers(self, area_code: str, limit: int = 10) -> list[dict[str, Any]]:
        self._rec("search_numbers", area_code=area_code, limit=limit)
        return [{"phone_number": f"+1{area_code}555{i:04d}", "locality": "Fresno", "region": "CA"} for i in range(1, 4)]

    def buy_number(self, number: str, **urls: str) -> dict[str, Any]:
        self._rec("buy_number", number=number, **urls)
        return {"sid": _sid("PN"), "phone_number": number}

    def update_number(self, sid: str, **urls: str) -> dict[str, Any]:
        self._rec("update_number", sid=sid, **urls)
        return {"sid": sid}

    def release_number(self, sid: str) -> None:
        self._rec("release_number", sid=sid)

    def find_number(self, number: str) -> str:
        self._rec("find_number", number=number)
        return "PNported"

    # messages and calls
    def send_sms(self, *, to: str, body: str, messaging_service_sid: str, status_url: str) -> dict[str, Any]:
        self._rec("send_sms", to=to, body=body, messaging_service_sid=messaging_service_sid, status_url=status_url)
        sid = _sid("SM")
        self.messages[sid] = {"sid": sid, "to": to, "body": body, "direction": "outbound-api", "status": "queued",
                              "price": None}
        return {"sid": sid, "status": "queued"}

    def send_alert(self, *, to: str, from_: str, body: str) -> dict[str, Any]:
        self._rec("send_alert", to=to, from_=from_, body=body)
        sid = _sid("SM")
        self.messages[sid] = {"sid": sid, "to": to, "from": from_, "body": body, "direction": "outbound-api",
                              "status": "queued", "price": None}
        return {"sid": sid, "status": "queued"}

    def add_inbound(self, *, from_: str, to: str, body: str, account_sid: str | None = None) -> dict[str, Any]:
        sid = _sid("SM")
        self.messages[sid] = {"sid": sid, "from": from_, "to": to, "body": body, "direction": "inbound", "status": "received",
                              "account_sid": account_sid or self.sid, "num_media": "0", "price": "-0.00830"}
        return self.messages[sid]

    def add_call(self, *, from_: str, to: str, status: str = "no-answer") -> dict[str, Any]:
        sid = _sid("CA")
        self.call_log[sid] = {"sid": sid, "from": from_, "to": to, "status": status, "direction": "inbound",
                              "duration": "0", "price": "-0.00850"}
        return self.call_log[sid]

    def list_messages(self, *, since: datetime) -> list[dict[str, Any]]:
        self._rec("list_messages", since=since)
        return list(self.messages.values())

    def list_calls(self, *, since: datetime) -> list[dict[str, Any]]:
        self._rec("list_calls", since=since)
        return list(self.call_log.values())

    def get_message(self, sid: str) -> dict[str, Any]:
        self._rec("get_message", sid=sid)
        return self.messages.get(sid, {})

    def get_call(self, sid: str) -> dict[str, Any]:
        self._rec("get_call", sid=sid)
        return self.call_log.get(sid, {})

    def delete_message(self, sid: str) -> None:
        self._rec("delete_message", sid=sid)
        self.messages.pop(sid, None)

    def delete_call(self, sid: str) -> None:
        self._rec("delete_call", sid=sid)
        self.call_log.pop(sid, None)

    def delete_recording(self, sid: str) -> None:
        self._rec("delete_recording", sid=sid)

    def fetch_recording(self, sid: str) -> bytes:
        self._rec("fetch_recording", sid=sid)
        return b"ID3fake-mp3"

    def fetch_media(self, url: str) -> tuple[str, bytes]:
        self._rec("fetch_media", url=url)
        return "image/jpeg", b"\xff\xd8fake"

    def place_test_call(self, *, to: str, from_: str, twiml: str) -> dict[str, Any]:
        self._rec("place_test_call", to=to, from_=from_, twiml=twiml)
        return {"sid": _sid("CA")}

    # messaging service and A2P
    def create_messaging_service(self, name: str, inbound_url: str, status_url: str) -> dict[str, Any]:
        self._rec("create_messaging_service", name=name, inbound_url=inbound_url, status_url=status_url)
        return {"sid": _sid("MG")}

    def add_number_to_service(self, service_sid: str, number_sid: str) -> dict[str, Any]:
        self._rec("add_number_to_service", service_sid=service_sid, number_sid=number_sid)
        return {}

    def create_customer_profile(self, name: str, email: str, *, policy_sid: str = "") -> dict[str, Any]:
        self._rec("create_customer_profile", name=name, email=email, policy_sid=policy_sid)
        return {"sid": _sid("BU")}

    def create_trust_product(self, name: str, email: str, *, policy_sid: str = "") -> dict[str, Any]:
        self._rec("create_trust_product", name=name, email=email, policy_sid=policy_sid)
        return {"sid": _sid("BU")}

    def create_supporting_document(self, name: str, kind: str, attributes: dict[str, Any]) -> dict[str, Any]:
        self._rec("create_supporting_document", name=name, kind=kind, attributes=attributes)
        return {"sid": _sid("RD")}

    def create_evaluation(self, bundle_sid: str, policy_sid: str, *, trust_product: bool = False) -> dict[str, Any]:
        self._rec("create_evaluation", bundle_sid=bundle_sid, policy_sid=policy_sid, trust_product=trust_product)
        return {"sid": _sid("EL"), "status": "compliant"}

    def create_end_user(self, kind: str, name: str, attributes: dict[str, Any]) -> dict[str, Any]:
        self._rec("create_end_user", kind=kind, name=name, attributes=attributes)
        return {"sid": _sid("IT")}

    def create_address(self, **fields: str) -> dict[str, Any]:
        self._rec("create_address", **fields)
        return {"sid": _sid("AD")}

    def attach(self, bundle_sid: str, object_sid: str, *, trust_product: bool = False) -> dict[str, Any]:
        self._rec("attach", bundle_sid=bundle_sid, object_sid=object_sid, trust_product=trust_product)
        return {}

    def submit_bundle(self, bundle_sid: str, *, trust_product: bool = False) -> dict[str, Any]:
        self._rec("submit_bundle", bundle_sid=bundle_sid, trust_product=trust_product)
        return {"status": "pending-review"}

    def create_brand(self, profile_sid: str, a2p_profile_sid: str, *, sole_proprietor: bool) -> dict[str, Any]:
        self._rec("create_brand", profile_sid=profile_sid, a2p_profile_sid=a2p_profile_sid, sole_proprietor=sole_proprietor)
        return {"sid": _sid("BN"), "status": "PENDING"}

    def get_brand(self, sid: str) -> dict[str, Any]:
        self._rec("get_brand", sid=sid)
        return {"sid": sid, "status": self.brand_status,
                "errors": self.brand_errors if self.brand_status == "FAILED" else []}

    def resend_sole_prop_code(self, brand_sid: str) -> dict[str, Any]:
        self._rec("resend_sole_prop_code", brand_sid=brand_sid)
        return {}

    def create_campaign(self, service_sid: str, brand_sid: str, **fields: Any) -> dict[str, Any]:
        self._rec("create_campaign", service_sid=service_sid, brand_sid=brand_sid, **fields)
        return {"sid": _sid("QE"), "campaign_status": "PENDING"}

    def get_campaign(self, service_sid: str, sid: str) -> dict[str, Any]:
        self._rec("get_campaign", service_sid=service_sid, sid=sid)
        return {"sid": sid, "campaign_status": self.campaign_status,
                "errors": self.campaign_errors if self.campaign_status == "FAILED" else []}

    # porting
    def create_port_in(self, **fields: Any) -> dict[str, Any]:
        self._rec("create_port_in", **fields)
        return {"port_in_request_sid": _sid("KW"), "port_in_request_status": "In Review"}

    def get_port_in(self, sid: str) -> dict[str, Any]:
        self._rec("get_port_in", sid=sid)
        status = getattr(self, "port_status", "In Review")   # shape of Twilio's Port In API (v1)
        return {"port_in_request_sid": sid, "port_in_request_status": status,
                "target_port_in_date": getattr(self, "port_date", ""),
                "phone_numbers": [{"port_in_phone_number_sid": "PU" + sid[2:], "phone_number": "",
                                   "port_in_phone_number_status": status,
                                   "rejection_reason": getattr(self, "port_reason", "")}]}

    def upload_document(self, *, name: str, content: bytes, document_type: str = "utility_bill") -> str:
        self._rec("upload_document", name=name, size=len(content), document_type=document_type)
        return _sid("RD")


class FakeAws(_Recorder):
    def __init__(self) -> None:
        super().__init__()
        self.identities: dict[str, str] = {}
        self.sent: list[dict[str, Any]] = []
        self.objects: dict[tuple[str, str], bytes] = {}
        self.modified: dict[tuple[str, str], datetime] = {}   # when an object was stored (missing: just now)

    def create_identity(self, domain: str) -> dict[str, Any]:
        self._rec("create_identity", domain=domain)
        self.identities[domain] = "PENDING"
        return {"DkimAttributes": {"Tokens": ["tok1", "tok2", "tok3"]}}

    def get_identity(self, domain: str) -> dict[str, Any]:
        self._rec("get_identity", domain=domain)
        status = self.identities.get(domain, "NOT_STARTED")
        return {"VerifiedForSendingStatus": status == "SUCCESS", "DkimAttributes": {"Status": status}}

    def put_mail_from(self, domain: str, mail_from: str) -> dict[str, Any]:
        self._rec("put_mail_from", domain=domain, mail_from=mail_from)
        return {}

    def send_raw(self, *, from_: str, to: str, raw: bytes) -> str:
        self._rec("send_raw", from_=from_, to=to)
        message_id = _sid("ses-")
        self.sent.append({"from": from_, "to": to, "raw": raw, "id": message_id})
        return message_id

    def get_object(self, bucket: str, key: str) -> bytes:
        self._rec("get_object", bucket=bucket, key=key)
        if (bucket, key) not in self.objects:
            raise ProviderError("not_found", 404)
        return self.objects[(bucket, key)]

    def list_objects(self, bucket: str, prefix: str = "") -> list[str]:
        self._rec("list_objects", bucket=bucket, prefix=prefix)
        return [k for (b, k) in self.objects if b == bucket and k.startswith(prefix)]

    def list_recent(self, bucket: str, *, since: datetime, prefix: str = "") -> list[str]:
        self._rec("list_recent", bucket=bucket, since=since, prefix=prefix)
        return [k for (b, k) in self.objects if b == bucket and k.startswith(prefix)
                and self.modified.get((b, k), since) >= since]

    def delete_object(self, bucket: str, key: str) -> None:
        self._rec("delete_object", bucket=bucket, key=key)
        self.objects.pop((bucket, key), None)

    def confirm_subscription(self, url: str) -> None:
        self._rec("confirm_subscription", url=url)
