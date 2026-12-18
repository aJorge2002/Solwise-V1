"""Published proposal requests (2026-12-15): what a buyer's own RFP, ToR or call for proposals shows, offline.

A request is something a buyer published to invite proposals (an RFP, terms of reference, a request for quotation). Each
``ProposalRequest`` keeps the buyer's own words as evidence, with the link they came from. Nothing is fetched here.

``lead_card`` is what the user sees: buyer, deliverable, budget, the deadline in its published time zone (a missing budget
or deadline shows "Not listed", 2026-12-17), the request link, the email the buyer designated for proposals and the
requirements that matter to a solo operator (firm registration, licences, insurance, location preferences), each kept as
published.

Direct-proposal permission (2026-12-17): an email counts as designated for proposals only when the buyer's own
submission instruction (the confirmed ``direct_proposals`` excerpt) names that exact address, and that instruction does
not come from a freelance marketplace listing. A generic business inbox listed elsewhere, a marketplace listing link or
the request link alone is never permission to email a proposal. A request that requires paying a second service to
respond (a paid tender portal, bid credits, a membership) is excluded.

``qualify`` decides, for a fixed replay date, whether the request may advance to a draft. Every check needs explicit
evidence; anything missing or conflicting is "review", never a pass:
- open on the replay date in every time zone (a date-only deadline means the end of that day, the earliest reading);
- one clear cutoff (two different published times are a conflict);
- fully remote; project based; accepts direct proposals (by email, from the buyer's own instructions);
- open to a solo operator (an individual may apply and no firm-only registration is required);
- free to respond: no paid second service is required (a published one fails the check and excludes the request);
- an email the buyer designated for proposals, with the link it came from.
A replayed fixture is open "on the replay date" only: ``currently_open`` is always unknown, because nothing here checks
the live page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

__all__ = ["CHECKS", "Check", "Deadline", "Evidence", "NOT_LISTED", "ProposalRequest", "Qualification",
           "designated_emails", "lead_card", "names_address", "qualify"]

NOT_LISTED = "Not listed"
UNLISTED_BUDGET = NOT_LISTED
EVIDENCE_STATES = ("confirmed", "not_stated", "conflicting", "not_open")
CHECKS = ("open_on_replay_date", "deadline_clear", "fully_remote", "project_based", "direct_proposals", "solo_eligible",
          "response_free", "contact_evidence")
# Freelance marketplaces: an instruction read on one of their listings is never permission to email (their rules route
# proposals through the platform).
MARKETPLACE_HOSTS = frozenset({"freelancer.com", "upwork.com", "fiverr.com", "peopleperhour.com", "guru.com"})
_EARLIEST_OFFSET, _LATEST_OFFSET = timedelta(hours=14), timedelta(hours=-12)   # the world's time zone range


@dataclass(frozen=True)
class Evidence:
    """One fact as the buyer published it. ``state`` is one of ``EVIDENCE_STATES``; ``excerpt`` is their words."""

    state: str
    excerpt: str = ""
    url: str = ""
    note: str = ""

    def __post_init__(self) -> None:
        if self.state not in EVIDENCE_STATES:
            raise ValueError(f"evidence state is one of {', '.join(EVIDENCE_STATES)}")


@dataclass(frozen=True)
class Deadline:
    """The published closing date. ``times`` are the published cutoff times (none for a date-only deadline; two
    different ones are a conflict). ``utc_offset_hours`` is the published zone's offset, or None when no zone is given."""

    day: date
    times: tuple[time, ...] = ()
    tz_label: str = ""
    utc_offset_hours: float | None = None
    text: str = ""

    @property
    def conflicting(self) -> bool:
        return len(set(self.times)) > 1

    def window(self) -> tuple[datetime, datetime]:
        """The earliest and latest moment (UTC) the deadline could mean, given what was published."""
        offsets = ([timedelta(hours=self.utc_offset_hours)] if self.utc_offset_hours is not None
                   else [_EARLIEST_OFFSET, _LATEST_OFFSET])
        cutoffs = self.times or (time(23, 59, 59),)   # a date-only deadline: the end of that day
        moments = [datetime.combine(self.day, t, tzinfo=timezone.utc) - off for t in cutoffs for off in offsets]
        return min(moments), max(moments)

    def shown(self) -> str:
        when = f"{self.day.strftime('%b')} {self.day.day}, {self.day.year}"
        if self.text:
            return self.text
        if self.conflicting:
            return f"{when}, conflicting cutoff times published"
        if not self.times and not self.tz_label:
            return f"{when} (no time or time zone published)"
        clock = ", ".join(_clock(t) for t in self.times)
        return ", ".join(x for x in (when, f"{clock} {self.tz_label}".strip()) if x)


def _clock(t: time) -> str:
    hour = t.hour % 12 or 12
    minute = f":{t.minute:02d}" if t.minute else ""
    return f"{hour}{minute} {'a.m.' if t.hour < 12 else 'p.m.'}"


@dataclass(frozen=True)
class ProposalRequest:
    """A published request, with the evidence behind every field. Budget: ``budget_max`` when the buyer posted an amount
    or cap, else None ("Not listed"); ``quote_instructions`` is how they ask to be quoted. ``deadline`` is None when none
    was published ("Not listed"). ``proposal_emails`` are the addresses the request publishes; only those its submission
    instruction names are designated for proposals (``designated_emails``). ``paid_requirements`` are the buyer's words
    requiring a paid second service to respond (2026-12-17); any one excludes the request."""

    key: str
    buyer: str
    deliverable: str
    source_url: str
    proposal_emails: tuple[str, ...]
    contact_evidence_url: str
    deadline: Deadline | None
    remote: Evidence
    project_based: Evidence
    direct_proposals: Evidence
    solo_eligibility: Evidence
    budget_max: int | None = None
    budget_currency: str = ""
    quote_instructions: str = ""
    subject_line: str = ""
    submission_steps: tuple[str, ...] = ()
    solo_requirements: tuple[str, ...] = ()
    reference: str = ""
    notes: tuple[str, ...] = field(default=())
    paid_requirements: tuple[str, ...] = ()
    budget_text: str = ""   # 2026-12-17 (Phase 2): a budget as posted, in the buyer's words, when not an amount


@dataclass(frozen=True)
class Check:
    name: str
    result: str          # pass | review | fail
    reason: str
    excerpt: str = ""
    url: str = ""


@dataclass(frozen=True)
class Qualification:
    key: str
    status: str          # qualified | needs_review | closed | excluded (a paid second service is required)
    checks: tuple[Check, ...]
    replay_date: date

    @property
    def currently_open(self) -> None:
        """Always unknown: a replayed request is never counted as open now."""
        return None

    @property
    def open_label(self) -> str:
        opened = next(c for c in self.checks if c.name == "open_on_replay_date")
        when = f"{self.replay_date.strftime('%b')} {self.replay_date.day}, {self.replay_date.year}"
        if opened.result == "pass":
            return f"Open on {when} (replayed; not checked live)"
        if opened.result == "fail":
            return f"Closed by {when} (replayed)"
        return f"May have closed on {when} in some time zones (replayed)"

    @property
    def may_draft(self) -> bool:
        return self.status == "qualified"

    def problems(self) -> tuple[Check, ...]:
        return tuple(c for c in self.checks if c.result != "pass")


def _host(url: str) -> str:
    from urllib.parse import urlsplit
    try:
        host = (urlsplit(url.strip()).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _from_marketplace(url: str) -> bool:
    host = _host(url)
    return any(host == m or host.endswith("." + m) for m in MARKETPLACE_HOSTS)


def designated_emails(request: ProposalRequest) -> tuple[str, ...]:
    """The published emails the buyer's own submission instruction names for proposals, in published order.

    Needs a confirmed ``direct_proposals`` excerpt that names the complete address (case ignored), with a source link
    that is not a freelance marketplace listing. The address must stand on its own: one inside a longer local part
    ("grantsinfo@...") or domain ("...example.org") does not count; sentence punctuation after it does (2026-12-17).
    Anything else (an inbox listed only elsewhere, a marketplace listing, the request link alone) designates nothing."""
    instruction = request.direct_proposals
    source = instruction.url.strip() or request.contact_evidence_url.strip()
    if (instruction.state != "confirmed" or not source or not request.contact_evidence_url.strip()
            or _from_marketplace(source) or _from_marketplace(request.contact_evidence_url)):
        return ()
    words = instruction.excerpt.lower()
    return tuple(e for e in request.proposal_emails if "@" in e and names_address(words, e.strip().lower()))


def names_address(words: str, address: str) -> bool:
    """True when ``words`` contain ``address`` as a whole address: not preceded by a local-part character and not
    followed by more of an address (a letter, digit, hyphen, or a dot that continues the domain)."""
    return re.search(r"(?<![\w.+%'-])" + re.escape(address) + r"(?![\w-]|\.[\w-]|@)", words) is not None


def lead_card(request: ProposalRequest) -> dict[str, object]:
    """What the user sees for one request: every field with the link it came from, requirements as published.
    ``proposal_emails`` are only the addresses designated for proposals; ``proposal_email`` is the shown text."""
    if request.budget_max is not None:
        budget = f"Up to {request.budget_currency} {request.budget_max:,}".replace("  ", " ")
    else:
        budget = request.budget_text or NOT_LISTED
    designated = designated_emails(request)
    return {
        "buyer": request.buyer,
        "deliverable": request.deliverable,
        "budget": budget,
        "quote_instructions": request.quote_instructions,
        "deadline": request.deadline.shown() if request.deadline is not None else NOT_LISTED,
        "request_link": request.source_url,
        "proposal_emails": list(designated),
        "proposal_email": ", ".join(designated) or NOT_LISTED,
        "proposal_email_evidence": request.direct_proposals.excerpt if designated else "",
        "paid_requirements": list(request.paid_requirements),
        "contact_evidence_url": request.contact_evidence_url,
        "reference": request.reference,
        "subject_line": request.subject_line,
        "submission_steps": list(request.submission_steps),
        "solo_requirements": list(request.solo_requirements),
    }


def _evidence_check(name: str, ev: Evidence, missing: str) -> Check:
    if ev.state == "confirmed":
        return Check(name, "pass", "Confirmed by the buyer's own words.", ev.excerpt, ev.url)
    reasons = {"not_stated": missing,
               "conflicting": "The buyer's words conflict" + (f": {ev.note}" if ev.note else "."),
               "not_open": ev.note or "The request is not open to this applicant."}
    return Check(name, "review", reasons[ev.state], ev.excerpt, ev.url)


def qualify(request: ProposalRequest, replay_date: date) -> Qualification:
    """Every check for ``request`` on ``replay_date``. A failed open check closes it; anything else not passing means
    review. Only a request whose every check passes may advance to drafting."""
    replay_start = datetime.combine(replay_date, time(0, 0), tzinfo=timezone.utc) - _EARLIEST_OFFSET
    replay_end = datetime.combine(replay_date, time(23, 59, 59), tzinfo=timezone.utc) - _LATEST_OFFSET
    if request.deadline is None:
        opened = Check("open_on_replay_date", "review", "No deadline is listed, so it cannot be shown open.", NOT_LISTED,
                       request.source_url)
        clear = Check("deadline_clear", "review", "No deadline is listed.", NOT_LISTED, request.source_url)
    else:
        opened, clear = _deadline_checks(request, request.deadline, replay_start, replay_end)
    designated = designated_emails(request)
    contact = Check("contact_evidence", "pass" if designated else "review",
                    "The buyer's submission instruction names this email for proposals." if designated
                    else "No email the buyer's own submission instruction names for proposals (a generic inbox or a "
                         "marketplace listing is not permission to email).",
                    ", ".join(designated), request.direct_proposals.url or request.contact_evidence_url)
    if request.paid_requirements:
        free = Check("response_free", "fail", "Responding requires paying a second service.",
                     "; ".join(request.paid_requirements), request.source_url)
    else:
        free = Check("response_free", "pass", "No paid second service is published as required to respond.")
    checks = (
        opened,
        clear,
        _evidence_check("fully_remote", request.remote, "The request does not say the work can be done fully remotely."),
        _evidence_check("project_based", request.project_based, "The request does not say it is a defined project."),
        _evidence_check("direct_proposals", request.direct_proposals,
                        "The request does not say it accepts proposals sent directly to the buyer."),
        _evidence_check("solo_eligible", request.solo_eligibility,
                        "The request does not say an individual consultant may apply."),
        free,
        contact,
    )
    if opened.result == "fail":
        status = "closed"
    elif free.result == "fail":
        status = "excluded"
    elif all(c.result == "pass" for c in checks):
        status = "qualified"
    else:
        status = "needs_review"
    return Qualification(request.key, status, checks, replay_date)


def _deadline_checks(request: ProposalRequest, deadline: Deadline, replay_start: datetime,
                     replay_end: datetime) -> tuple[Check, Check]:
    earliest, latest = deadline.window()
    if earliest > replay_end:
        opened = Check("open_on_replay_date", "pass", "The deadline is after the replay date in every time zone.",
                       deadline.shown(), request.source_url)
    elif latest < replay_start:
        opened = Check("open_on_replay_date", "fail", "The deadline passed before the replay date.",
                       deadline.shown(), request.source_url)
    else:
        opened = Check("open_on_replay_date", "review", "The deadline falls on the replay date in some time zones.",
                       deadline.shown(), request.source_url)
    if deadline.conflicting:
        clear = Check("deadline_clear", "review", "The buyer published conflicting cutoff times.",
                      deadline.shown(), request.source_url)
    else:
        clear = Check("deadline_clear", "pass", "One published cutoff.", deadline.shown(), request.source_url)
    return opened, clear
