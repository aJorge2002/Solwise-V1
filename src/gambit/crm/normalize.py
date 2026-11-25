"""Contact detail cleanup: one stored form per email and per US/Canada phone number, so duplicates are caught."""

from __future__ import annotations

import re

from gambit.crm.errors import Invalid

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_EXTENSION = re.compile(r"\s*(?:x|ext\.?|extension)\s*\d+\s*$", re.IGNORECASE)


def email(value: str) -> str:
    """Trimmed and lowercased; empty stays empty; anything else that is not an address is refused."""
    text = (value or "").strip().lower()
    if text and not _EMAIL.match(text):
        raise Invalid("That email address does not look right.")
    return text


def phone(value: str) -> tuple[str, bool]:
    """``("+1XXXXXXXXXX", True)`` for a US/Canada number (an extension is dropped); otherwise ``(as typed, False)``.
    Empty gives ``("", True)``."""
    text = (value or "").strip()
    if not text:
        return "", True
    digits = re.sub(r"\D", "", _EXTENSION.sub("", text))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10 and (not text.startswith("+") or text.startswith("+1")):
        return "+1" + digits, True
    return text, False


def digits(value: str) -> str:
    return re.sub(r"\D", "", value or "")
