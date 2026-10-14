"""What a review is, as plain data. A concern can come from the AI or from Python's own independent cross-check; either one
blocks saving until the owner decides."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

CONCERN_KINDS = ("misread_amount", "wrong_column", "wrong_period", "wrong_sign", "missing_row", "duplicate_row", "other")
KIND_WORDS = {
    "misread_amount": "An amount may have been read wrongly",
    "wrong_column": "A column may be matched to the wrong field",
    "wrong_period": "A period or date may be wrong",
    "wrong_sign": "A sign (cost or income, plus or minus) may be wrong",
    "missing_row": "A row may be missing",
    "duplicate_row": "A row may be counted twice",
    "other": "Something looks inconsistent",
    "python_crosscheck": "Two independent Python calculations disagree",
}


@dataclass(frozen=True, slots=True)
class Concern:
    ref: str            # a figure id or a source row id ("r12") that was sent for review
    kind: str           # CONCERN_KINDS, or "python_crosscheck"
    explanation: str    # short words; for the AI, number-checked against what it was given
    source: str         # "ai" or "python"
    value: str = ""     # Python's value, shown beside the source row

    @property
    def id(self) -> str:
        """Stable across page loads, so a decision stays attached to the same concern."""
        return self.source[0] + hashlib.sha256(f"{self.ref}|{self.kind}|{self.explanation}".encode()).hexdigest()[:10]

    @property
    def title(self) -> str:
        return KIND_WORDS.get(self.kind, KIND_WORDS["other"])


@dataclass(frozen=True, slots=True)
class ReviewState:
    """What layer 2 did for one held file. ``status``: not_run | done | incomplete | unavailable | failed. ``incomplete``:
    the AI raised concerns Solwise could not check, so it is never counted as agreeing with Python."""

    status: str = "not_run"
    concerns: tuple[Concern, ...] = ()
    decided: frozenset[str] = field(default_factory=frozenset)   # concern ids the owner accepted as "Python is right"
    sampled: str = ""
    message: str = ""
    fingerprint: str = ""   # of what was reviewed; a changed file or answer makes the review stale

    def with_decision(self, concern_id: str) -> "ReviewState":
        return ReviewState(self.status, self.concerns, self.decided | {concern_id}, self.sampled, self.message, self.fingerprint)


def open_concerns(state: ReviewState, python_concerns: tuple[Concern, ...] = ()) -> list[Concern]:
    """Every concern (AI and Python cross-check) the owner has not yet decided."""
    return [c for c in (*python_concerns, *state.concerns) if c.id not in state.decided]


def save_blocker(state: ReviewState, python_concerns: tuple[Concern, ...], ai_possible: bool) -> str | None:
    """Why this file cannot be saved yet, in plain words, or None. ``ai_possible``: the server has an AI key."""
    open_now = open_concerns(state, python_concerns)
    if open_now:
        return f"{len(open_now)} concern{'s' if len(open_now) != 1 else ''} from the two checks still need{'s' if len(open_now) == 1 else ''} your decision."
    if state.status == "done":
        return None
    if state.status in ("incomplete", "unavailable", "failed") or not ai_possible:
        return None  # D-A: the file may be saved, labelled "Python check only"
    return "Run the second check (the AI check) first, or choose to save with the Python check only."


def label(state: ReviewState, ai_possible: bool) -> str:
    if state.status == "done":
        accepted = len([c for c in state.concerns if c.id in state.decided])
        return "Checked by Python and by AI; no concerns." if not state.concerns else (
            f"Checked by Python and by AI; {len(state.concerns)} concern{'s' if len(state.concerns) != 1 else ''}, "
            f"{accepted} accepted by you.")
    if state.status == "incomplete":
        kept = len(state.concerns)
        return ("Python check only: the AI check was incomplete (it raised concerns Solwise could not check), so it is not "
                "counted as agreeing." + (f" {kept} concern{'s' if kept != 1 else ''} it raised could be checked, "
                f"{len([c for c in state.concerns if c.id in state.decided])} accepted by you." if kept else ""))
    return "Python check only (the AI check was not run)."
