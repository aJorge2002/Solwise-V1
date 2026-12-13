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


def make_audit_token(owner_id: str, prospect_id: int, secret: str) -> str:
    """2026-11-26 (value lift): the lead audit page's link; hex only, so it never adds a dash to an email."""
    payload = f"audit\n{owner_id}\n{int(prospect_id)}".encode().hex()
    return f"{payload}.{_mac(payload, secret)}"


def read_audit_token(token: str, secret: str) -> tuple[str, int] | None:
    try:
        payload, mac = token.split(".", 1)
        if not hmac.compare_digest(mac, _mac(payload, secret)):
            return None
        kind, owner, pid = bytes.fromhex(payload).decode().split("\n", 2)
    except (ValueError, UnicodeDecodeError):
        return None
    return (owner, int(pid)) if kind == "audit" and owner and pid.isdigit() else None


def read_token_rotated(token: str, secret: str, previous: tuple[str, ...] = ()) -> tuple[str, str, bool] | None:
    """2026-12-13 (secret rotation): (owner, email, signed with the current secret). A link from an email sent before the
    secret changed still reads, signed with a ``previous`` secret; the caller decides what such a link may do."""
    found = read_token(token, secret)
    if found is not None:
        return (*found, True)
    for old in previous:
        found = read_token(token, old) if old and old != secret else None
        if found is not None:
            return (*found, False)
    return None


def read_token(token: str, secret: str) -> tuple[str, str] | None:
    try:
        payload, mac = token.split(".", 1)
        if not hmac.compare_digest(mac, _mac(payload, secret)):
            return None
        owner, email = bytes.fromhex(payload).decode().split("\n", 1)
    except (ValueError, UnicodeDecodeError):
        return None
    return (owner, email) if owner and "@" in email else None
