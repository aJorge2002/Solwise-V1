"""How a saved proposal search is shown (owner, 2026-12-21, "whole site is a mess"). Pure: reads the payload
``proposal_match.to_payload`` saved and changes nothing in it, so a search saved before this also reads well.

- Usable requests (qualifying, or held for review and really sharing the work) are ``open``; every other one is in
  ``aside`` with the single reason that matters most. Nothing is dropped: each keeps its details behind a fold.
- A real fit needs a phrase or two words in common. One word is not one: "lead" once matched "Lead classroom of 20
  students" and "list" matched "President's List" (live, 2026-12-21).
- Each warning is said once. This is wording only: statuses, blockers and what may be taken are decided elsewhere.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

__all__ = ["arrange"]

_NO_EMAIL = "No proposal email designated by the buyer was found."
_NO_EMAIL_REVIEW = "The posting does not show a proposal email designated by the buyer."
_NO_DEADLINE = ("No deadline is listed, so it cannot be shown open.", "No deadline is listed.",
                "The posting does not show a deadline with its time and time zone.")
_TWO_WAYS = "The posting describes this in two ways: "
_PAGE_DATE = re.compile(r"the page also shows a deadline \((\d{4}-\d{2}-\d{2})\).*?(\"[^\"]*\")?\s*$", re.S)
_ELSEWHERE = re.compile(r" \(found elsewhere on \S+, not clearly part of this posting: check it\)")
_FIRST = (("The deadline has passed.", "Closed: the deadline has passed"),
          ("Responding requires paying for another service.", "You would have to pay to respond"))


def _strings(value: Any) -> list[str]:
    return [str(x) for x in value] if isinstance(value, (list, tuple)) else []


def _dicts(value: Any) -> list[Mapping[str, Any]]:
    return [x for x in value if isinstance(x, Mapping)] if isinstance(value, (list, tuple)) else []


def _said(shared: Iterable[str]) -> list[str]:
    """The shared words without the note on how the posting spells one."""
    return list(dict.fromkeys(w.split(" (")[0] for w in shared))


def _real(words: list[str]) -> bool:
    return len(words) >= 2 or any(" " in w for w in words)


def _fit(m: Mapping[str, Any]) -> tuple[bool, str, list[str]]:
    """(a real fit, the service it fits, the words shared)."""
    services = _dicts(m.get("services"))
    if services:
        rows = [(str(s.get("name") or ""), _said(_strings(s.get("shared")))) for s in services]
        name, words = max(rows, key=lambda r: (_real(r[1]), len(r[1])))
        return _real(words), name if words else "", words
    rows = [_said(_strings(r.get("shared"))) for r in _dicts(m.get("reasons"))]
    rows.append(_said(_strings(m.get("service_terms"))))
    words = max(rows, key=lambda r: (_real(r), len(r)))
    return _real(words) or bool(_dicts(m.get("support"))), "", words


def _day(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return ""
    return f"{d.day} {d:%b %Y}"


def _lines(blockers: list[str], review: list[str]) -> tuple[list[str], str]:
    """(what to check, each said once; the closing date seen on the page but not in the posting's text)."""
    shown = next((f for x in review if x.startswith(_TWO_WAYS) and (f := _PAGE_DATE.search(x))), None)
    day = _day(shown[1]) if shown else ""
    denied = any(x in _NO_DEADLINE for x in review)
    out: list[str] = []
    told = False
    for x in review:
        if x == _NO_EMAIL_REVIEW and _NO_EMAIL in blockers:
            continue
        dates = x.startswith(_TWO_WAYS + "two different deadline dates") and _ELSEWHERE.search(x)
        if day and (dates or x in _NO_DEADLINE or _PAGE_DATE.search(x)):
            if not told:
                others = any("two different deadline dates" in y and _ELSEWHERE.search(y) for y in review)
                out.append(("The posting's own text gives no deadline, but its page" if denied else "The page also")
                           + f" shows {day}{f': {shown[2]}' if shown and shown[2] else ''}. Confirm it on the posting."
                           + (" The page has other closing dates too, which may belong to other listings." if others
                              else ""))
                told = True
            continue
        if x in _NO_DEADLINE[:2] or (x == _NO_DEADLINE[2] and any(y in _NO_DEADLINE[:2] for y in review)):
            x = _NO_DEADLINE[1]
        out.append(_ELSEWHERE.sub(" (elsewhere on the page, perhaps from another listing)", x))
    return list(dict.fromkeys(out)), day


def _why(blockers: list[str], real: bool, name: str, words: list[str]) -> str:
    for blocker, said in _FIRST:
        if blocker in blockers:
            return said
    if not words and not real:
        return "Not what you sell"
    if not real:
        return f"Only “{words[0]}” matches what you sell"
    if other := next((b for b in blockers if b != _NO_EMAIL), ""):
        return other
    if blockers:
        return (f"Fits {name}, but" if name else "Fits, but") + " names no email for proposals. Open the posting to see how to apply."
    return "Needs checking"


def _shown(m: Mapping[str, Any]) -> dict[str, Any]:
    blockers, review = _strings(m.get("blockers")), _strings(m.get("review"))
    real, name, words = _fit(m)
    lines, closes = _lines(blockers, review)
    services = [{**s, "extra": [x for x in dict.fromkeys(_strings(s.get("blockers")) + _strings(s.get("review")))
                                if x not in blockers and x not in review]} for s in _dicts(m.get("services"))]
    return {"evidence": {}, "reasons": [], "support": [], **m, "blockers": blockers, "lines": lines, "closes": closes,
            "real": real, "best": name, "words": words, "why": _why(blockers, real, name, words), "services": services}


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def arrange(last: Mapping[str, Any]) -> dict[str, Any]:
    """``open`` and ``aside`` requests, in the search's own order, and the ``answer`` in one sentence."""
    shown = [_shown(m) for m in _dicts(last.get("matches"))]
    usable = [m for m in shown if m.get("status") == "qualifying" or (m.get("status") == "needs_review" and m["real"])]
    aside = sorted((m for m in shown if m not in usable), key=lambda m: not m["real"])   # real fits first
    ready = sum(1 for m in usable if m["status"] == "qualifying")
    check = len(usable) - ready
    if ready:
        answer = f"{_count(ready, 'request', 'requests')} ready to reply to" + (f", {check} worth checking." if check else ".")
    elif check:
        answer = f"{_count(check, 'request', 'requests')} worth checking."
    elif fits := sum(1 for m in aside if m["real"]):
        answer = ("The 1 request found fits" if len(aside) == 1 else
                  f"{fits} of these {len(aside)} requests fit{'s' if fits == 1 else ''}") + ", but nothing to email yet."
    elif aside:
        answer = ("The 1 request found does not fit." if len(aside) == 1 else
                  f"None of these {len(aside)} requests fit yet.")
    else:
        answer = "No matching requests found."
    return {"open": usable, "aside": aside, "answer": answer}
