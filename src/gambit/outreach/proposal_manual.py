"""One manually entered proposal request per owner (Phase 2, 2026-12-17).

A signed-in user types in one real public request they found: buyer, source link, scope, the budget as posted, the
deadline as published, the public proposal email and the buyer's exact submission instruction. Nothing is fetched:
Solwise never opens the source. The user opens it themselves and confirms, against the posting, the deadline, that the
instruction names the email for proposals, the remote, project and individual-applicant terms, and that responding needs
no paid second service. Each confirmation is saved with its time as user-confirmed evidence; changing the request means
starting over, which clears them.

``to_request`` turns the saved entry into the existing ``ProposalRequest`` so the existing checks decide (``qualify``):
a missing, ambiguous or expired deadline, an instruction that does not name the entered email, an unconfirmed fact or
a paid second service keeps the request out of drafting. A blank paid-service field is not evidence that responding is
free: that needs its own confirmation, and a paid requirement the user pasted excludes the request even when it is
ticked (2026-12-17, review).

Two further rules apply only here, not to the Phase 1 fixtures (2026-12-17, review):

- A deadline qualifies only with the time zone the posting states and its submission cutoff time. Neither is ever
  assumed: a date alone, or a time without a zone, needs review.
- An optional quote must be one the free offline writer shows exactly as entered (``quote_problem`` asks the writer's
  own ``_quote``, which is left unchanged), and the user confirms it against the posting. The draft is saved only if
  its text carries the quote intact (``QuoteNotKept`` otherwise, which saves nothing); nothing is cut short.

A request taken from the verified list also carries its reviewer context and the buyer's words for each fact
(``proposal_context``, 2026-12-18). An unresolved eligibility caveat keeps that confirmation from counting: the user's
tick is saved, but the request stays held until the list records the buyer's own words, so an inferred fact never
passes as stated. Once a recheck date arrives, drafting waits for the user's recheck confirmation made on or after it.
A carried context that cannot be read holds the request; requests without one are unchanged.

The store (``proposal_manual.db`` beside ``outreach.db``)
keeps one row per owner; every query filters by owner, and ``delete_owner`` is part of Delete all data. Confirm and
Start over also match the request id the page was shown for, so a stale tab never changes a newer request.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, time, timezone
from typing import Any, Mapping
from urllib.parse import urlsplit

from gambit.outreach import drafting, proposal_context
from gambit.outreach.proposal_context import CONTEXT_KEY, EMPTY, EVIDENCE_KEY, SOURCES_KEY, Context
from gambit.outreach.textrules import content_tokens, word_count
from gambit.outreach.proposal_requests import (NOT_LISTED, Deadline, Evidence, ProposalRequest, Qualification,
                                               names_address, qualify)

__all__ = ["CONFIRMATIONS", "MANUAL_DB_FILENAME", "ManualRequestStore", "QuoteNotKept", "SubjectNotKept", "TIME_ZONES",
           "assess", "carried_context", "parse_form", "quoted", "quote_problem", "recheck_due", "subject_problems",
           "to_request", "today"]

MANUAL_DB_FILENAME = "proposal_manual.db"
# What the user confirms against the posting, in the order shown. Each is saved with its time when ticked.
CONFIRMATIONS = {
    "deadline": "The deadline above matches the posting.",
    "email": "The buyer's submission instruction names this email for proposals.",
    "remote": "The posting says the work can be done fully remotely.",
    "project": "The posting describes a defined project (not a job opening).",
    "solo": "The posting says an individual consultant may apply.",
    "free": "The posting lets you respond without paying for another service (a tender portal, bid credits, a "
            "membership).",
    "quote": "The quote above appears in the posting exactly as entered, including its punctuation.",   # only with a quote
    # only once a recheck date on a request from the verified list has arrived (2026-12-18)
    "recheck": "I opened the source again on or after the recheck date and reviewed this request against it.",
}
# Published time zones as UTC offsets, so the deadline check can read them. "" means none was published.
_OFFSETS = (*range(-12, -9), -9.5, *range(-9, -3), -3.5, *range(-3, 4), 3.5, 4, 4.5, 5, 5.5, 5.75, 6, 6.5,
            *range(7, 10), 9.5, 10, 10.5, *range(11, 15))   # the UTC offsets in use


def _zone(offset: float) -> str:
    if offset == 0:
        return "UTC"
    hours, minutes = int(abs(offset)), round(abs(offset) % 1 * 60)
    return f"UTC{'+' if offset > 0 else '-'}{hours}{f':{minutes:02d}' if minutes else ''}"


TIME_ZONES: tuple[tuple[str, str], ...] = (("", "Not stated"),) + tuple((f"{o:g}", _zone(o)) for o in _OFFSETS)
_EMAIL = re.compile(r"^[^@\s<>\"']+@[^@\s<>\"']+\.[A-Za-z]{2,}$")
_LIMITS = {"buyer": 200, "source_url": 500, "scope": 300, "budget": 120, "deadline_text": 200, "email": 254,
           "instruction": 600, "quote": 2000, "paid": 300}   # the quote is checked, never cut (quote_problem)


class QuoteNotKept(Exception):
    """The draft text did not carry the confirmed quote intact, so nothing was saved."""


class SubjectNotKept(Exception):
    """The draft's subject was not the buyer's required subject exactly as written, so nothing was saved."""


def subject_problems(subject: str) -> list[str]:
    """What the existing copy checks say about ``subject`` alone (2026-12-18): the checks are run on a minimal draft
    with this subject and with a plain one, and only the problems the subject adds are kept, so the reasons are the
    checks' own words. A number in the subject is left to the draft's own check, which knows the posting's facts."""
    from gambit.outreach.checks import copy_problems
    packet: dict[str, Any] = {"recipient_facts": [], "sender": {"facts": []}, "recipient": {}}

    def found(text: str) -> list[str]:
        return copy_problems(packet, {"subject": text, "body": "?"}, {}, {})

    plain = set(found("Proposal"))
    return [p for p in dict.fromkeys(found(subject)) if p not in plain and not p.startswith("The number ")]


def quoted(quote: str) -> str:
    """The quote as the draft must show it: in quotation marks, exactly as entered."""
    return f'"{quote}"'


def quote_problem(quote: str) -> str | None:
    """Why the free offline writer cannot show ``quote`` exactly as entered, or None when it can. The writer quotes the
    first sentence, cut near ``QUOTE_LIMIT`` characters, and closes it with one period; this asks that same function
    rather than repeating it, so a quote is accepted only when nothing would be cut or added."""
    if not quote or drafting._quote(quote) + "." == quote:
        return None
    if len(quote) > drafting.QUOTE_LIMIT + 1:
        return (f"The quote is longer than the draft can show intact ({drafting.QUOTE_LIMIT} characters). Enter a "
                "shorter exact excerpt from the posting.")
    if len(re.split(r"(?<=[.!?])\s+", quote)) > 1:   # the writer's own sentence split: it quotes only the first
        return "The draft can show one sentence intact. Enter a shorter exact excerpt from the posting: one sentence."
    return ("End the quote where the posting's sentence ends, with its period, so the draft shows it exactly as "
            "posted.")


SUBJECT_LIMIT = 60   # the copy checks' own limit for a subject
FALLBACK_SUBJECT = "Proposal for the posted request"


def manual_subject(buyer: str) -> str:
    """A short, complete subject for a manual proposal draft (2026-12-17, AWID scratch review): "Proposal for <buyer>".
    The scope never goes in the subject, because a long one could only be cut mid-phrase; a buyer name too long for
    the limit gives a complete fallback instead of a cut one."""
    subject = f"Proposal for {' '.join(buyer.split())}"
    return subject if len(subject) <= SUBJECT_LIMIT else FALLBACK_SUBJECT


def _work(scope: str) -> str:
    """The entered scope as a phrase inside a sentence: its trailing period dropped and its first letter lowered,
    unless the first word is an acronym or a name written in capitals ("AFM hub ...")."""
    work = " ".join(scope.split()).rstrip(".")
    return work[:1].lower() + work[1:] if work[1:2].islower() else work


def manual_write(packet: dict[str, Any], *, buyer: str, scope: str, subject: str = "",
                 prefer: tuple[str, ...] = ()) -> dict[str, Any]:
    """The free offline draft for a manually entered request, used only by the Phase 2 flow in place of the general
    writer (2026-12-17). It never states the buyer's scope as the sender's service ("We offer <scope>"): it says
    what the posted request seeks, quotes the confirmed quote verbatim and attributed to the posted request, and adds
    the sender's approved fact only as written. The draft then goes through the usual copy checks (runs.make_draft):
    without a verified buyer detail and an approved sender fact it is saved as held, with the reason. A buyer's
    required ``subject`` is used exactly as written; without one the short fallback is used (2026-12-18)."""
    org = packet["recipient"].get("organization") or buyer
    # Only the confirmed quote is a verified detail about the buyer. Without one, the scope (the user's own words) is
    # described but not cited as evidence, so the copy checks hold the draft and ask for a quote, as before.
    lead = next((f for f in packet["recipient_facts"] if f["kind"] == "request"), None)
    used = [lead["evidence_id"]] if lead else []
    work = _work(scope)
    if lead:   # the confirmed quote, exactly as entered (it ends with its period)
        opening = f'The posted request for proposals says, "{lead["excerpt"].strip()}"'
        seeking = f"I would like to send a proposal for the work it describes: {work}."
    else:
        opening, seeking = f"{org} has posted a request for proposals for this work: {work}.", ""
    connect = f"I am with {packet['sender']['business_name']}." if packet["sender"]["business_name"] else ""
    scope_terms = content_tokens(scope)
    preferred = [item for item in packet["sender"]["facts"] if item["text"] in prefer]   # the match's own facts
    fact = preferred[0] if preferred else max(packet["sender"]["facts"], default=None,
                                              key=lambda item: len(scope_terms & content_tokens(item["text"])))
    proof = drafting._sentence(fact["text"]) if fact else ""
    if fact:
        used.append(fact["id"])
    body = " ".join(x for x in (opening, seeking, connect, proof) if x)
    ask = drafting._ask(packet["next_step"])
    if word_count(body + " " + ask) < (packet.get("length") or [40])[0]:
        body += " I would follow the submission instructions in the posting."
    return {"subject": subject or manual_subject(org), "body": body + "\n\n" + ask, "facts_used": used}


def today() -> date:
    """The date the checks use: today in UTC (the deadline check then covers every time zone)."""
    return datetime.now(timezone.utc).date()


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def parse_form(form: Mapping[str, Any]) -> tuple[dict[str, str], list[str]]:
    """The entered fields, cleaned, and what is wrong with them (empty when they can be saved)."""
    f = {name: _clean(form.get(name), limit) for name, limit in _LIMITS.items()}
    f["deadline_date"] = _clean(form.get("deadline_date"), 10)
    f["deadline_time"] = _clean(form.get("deadline_time"), 5)
    f["deadline_tz"] = _clean(form.get("deadline_tz"), 6)
    errors = []
    if not f["buyer"]:
        errors.append("Enter the buyer's name.")
    parts = urlsplit(f["source_url"]) if f["source_url"] else None
    if parts is None or parts.scheme not in ("http", "https") or not parts.hostname:
        errors.append("Enter the public link to the request, starting with https://.")
    if not f["scope"]:
        errors.append("Enter what the buyer needs (the scope).")
    if f["email"] and not _EMAIL.match(f["email"]):
        errors.append("The proposal email does not look like an email address.")
    if f["deadline_date"]:
        try:
            date.fromisoformat(f["deadline_date"])
        except ValueError:
            errors.append("Enter the deadline date as shown in the date box.")
    if f["deadline_time"]:
        try:
            time.fromisoformat(f["deadline_time"])
        except ValueError:
            errors.append("Enter the deadline time as shown in the time box.")
        if not f["deadline_date"]:
            errors.append("A deadline time needs a deadline date.")
    if f["deadline_tz"] not in {value for value, _ in TIME_ZONES}:
        errors.append("Choose the published time zone from the list.")
    if f["quote"] and (problem := quote_problem(f["quote"])):
        errors.append(problem)
    return f, errors


def _deadline(f: Mapping[str, str]) -> Deadline | None:
    if not f.get("deadline_date"):
        return None
    tz = f.get("deadline_tz") or ""
    label = dict(TIME_ZONES).get(tz, "") if tz else ""
    times = (time.fromisoformat(f["deadline_time"]),) if f.get("deadline_time") else ()
    return Deadline(date.fromisoformat(f["deadline_date"]), times, label, float(tz) if tz else None,
                    f.get("deadline_text") or "")


def to_request(entry: Mapping[str, Any]) -> ProposalRequest:
    """The saved entry as the existing ``ProposalRequest``. A fact counts as confirmed only when the user ticked it."""
    f, confirmed = entry["fields"], entry.get("confirmed") or {}
    src = f["source_url"]

    def ev(name: str, excerpt: str = "") -> Evidence:
        if name in confirmed:
            return Evidence("confirmed", excerpt, src, f"Confirmed by you against the posting at {confirmed[name]}.")
        return Evidence("not_stated", excerpt, src)

    return ProposalRequest(
        key=f"manual-{entry['id']}", buyer=f["buyer"], deliverable=f["scope"], source_url=src,
        proposal_emails=(f["email"],) if f.get("email") else (), contact_evidence_url=src,
        deadline=_deadline(f),
        remote=ev("remote"), project_based=ev("project"),
        direct_proposals=ev("email", f.get("instruction") or ""), solo_eligibility=ev("solo"),
        budget_text=f.get("budget") or "",
        paid_requirements=(f["paid"],) if f.get("paid") else (),
    )


def carried_context(fields: Mapping[str, Any]) -> Context | None:
    """The reviewer context carried from the verified list: EMPTY when there is none (a request typed in by hand, or
    one taken before contexts were carried), None when it cannot be read."""
    return proposal_context.parse(fields.get(CONTEXT_KEY))


def recheck_due(entry: Mapping[str, Any], on: date) -> bool:
    """True when the request carries a recheck date that has arrived on ``on``."""
    context = carried_context(entry["fields"])
    return bool(context and context.recheck and context.recheck.due(on))


def _evidence(fields: Mapping[str, Any]) -> dict[str, str]:
    """The buyer's words for each fact, carried from the verified list (only text values are kept)."""
    raw = fields.get(EVIDENCE_KEY)
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str) and v} if isinstance(raw, dict) else {}


LIST_CHANGED = "The verified list changed since you took this request. Start over and take it again."
FOUND_STALE_DAYS = 7
FOUND_CHANGED = ("The listing you took from a search changed or is no longer saved. Start over, find matches again "
                 "and take the current version.")


def _sources(fields: Mapping[str, Any]) -> dict[str, str]:
    """The page each carried fact's words are on, when it is not the main source (only public http(s) links)."""
    raw = fields.get(SOURCES_KEY)
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)
            and urlsplit(v).scheme in ("http", "https") and urlsplit(v).hostname} if isinstance(raw, dict) else {}


def assess(entry: Mapping[str, Any], on: date, list_changed: bool = False, found_changed: bool = False,
           facts_removed: tuple[str, ...] = (), found_read_on: str = "") -> dict[str, Any]:
    """The existing checks for the entry on ``on``, plus the user's own confirmations, in plain words.
    ``list_changed`` is True when the verified-list record it was taken from is no longer the same (the caller
    compares it with the current list): the request is then held."""
    request = to_request(entry)
    result: Qualification = qualify(request, on)
    f, confirmed = entry["fields"], entry.get("confirmed") or {}
    reasons = []
    if request.deadline is not None and "deadline" not in confirmed:
        reasons.append("Confirm the deadline against the posting.")
    for check in result.problems():
        if check.name == "open_on_replay_date" and check.result == "fail":
            reasons.append("The deadline has passed.")
        elif check.name == "open_on_replay_date" and request.deadline is not None:
            reasons.append("The deadline is today in some time zones, so it may already have closed.")
        elif check.name == "deadline_clear" and request.deadline is not None:
            reasons.append(check.reason)
        elif check.name == "open_on_replay_date":
            reasons.append("No deadline is listed.")
        elif check.name == "direct_proposals" and "email" not in confirmed:
            reasons.append("Confirm that the buyer's submission instruction names this email for proposals.")
        elif check.name == "contact_evidence":
            if not f.get("email"):
                reasons.append("No proposal email is listed.")
            elif not f.get("instruction"):
                reasons.append("Paste the buyer's exact submission instruction that names the email.")
            elif not names_address(f["instruction"].lower(), f["email"].lower()):
                reasons.append(f"The submission instruction you entered does not name {f['email']}.")
            elif "email" in confirmed:
                reasons.append(check.reason)   # e.g. a marketplace listing is not permission to email
        elif check.name in ("fully_remote", "project_based", "solo_eligible"):
            key = {"fully_remote": "remote", "project_based": "project", "solo_eligible": "solo"}[check.name]
            reasons.append("Confirm: " + CONFIRMATIONS[key][0].lower() + CONFIRMATIONS[key][1:])
        elif check.name == "response_free":
            reasons.append("Responding requires paying a second service, so this request is excluded.")
        elif check.name != "deadline_clear":
            reasons.append(check.reason)
    # Needs review here even where the shared checks pass (2026-12-17, review). The checks pass "free to respond" when
    # no paid requirement was entered; a blank field is not evidence, so the user confirms it (a paid requirement they
    # entered still excludes the request, above). A deadline needs its published time zone and cutoff time, never
    # assumed. A quote must be one the writer shows intact, confirmed against the posting.
    held = []
    if "free" not in confirmed and not request.paid_requirements:
        held.append("Confirm: " + CONFIRMATIONS["free"][0].lower() + CONFIRMATIONS["free"][1:])
    if request.deadline is not None and not f.get("deadline_tz"):
        held.append("No time zone is entered for the deadline. Solwise does not assume one: start over and choose the "
                    "time zone the posting states.")
    if request.deadline is not None and not f.get("deadline_time"):
        held.append("No submission cutoff time is entered. Solwise does not assume one: start over and enter the time "
                    "the posting gives.")
    # The buyer's required subject is used exactly as written (2026-12-18): one the copy checks would refuse or
    # rewrite holds the request with the checks' own reasons; it is never shortened or let through.
    if f.get("subject_instruction") and not f.get("subject"):   # 2026-12-19 (review): asked for, not read exactly
        held.append(f'The posting asks for a specific email subject, but it could not be read exactly: '
                    f'"{f["subject_instruction"]}" Solwise never writes another subject in its place, so drafting stays '
                    "held. Check the posting.")
    for problem in subject_problems(f["subject"]) if f.get("subject") else ():
        held.append(f"The buyer's required subject fails a copy check: {problem} Solwise does not change the buyer's "
                    "subject, so check the posting.")
    if f.get("quote") and (problem := quote_problem(f["quote"])):
        held.append(problem + " Start over to change it.")
    elif f.get("quote") and "quote" not in confirmed:
        held.append("Confirm: " + CONFIRMATIONS["quote"][0].lower() + CONFIRMATIONS["quote"][1:])
    # The reviewer context carried from the verified list (2026-12-18). It is the reviewer's reading, not the buyer's
    # words: an unresolved caveat keeps its fact from counting even when ticked, and a due recheck needs the user's
    # renewed review, made on or after its date. A context that cannot be read holds the request rather than vanish.
    if list_changed:
        held.append(LIST_CHANGED)
    if found_changed:
        held.append(FOUND_CHANGED)
    if found_read_on:   # 2026-12-19: evidence read by a search too long ago to rely on
        held.append(f"The listing was last read on {found_read_on}, more than {FOUND_STALE_DAYS} days ago. Start over "
                    "and find matches again so it is read afresh.")
    for text in facts_removed:   # the approved facts the match relied on (2026-12-19)
        held.append(f'An approved fact this match relied on is no longer approved: "{text}" Start over and find '
                    "matches again, or approve it again first.")
    context = carried_context(f)
    if context is None:
        held.append("The reviewer notes carried from the verified list could not be read, so this request is held. "
                    "Start over and take it from the list again.")
        context = EMPTY
    for caveat in context.unresolved():
        fact = CONFIRMATIONS[caveat.applies_to]
        held.append(f"Not established: {fact[0].lower() + fact[1:]} The verified list's reviewer notes say: "
                    f"{caveat.note} That is the reviewer's reading, not the buyer's words, so your tick does not settle "
                    "it. Drafting stays held until the list records the buyer's own words; then Start over and "
                    "take it again.")
    recheck = context.recheck
    due = bool(recheck and recheck.due(on))
    if recheck and due and not proposal_context.rechecked(confirmed.get("recheck"), recheck):
        held.append(f"A recheck was due on {recheck.when()}: {recheck.reason} Open the source again, review this "
                    "request against it, then tick the recheck confirmation.")
    reasons += held
    status = "needs_review" if result.status == "qualified" and held else result.status
    may_draft = result.may_draft and "deadline" in confirmed and not held
    when = f"{on.strftime('%b')} {on.day}, {on.year}"
    opened = next(c for c in result.checks if c.name == "open_on_replay_date").result
    # Where the deadline came from (2026-12-18): a request taken from the verified list was not typed in by the user.
    origin = ("the deadline verified on the list" if f.get("added_from") == "verified_list"
              else "the deadline you entered")
    open_label = {"pass": f"Open on {when} in every time zone (from {origin}; not checked live)",
                  "fail": f"Closed by {when}"}.get(opened, "")
    return {"request": request, "status": status, "may_draft": may_draft, "reasons": reasons,
            "open_label": open_label,
            # what the checks read (date, time, zone), apart from the buyer's own words, so both can be compared
            "deadline": replace(request.deadline, text="").shown() if request.deadline is not None else NOT_LISTED,
            "deadline_words": f.get("deadline_text") or "",
            "budget": request.budget_text or NOT_LISTED,
            "context": context, "recheck_due": due, "evidence": _evidence(f), "evidence_sources": _sources(f)}


class ManualRequestStore:
    """One manually entered request per owner, with the user's confirmations. Nothing else is kept here."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = path
        with closing(self._open()) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS manual_requests (owner_id TEXT PRIMARY KEY "
                         "CHECK (length(owner_id) > 0), request_id TEXT NOT NULL, fields TEXT NOT NULL, "
                         "confirmed TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL)")

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    @staticmethod
    def _owner(owner: str) -> str:
        if not isinstance(owner, str) or not owner:
            raise ValueError("An owner id is required.")
        return owner

    def get(self, owner: str) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT * FROM manual_requests WHERE owner_id = ?", (self._owner(owner),)).fetchone()
        if row is None:
            return None
        return {"id": row["request_id"], "fields": json.loads(row["fields"]),
                "confirmed": json.loads(row["confirmed"] or "{}"), "created_at": row["created_at"]}

    def add(self, owner: str, fields: Mapping[str, str]) -> bool:
        """Save the owner's one request. False (nothing changed) when they already have one."""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with closing(self._open()) as conn:
            cur = conn.execute("INSERT OR IGNORE INTO manual_requests (owner_id, request_id, fields, created_at) "
                               "VALUES (?, ?, ?, ?)",
                               (self._owner(owner), secrets.token_hex(6), json.dumps(dict(fields)), now))
        return cur.rowcount == 1

    def confirm(self, owner: str, request_id: str, ticked: set[str]) -> bool:
        """Record exactly the ticked confirmations on the request ``request_id``, each with the time it was first
        confirmed. False (nothing changed) when the owner's request is no longer that one: a confirmation made against
        one posting never lands on another."""
        entry = self.get(owner)
        if entry is None or entry["id"] != request_id:
            return False
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        kept = {name: entry["confirmed"].get(name) or now for name in CONFIRMATIONS if name in ticked}
        with closing(self._open()) as conn:
            cur = conn.execute("UPDATE manual_requests SET confirmed = ? WHERE owner_id = ? AND request_id = ?",
                               (json.dumps(kept), self._owner(owner), request_id))
        return cur.rowcount == 1

    def delete(self, owner: str, request_id: str) -> bool:
        """Remove the owner's request only if it is still ``request_id`` (Start over). False when it is not."""
        with closing(self._open()) as conn:
            cur = conn.execute("DELETE FROM manual_requests WHERE owner_id = ? AND request_id = ?",
                               (self._owner(owner), request_id))
        return cur.rowcount == 1

    def delete_owner(self, owner: str) -> None:
        with closing(self._open()) as conn:
            conn.execute("DELETE FROM manual_requests WHERE owner_id = ?", (self._owner(owner),))
