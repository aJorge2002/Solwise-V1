"""Contact details (spec D4): emails, phone numbers, addresses and card digits are never stored or offered."""

from __future__ import annotations

import re
from collections.abc import Sequence

_CONTACT_WORDS = re.compile(
    r"\b(?:e-?mail|phone|mobile|telephone|address|street|zip|postal code|postcode|card number|card last|last 4|pan)\b",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"\+?\d?[\s.-]?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")


def is_contact_heading(heading: str) -> bool:
    return bool(_CONTACT_WORDS.search(heading or ""))


def looks_like_contact(value: str) -> bool:
    text = (value or "").strip()
    return bool(_EMAIL.fullmatch(text) or _PHONE.fullmatch(text))


def contact_columns(headings: Sequence[str], data_rows: Sequence[Sequence[str]]) -> tuple[int, ...]:
    found: list[int] = []
    for index, heading in enumerate(headings):
        if is_contact_heading(heading):
            found.append(index)
            continue
        values = [row[index].strip() for row in data_rows if index < len(row) and row[index].strip()]
        if values and sum(looks_like_contact(v) for v in values) * 2 >= len(values):
            found.append(index)
    return tuple(found)
