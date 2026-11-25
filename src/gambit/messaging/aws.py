"""Amazon SES v2, SNS and S3 calls in us-west-2, signed with SigV4 (stdlib)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote
from xml.sax.saxutils import unescape

from gambit.messaging.http import MAX_OBJECT_BYTES, Opener, request
from gambit.messaging.sigv4 import sign

REGION = "us-west-2"
SES = f"https://email.{REGION}.amazonaws.com"
CONFIGURATION_SET = "solwise"
SES_SETUP_OBJECT = "AMAZON_SES_SETUP_NOTIFICATION"   # written by SES when the receipt rule is made; not an email
LIST_PAGES = 10   # made once in SES (deploy guide); routes bounces and complaints to solwise-events


def _modified(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None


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

    def _list(self, bucket: str, prefix: str) -> list[tuple[str, datetime | None]]:
        """(key, last modified) for every object, following continuation tokens, at most ``LIST_PAGES`` pages of 1,000.
        Keys are XML-unescaped; SES's own setup test object is skipped."""
        found: list[tuple[str, datetime | None]] = []
        token = ""
        for _ in range(LIST_PAGES):
            query = f"list-type=2&prefix={quote(prefix, safe='')}"
            if token:
                query += f"&continuation-token={quote(token, safe='')}"
            text = self._signed("GET", f"https://{bucket}.s3.{REGION}.amazonaws.com/?{query}", "s3").decode("utf-8", "replace")
            for block in re.findall(r"<Contents>(.*?)</Contents>", text, re.S):
                key = re.search(r"<Key>([^<]*)</Key>", block)
                when = re.search(r"<LastModified>([^<]+)</LastModified>", block)
                if key is None or unescape(key.group(1)) == SES_SETUP_OBJECT:
                    continue
                found.append((unescape(key.group(1)), _modified(when.group(1)) if when else None))
            more = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", text)
            if "<IsTruncated>true</IsTruncated>" not in text or more is None:
                break
            token = unescape(more.group(1))
        return found

    def list_objects(self, bucket: str, prefix: str = "") -> list[str]:
        return [key for key, _when in self._list(bucket, prefix)]

    def list_recent(self, bucket: str, *, since: datetime, prefix: str = "") -> list[str]:
        """Keys stored at or after ``since`` (naive UTC): back-fill reads only these (phase 2)."""
        return [key for key, when in self._list(bucket, prefix) if when is None or when >= since]

    def delete_object(self, bucket: str, key: str) -> None:
        self._signed("DELETE", f"https://{bucket}.s3.{REGION}.amazonaws.com/{quote(key)}", "s3")

    def confirm_subscription(self, url: str) -> None:
        request(self._open, "GET", url)   # a SubscribeURL on sns.us-west-2.amazonaws.com (host checked by request)
