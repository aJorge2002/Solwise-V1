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
MAX_BULK_REWRITE = 10   # Write them again: each lead is one paid call, so one press writes at most this many


def stage_of(prospect: dict[str, Any], draft: dict[str, Any] | None) -> str:
    chosen = str(prospect.get("stage") or "")
    if chosen in LABEL:
        return chosen
    if (prospect.get("details") or {}).get("client_id"):
        return "won"
    status = (draft or {}).get("status")
    if status == "sent":
        return "emailed"
    if status == "rejected":
        return "not_a_fit"
    return "new"


def counts(stages: list[str]) -> list[dict[str, Any]]:
    """Each stage with how many leads are in it, in board order."""
    return [{"key": key, "label": label, "n": stages.count(key)} for key, label in STAGES]
