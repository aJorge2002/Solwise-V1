"""What each lead needs next (2026-12-22, product experience).

One rule, read by Home, Your leads and the lead's own page, so the three can never disagree. Pure: it works from the
stored lead, its email, its next follow up and its call list entry. It decides nothing about sending; every check stays
where it was."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from gambit.outreach import calls, cards, pipeline

# kind: (button, what one is called, what several are called). In the order the work should be done.
NEEDS: dict[str, tuple[str, str, str]] = {
    "check": ("Check it", "email to check", "emails to check"),
    "answer": ("Open", "reply to answer", "replies to answer"),
    "call_back": ("Call back", "callback due", "callbacks due"),
    "follow_up": ("Follow up", "follow up due", "follow ups due"),
    "send": ("Send email", "email to send", "emails to send"),
    "fix": ("Fix email", "email to fix", "emails to fix"),
    "review": ("Review email", "email to review", "emails to review"),
}
_ORDER = list(NEEDS)
_ABOUT = {
    "check": "Gmail did not answer in time. Check your Sent folder, then say if each one went out.",
    "answer": "They wrote back. Answer them in your own inbox, then move the lead to its next stage.",
    "call_back": "You planned to call them back by now.",
    "follow_up": "Each one goes as a reply in the same Gmail thread. Press They replied when they answer, and the rest stop.",
    "send": "You accepted these. They go out only when you press Send.",
    "fix": "Solwise's checks found something to change before these can go.",
    "review": "Solwise wrote these. Read each one, then accept it. Reading and accepting send nothing.",
}
_OFFERS = {"write": ("Write email", "You can email them."), "call": ("Call", "No email published. You can call them."),
           "form": ("Open", "They take inquiries through a form on their site."),
           "site": ("Open", "No email or phone published. Look at their site."),
           "add": ("Add contact", "No way to reach them was published."),
           "blocked": ("Open", "They unsubscribed, or you already emailed this address.")}


def day(text: str) -> str:
    """A stored UTC time as its Pacific date, "Dec 21", as the call list shows times ("" when there is none)."""
    try:
        when = datetime.fromisoformat(str(text)[:19])
    except ValueError:
        return ""
    if len(str(text)) > 10:
        when = when.replace(tzinfo=timezone.utc).astimezone(calls.ZONE)
    return f"{when.strftime('%b')} {when.day}"


def _step(kind: str, words: str, button: str = "", *, at: str = "") -> dict[str, Any]:
    needs = kind in NEEDS
    return {"kind": kind, "words": words, "button": button or (NEEDS[kind][0] if needs else "Open"), "needs": needs,
            "rank": _ORDER.index(kind) if needs else len(_ORDER), "at": at}


def steps(prospect: dict[str, Any], draft: dict[str, Any] | None, *, follow: dict[str, Any] | None = None,
          call: dict[str, Any] | None = None, now: str, blocked: bool = False,
          fit_min: int = cards.DEFAULT_FIT_MIN) -> list[dict[str, Any]]:
    """Everything waiting for the user on this lead, in the order to do it, each {kind, words, button, needs, rank, at}; or,
    when nothing waits, the one thing it offers. ``needs`` is work waiting, not an idea of what they could do.
    ``follow`` is the lead's earliest open follow up, ``call`` its open call list entry, ``now`` the store's UTC text.
    (Audit, 2026-12-22: naming only the first thing hid a due follow up behind a due callback.)"""
    stage, status = pipeline.stage_of(prospect, draft), (draft or {}).get("status") or ""
    out = []
    if status == "uncertain" or (follow or {}).get("status") == "uncertain":
        out.append(_step("check", "Gmail did not answer in time. Check your Sent folder, then say if it went out."))
    if stage in pipeline.CLOSED:
        client = (prospect.get("details") or {}).get("client_id")
        return out or [_step("closed", "They are a client." if client else "You marked this lead won." if stage == "won"
                             else "You marked this lead not a fit.")]
    if stage == "replied":
        out.append(_step("answer", "They replied. Answer them in your own inbox, then move this lead to its next stage."))
    if call and call.get("callback_at") and call["callback_at"][:19] <= now[:19]:
        out.append(_step("call_back", f"You planned to call them back: {calls.shown(call['callback_at'])}.", at=call["callback_at"]))
    if follow and follow.get("status") == "waiting" and stage == "emailed" and follow["due_at"][:19] <= now[:19]:
        out.append(_step("follow_up", "No reply yet. Your follow up is ready to send.", at=follow["due_at"]))
    if status == "accepted":
        out.append(_step("send", "You accepted this email. It goes out when you press Send."))
    elif status in ("held", "failed"):
        out.append(_step("fix", "The email needs a fix before it can go."))
    elif status == "proposed" and prospect.get("contact_email"):
        out.append(_step("review", "Solwise wrote an email. Read it, then accept it."))
    if out:
        return out
    if stage == "call_booked":
        return [_step("open", "You have a call booked.")]
    if stage == "emailed" and follow and follow.get("status") == "waiting":
        return [_step("waiting", f"Emailed. Follow up on {day(follow['due_at'])} if they do not reply.")]
    if call:
        return [_step("listed", "On your call list.", "Call")]
    if stage == "emailed":
        return [_step("waiting", "Emailed. No follow up is planned.")]
    kind = cards.action(prospect, draft, blocked, fit_min)["kind"]
    button, words = _OFFERS.get(kind, ("Open", "Look at this lead."))
    if cards.held_to_read(prospect) and kind not in ("write", "blocked"):   # why it is held comes first: it may be a refusal (fourth test)
        words = f"Solwise held this one for you: {prospect['reason'].rstrip('.')}."
    return [_step(kind, words, button)]


def next_step(prospect: dict[str, Any], draft: dict[str, Any] | None, **more: Any) -> dict[str, Any]:
    """The first of ``steps``."""
    return steps(prospect, draft, **more)[0]


def _all(row: dict[str, Any]) -> list[dict[str, Any]]:
    return row.get("steps") or [row["step"]]


def groups(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows that need the user, by what they need, in the order to do them: [{kind, title, about, rows}]."""
    out = []
    for kind, (_button, _one, many) in NEEDS.items():
        found = [{**r, "step": s} for r in rows for s in _all(r) if s["kind"] == kind]
        found.sort(key=lambda r: r["step"]["at"])   # the longest overdue first; the rest keep their order
        if found:
            out.append({"kind": kind, "title": f"{many[:1].upper()}{many[1:]}", "about": _ABOUT[kind], "rows": found})
    return out


def together(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Searches with two or more accepted emails, which their results page sends in one press: [{run_id, service, n}]."""
    found: dict[int, dict[str, Any]] = {}
    for r in rows:
        if any(s["kind"] == "send" for s in _all(r)):
            run = found.setdefault(r["p"]["run_id"], {"run_id": r["p"]["run_id"], "service": r["p"]["inputs"].get("service", ""), "n": 0})
            run["n"] += 1
    return [run for run in found.values() if run["n"] > 1]


def summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What is waiting across ``rows`` (each with its ``step``), in the order to do it: [{kind, n, words}]."""
    out = []
    for kind, (_button, one, many) in NEEDS.items():
        n = sum(1 for r in rows if any(s["kind"] == kind for s in _all(r)))
        if n:
            out.append({"kind": kind, "n": n, "words": f"{n} {one if n == 1 else many}"})
    return out


_DRAFT_WORDS = {"proposed": "Solwise wrote an email", "held": "The email needs a fix", "accepted": "You accepted the email",
                "rejected": "You marked it not a fit", "failed": "Gmail refused the email"}


def timeline(prospect: dict[str, Any], run: dict[str, Any], draft: dict[str, Any] | None,
             history: dict[str, Any]) -> list[dict[str, str]]:
    """What already happened with one lead, newest first: [{day, what, note}]. Only stored events, nothing inferred."""
    from gambit.outreach.calls import HISTORY_LABELS
    events: list[tuple[str, str, str]] = [(prospect.get("created_at") or run.get("created_at") or "", "Found by your search", "")]
    send = history.get("send") or {}
    if send.get("status") == "sent":
        events.append((send.get("finished_at") or send["created_at"], f"Email sent to {send['recipient']}", ""))
    elif draft and draft.get("status") in _DRAFT_WORDS:
        events.append((draft.get("updated_at") or "", _DRAFT_WORDS[draft["status"]], ""))
    for f in history.get("follows") or []:
        name = "First follow up" if f["step"] == 1 else "Last follow up"
        if f["status"] == "sent":
            events.append((f.get("finished_at") or f["due_at"], f"{name} sent", ""))
        elif f["status"] == "skipped":
            events.append((f.get("finished_at") or f["due_at"], f"{name} skipped", ""))
    replied = next((f for f in history.get("follows") or [] if f.get("note") == "they replied" and f.get("finished_at")), None)
    if replied:
        events.append((replied["finished_at"], "They replied", ""))
    entry = history.get("call") or {}
    if entry:
        events.append((entry["added_at"], "Added to your call list", ""))
    events += [(e["at"], "Call: " + HISTORY_LABELS.get(e["outcome"], e["outcome"]), e.get("note") or "")
               for e in history.get("calls") or []]
    # newest first; of two in the same second, the one that happened later (they are listed above in that order)
    order = sorted((e[0][:19], n, e) for n, e in enumerate(events) if e[0])
    return [{"day": day(at), "what": what, "note": note} for _at, _n, (at, what, note) in reversed(order)]
