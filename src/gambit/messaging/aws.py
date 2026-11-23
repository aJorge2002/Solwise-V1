"""Amazon SES v2, SNS and S3 calls in us-west-2, signed with SigV4 (stdlib)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from gambit.messaging.http import MAX_OBJECT_BYTES, Opener, request
from gambit.messaging.sigv4 import sign

REGION = "us-west-2"
SES = f"https://email.{REGION}.amazonaws.com"
CONFIGURATION_SET = "solwise"   # made once in SES (deploy guide); routes bounces and complaints to solwise-events


def _utc() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class AwsApi:
    def __init__(self, opener: Opener, key_id: str, secret: str, *, now: Callable[[], datetime] = _utc) -> None:
        self._open, self._key, self._secret, self._now = opener, key_id, secret, now

    def _signed(self, method: str, url: str, service: str, body: bytes = b"", headers: dict[str, str] | None = None,
                limit: int | None = None) -> bytes:
        base = dict(headers or {})
        base.update(sign(method, url, region=REGION, service=service, body=body, headers=base, key_id=self._key,
                         secret=self._secret, now=self._now()))
        kwargs = {"limit": limit} if limit else {}
        return request(self._open, method, url, headers=base, body=body or None, **kwargs)[2]

    def _ses(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = json.dumps(payload).encode() if payload is not None else b""
        reply = self._signed(method, f"{SES}{path}", "ses", body, {"Content-Type": "application/json"} if body else None)
        return json.loads(reply.decode()) if reply.strip() else {}

    # ------------------------------------------------------------------ SES identities and sending
    def create_identity(self, domain: str) -> dict[str, Any]:
        return self._ses("POST", "/v2/email/identities", {"EmailIdentity": domain})

    def get_identity(self, domain: str) -> dict[str, Any]:
        return self._ses("GET", f"/v2/email/identities/{quote(domain)}")

    def put_mail_from(self, domain: str, mail_from: str) -> dict[str, Any]:
        return self._ses("PUT", f"/v2/email/identities/{quote(domain)}/mail-from",
                         {"MailFromDomain": mail_from, "BehaviorOnMxFailure": "USE_DEFAULT_VALUE"})

    def send_raw(self, *, from_: str, to: str, raw: bytes) -> str:
        import base64
        reply = self._ses("POST", "/v2/email/outbound-emails", {
            "FromEmailAddress": from_, "Destination": {"ToAddresses": [to]},
            "Content": {"Raw": {"Data": base64.b64encode(raw).decode()}},
            "ConfigurationSetName": CONFIGURATION_SET})   # its event destination sends bounces and complaints to SNS
        return reply.get("MessageId", "")

    # ------------------------------------------------------------------ S3 (inbound email) and SNS
    def get_object(self, bucket: str, key: str) -> bytes:
        return self._signed("GET", f"https://{bucket}.s3.{REGION}.amazonaws.com/{quote(key)}", "s3",
                            limit=MAX_OBJECT_BYTES)

    def list_objects(self, bucket: str, prefix: str = "") -> list[str]:
        reply = self._signed("GET", f"https://{bucket}.s3.{REGION}.amazonaws.com/?list-type=2&prefix={quote(prefix)}", "s3")
        return re.findall(r"<Key>([^<]+)</Key>", reply.decode("utf-8", "replace"))

    def delete_object(self, bucket: str, key: str) -> None:
        self._signed("DELETE", f"https://{bucket}.s3.{REGION}.amazonaws.com/{quote(key)}", "s3")

    def confirm_subscription(self, url: str) -> None:
        request(self._open, "GET", url)   # a SubscribeURL on sns.us-west-2.amazonaws.com (host checked by request)
