"""Stage 4 (2026-11-27; plan docs/superpowers/plans/2026-11-27-leads-pipeline.md): the stages a lead moves through.

Pure data, no I/O. A lead's stage is the one its member chose; with none chosen it is worked out from what happened:
Won once it became a client, Emailed once its email went, Not a fit once its email was rejected, else New."""

from __future__ import annotations

from typing import Any

STAGES: tuple[tuple[str, str], ...] = (
    ("new", "New"),
    ("emailed", "Emailed"),
    ("replied", "Replied"),
    ("call_booked", "Call booked"),
    ("won", "Won"),
    ("not_a_fit", "Not a fit"),
)
LABEL: dict[str, str] = dict(STAGES)
CLOSED = ("won", "not_a_fit")   # 2026-12-23: outreach to these leads is over; none of their emails is ever sent
MAX_BULK_REWRITE = 5   # Write them again: each lead is one paid call in the request (review M10), so at most this many
_ORDER = [key for key, _ in STAGES]


def stage_of(prospect: dict[str, Any], draft: dict[str, Any] | None) -> str:
    """Review M3: what happened later (sent, became a client) moves a chosen stage forward; Not a fit stays put."""
    if (prospect.get("details") or {}).get("client_id"):
        worked = "won"
    else:
        status = (draft or {}).get("status")
        worked = "emailed" if status == "sent" else "not_a_fit" if status == "rejected" else "new"
    chosen = str(prospect.get("stage") or "")
    if chosen not in LABEL:
        return worked
    if chosen == "not_a_fit" or worked in ("new", "not_a_fit"):
        return chosen
    return max(chosen, worked, key=_ORDER.index)


def counts(stages: list[str]) -> list[dict[str, Any]]:
    """Each stage with how many leads are in it, in board order."""
    return [{"key": key, "label": label, "n": stages.count(key)} for key, label in STAGES]
