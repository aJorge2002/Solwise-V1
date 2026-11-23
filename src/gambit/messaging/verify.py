"""Webhook sender checks: Twilio's X-Twilio-Signature and Amazon SNS message signatures."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from collections.abc import Callable, Mapping
from typing import Any

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

_CERT_URL = re.compile(r"^https://sns\.us-west-2\.amazonaws\.com/SimpleNotificationService-[A-Za-z0-9]+\.pem$")
_NOTIFICATION_KEYS = ("Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type")
_SUBSCRIPTION_KEYS = ("Message", "MessageId", "SubscribeURL", "Timestamp", "Token", "TopicArn", "Type")
_cert_cache: dict[str, Any] = {}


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
    try:
        if url not in _cert_cache:
            _cert_cache[url] = x509.load_pem_x509_certificate(fetch_cert(url)).public_key()
        signature = base64.b64decode(str(message.get("Signature", "")))
        algorithm = hashes.SHA1() if version == "1" else hashes.SHA256()
        _cert_cache[url].verify(signature, sns_canonical(message), padding.PKCS1v15(), algorithm)
        return True
    except (InvalidSignature, ValueError, TypeError, KeyError):
        return False
    except Exception:   # noqa: BLE001 - a cert that cannot be fetched or read means "not verified", never a crash
        return False
