"""Signed unsubscribe tokens (2026-11-21). Hex only, so the link in an email never contains a dash character.

A token names one owner and one recipient address. It is checked with HMAC SHA256 using a server secret; a changed or
foreign token reads as None."""

from __future__ import annotations

import hashlib
import hmac


def _mac(payload: str, secret: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def make_token(owner_id: str, email: str, secret: str) -> str:
    payload = f"{owner_id}\n{email.strip().lower()}".encode().hex()
    return f"{payload}.{_mac(payload, secret)}"


def read_token(token: str, secret: str) -> tuple[str, str] | None:
    try:
        payload, mac = token.split(".", 1)
        if not hmac.compare_digest(mac, _mac(payload, secret)):
            return None
        owner, email = bytes.fromhex(payload).decode().split("\n", 1)
    except (ValueError, UnicodeDecodeError):
        return None
    return (owner, email) if owner and "@" in email else None
