"""Small shared words for page notices (polish batch, 2026-11-26)."""

from __future__ import annotations


def contacts_word(n: int) -> str:
    """"1 contact", "3 contacts" (phase 3c review M12: notices said "1 contacts")."""
    return f"{n} contact" if n == 1 else f"{n} contacts"
