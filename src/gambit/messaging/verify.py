"""Webhook sender checks: Twilio's X-Twilio-Signature and Amazon SNS message signatures."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time
from collections.abc import Callable, Mapping
from typing import Any

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from gambit.messaging.aws import REGION

# Phase 2: only Amazon's own certificate address in the configured region, with a hex name, is ever fetched.
_CERT_URL = re.compile(rf"^https://sns\.{re.escape(REGION)}\.amazonaws\.com/SimpleNotificationService-[0-9a-f]+\.pem$")
_NOTIFICATION_KEYS = ("Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type")
_SUBSCRIPTION_KEYS = ("Message", "MessageId", "SubscribeURL", "Timestamp", "Token", "TopicArn", "Type")
FAILURE_TTL = 300.0   # seconds a certificate that could not be fetched or read is not asked for again
_cert_cache: dict[str, Any] = {}   # url -> public key, or (None, retry after) for a failure
_clock = time.monotonic


def _public_key(url: str, fetch_cert: Callable[[str], bytes]) -> Any:
    cached = _cert_cache.get(url)
    if isinstance(cached, tuple):
        if _clock() < cached[1]:
            return None
        cached = None
    if cached is None:
        try:
            cached = x509.load_pem_x509_certificate(fetch_cert(url)).public_key()
        except Exception:   # noqa: BLE001 - not fetched or not a certificate: "not verified" for a short while
            _cert_cache[url] = (None, _clock() + FAILURE_TTL)
            return None
        _cert_cache[url] = cached
    return cached


def twilio_signature(url: str, form: Mapping[str, str], auth_token: str) -> str:
    text = url + "".join(key + form[key] for key in sorted(form))
    return base64.b64encode(hmac.new(auth_token.encode(), text.encode(), hashlib.sha1).digest()).decode()


def twilio_ok(url: str, form: Mapping[str, str], signature: str, auth_token: str) -> bool:
    if not signature or not auth_token:
        return False
    return hmac.compare_digest(twilio_signature(url, form, auth_token), signature)


def sns_canonical(message: Mapping[str, Any]) -> bytes:
    keys = _NOTIFICATION_KEYS if message.get("Type") == "Notification" else _SUBSCRIPTION_KEYS
    return "".join(f"{k}\n{message[k]}\n" for k in keys if message.get(k) is not None).encode("utf-8")


def sns_ok(message: Mapping[str, Any], fetch_cert: Callable[[str], bytes]) -> bool:
    url = str(message.get("SigningCertURL", ""))
    version = str(message.get("SignatureVersion", ""))
    if not _CERT_URL.match(url) or version not in ("1", "2"):
        return False
    key = _public_key(url, fetch_cert)
    if key is None:
        return False
    try:
        signature = base64.b64decode(str(message.get("Signature", "")))
        algorithm = hashes.SHA1() if version == "1" else hashes.SHA256()
        key.verify(signature, sns_canonical(message), padding.PKCS1v15(), algorithm)
        return True
    except (InvalidSignature, ValueError, TypeError, KeyError):
        return False
    except Exception:   # noqa: BLE001 - a cert that cannot be fetched or read means "not verified", never a crash
        return False
