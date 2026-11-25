"""AWS Signature Version 4 (stdlib only), for SES, SNS and S3 calls."""

from __future__ import annotations

import hashlib
import hmac
import urllib.parse
from datetime import datetime


def _h(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _mac(key: bytes, text: str) -> bytes:
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).digest()


def _quote(text: str) -> str:
    return urllib.parse.quote(text, safe="-_.~")


def sign(method: str, url: str, *, region: str, service: str, body: bytes, headers: dict[str, str], key_id: str,
         secret: str, now: datetime, include_content_sha: bool = True) -> dict[str, str]:
    """The headers to add: Authorization, X-Amz-Date and (by default) X-Amz-Content-Sha256."""
    parts = urllib.parse.urlsplit(url)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    day = stamp[:8]
    payload_hash = _h(body)
    signed = {k.lower().strip(): " ".join(str(v).split()) for k, v in headers.items()}
    signed["host"] = parts.netloc
    signed["x-amz-date"] = stamp
    if include_content_sha:
        signed["x-amz-content-sha256"] = payload_hash
    names = sorted(signed)
    query = sorted(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    canonical_query = "&".join(f"{_quote(k)}={_quote(v)}" for k, v in query)
    path = "/".join(_quote(urllib.parse.unquote(seg)) for seg in (parts.path or "/").split("/"))
    canonical = "\n".join([method, path or "/", canonical_query,
                           "".join(f"{n}:{signed[n]}\n" for n in names), ";".join(names), payload_hash])
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, _h(canonical.encode("utf-8"))])
    key = _mac(_mac(_mac(_mac(("AWS4" + secret).encode("utf-8"), day), region), service), "aws4_request")
    signature = hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    out = {"Authorization": f"AWS4-HMAC-SHA256 Credential={key_id}/{scope}, SignedHeaders={';'.join(names)}, "
                            f"Signature={signature}",
           "X-Amz-Date": stamp}
    if include_content_sha:
        out["X-Amz-Content-Sha256"] = payload_hash
    return out
