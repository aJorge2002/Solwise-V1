"""How a client turns on "forward when busy or unanswered" at their own carrier (shown on the Messaging setup page).
Codes are the common ones for US carriers; some business lines differ, so the page says to ask the carrier if a code
does not work."""

from __future__ import annotations


def digits(number: str) -> str:
    return "".join(ch for ch in number if ch.isdigit())[-10:]


def instructions(number: str) -> list[dict[str, str]]:
    """Each carrier's steps for forwarding missed calls to ``number`` (the client's Solwise number)."""
    d = digits(number)
    return [
        {"carrier": "AT&T", "on": f"Dial *61*1{d}# and press Call (busy too: *67*1{d}#).",
         "off": "Dial ##004# and press Call."},
        {"carrier": "Verizon", "on": f"Dial *71{d} and press Call. Wait for the confirmation tone.",
         "off": "Dial *73 and press Call."},
        {"carrier": "T-Mobile", "on": f"Dial **004*1{d}# and press Call.", "off": "Dial ##004# and press Call."},
        {"carrier": "Other carrier or office phone",
         "on": f"Ask the carrier to turn on \"forward when busy or unanswered\" to {number}.",
         "off": "Ask the carrier to turn it off."},
    ]
