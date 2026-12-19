"""Search and match for proposal requests (2026-12-19): saved requests first, curated sources second, the wider web last.

Everything here is deterministic: no AI call, no paid call. A search runs only when the user presses Find matches.

What a match is built from
- The signed-in owner's own approved sender facts (typed on Leads or approved from the résumé) and their confirmed
  declared service (``Capabilities.from_sender``). A pending, rejected or removed excerpt never becomes an approved
  fact, and another owner's facts are never read: the caller passes this owner's sender record only.
- A candidate request (``Candidate``): a record on the verified list, a request this owner saved from an earlier search,
  or one read from a curated source or a web result (``proposal_sources``). Each fact keeps its own source, excerpt and
  check time.

Two separate answers per candidate
- Skill fit (``fit``): which approved facts share skill or deliverable terms with the request. Generic words
  ("consultant", "services", "nonprofit", ...) score nothing, so they can never carry a match; a shared phrase of two
  terms counts more than a single term. Each reason quotes the approved fact exactly as approved.
- Eligibility (``eligibility``): the structured checks, read before any scoring and never overridden by fit. A
  deadline that has passed, an unresolved caveat, no buyer-designated proposal email or a required paid service
  blocks the request; a location restriction, a due recheck, missing or conflicting evidence leave it Needs review.
  Only a request with nothing blocking and nothing to review counts as qualifying.

The search (``find_matches``) runs the stages in order and stops once ``target`` qualifying matches are found
(``DEFAULT_TARGET``, five, or ``GAMBIT_PROPOSAL_MATCH_TARGET``). A stage that is unavailable (no provider configured)
or fails is reported with its reason, and the results of earlier stages are kept. Results are deduplicated by buyer
and posting identity across stages.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from gambit.outreach.proposal_context import EMPTY, Context
from gambit.outreach.proposal_manual import to_request
from gambit.outreach.proposal_requests import names_address, qualify
from gambit.outreach.textrules import content_tokens

__all__ = ["DEFAULT_TARGET", "Capabilities", "Candidate", "Fact", "Match", "Outcome", "StageReport",
           "StageUnavailable", "eligibility", "find_matches", "fit", "identity", "target_count"]

DEFAULT_TARGET = 5
# Words that say nothing about a skill or deliverable: shared alone, they never make a match.
GENERIC = frozenset("""
consultant consultants consulting consultancy services service work works working project projects nonprofit nonprofits
non-profit organization organizations organisation organisations proposal proposals request requests rfp rfps support
provide provides providing help helping team teams experience experienced years year new including include based
seeking seeks looking qualified successful client clients partner partners partnership program programs programme
staff board community communities firm firms individual individuals contractor contractors scope deliverables
""".split())
ORDER = {"qualifying": 0, "needs_review": 1, "blocked": 2}


def target_count() -> int:
    """The configured number of qualifying matches to look for (1 to 25; DEFAULT_TARGET when unset or invalid)."""
    raw = os.environ.get("GAMBIT_PROPOSAL_MATCH_TARGET", "")
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 25 else DEFAULT_TARGET


def _terms(text: str) -> set[str]:
    return {t for t in content_tokens(text) if t not in GENERIC and len(t) > 2}


def _phrases(text: str) -> set[str]:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower())]
    return {f"{a} {b}" for a, b in zip(words, words[1:]) if a not in GENERIC and b not in GENERIC
            and len(a) > 2 and len(b) > 2 and a in content_tokens(a) and b in content_tokens(b)}


# --------------------------------------------------------------------------------------------- capabilities
@dataclass(frozen=True)
class ApprovedFact:
    id: str
    text: str          # exactly as approved
    source: str        # "resume" or "typed"


@dataclass(frozen=True)
class Capabilities:
    facts: tuple[ApprovedFact, ...]
    service: str = ""  # the confirmed declared service, or ""

    @staticmethod
    def from_sender(sender: Mapping[str, Any] | None) -> "Capabilities":
        """This owner's approved facts and confirmed service. Anything not approved is left out."""
        if not sender:
            return Capabilities(())
        facts = tuple(ApprovedFact(str(f.get("id") or ""), str(f["text"]), "resume" if f.get("source") == "resume"
                                   else "typed")
                      for f in sender.get("facts") or []
                      if isinstance(f, dict) and f.get("approved") is True and isinstance(f.get("text"), str)
                      and f["text"].strip())
        profile = sender.get("profile") if isinstance(sender.get("profile"), dict) else {}
        service = str(profile.get("service") or "").strip() if profile.get("confirmed") is True else ""
        return Capabilities(facts, service)

    def __bool__(self) -> bool:
        return bool(self.facts or self.service)

    def queries(self, limit: int = 4) -> list[str]:
        """Focused search phrases from the approved capabilities (most specific first), for curated and web search."""
        seen: list[str] = []
        for text in ([self.service] if self.service else []) + [f.text for f in self.facts]:
            phrases = sorted(_phrases(text), key=lambda p: (-len(p), p))
            for p in phrases[:2] or sorted(_terms(text))[:1]:
                if p not in seen:
                    seen.append(p)
        return seen[:limit]


# --------------------------------------------------------------------------------------------- candidates
@dataclass(frozen=True)
class Fact:
    text: str          # the buyer's words, exactly as found
    source: str        # the page they are on
    checked_at: str = ""


@dataclass(frozen=True)
class Candidate:
    key: str
    origin: str                       # "list" | "saved" | "curated" | "web"
    fields: dict[str, Any]            # Phase 2 form fields (buyer, scope, source_url, email, instruction, deadline...)
    evidence: dict[str, Fact]         # remote, solo, project, free, geography: the buyer's words with their source
    version: str
    context: Context = EMPTY
    missing: tuple[str, ...] = ()     # facts the posting did not show
    conflicts: tuple[str, ...] = ()   # facts the posting showed in two ways
    source_name: str = ""             # the curated source or search that found it
    notes: tuple[str, ...] = ()       # other things to review (for example: read on a listing page)

    @property
    def buyer(self) -> str:
        return str(self.fields.get("buyer") or "")


def identity(c: Candidate) -> str:
    """Buyer and posting identity, for deduplication across stages: the buyer's name with the posting address (host and
    path), or with the proposal email and deadline date when no address is known."""
    buyer = " ".join(re.findall(r"[a-z0-9]+", c.buyer.lower()))
    url = str(c.fields.get("source_url") or "")
    parts = urlsplit(url) if url else None
    where = (f"{(parts.hostname or '').removeprefix('www.')}{parts.path.rstrip('/')}" if parts and parts.hostname
             else f"{str(c.fields.get('email') or '').lower()}|{c.fields.get('deadline_date') or ''}")
    return f"{buyer}|{where}"


def version_of(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def from_verified(v: Any) -> Candidate:
    """A record on the verified list as a candidate: its buyer words keep their per-fact source (or the main one)."""
    main = str(v.fields.get("source_url") or "")
    evidence = {name: Fact(text, v.sources.get(name) or main, v.verified_on) for name, text in v.evidence.items()}
    return Candidate(v.key, "list", v.handoff(), evidence, v.version, v.context, source_name="Verified list")


def saved_stage(load_catalog: Callable[[], Any], load_saved: Callable[[], Iterable[Candidate]]) -> Stage:
    """Stage 1: the verified list, then this owner's requests saved from earlier searches. Nothing is fetched."""
    def run(caps: Capabilities, on: date) -> list[Candidate]:
        catalog = load_catalog()
        if getattr(catalog, "unreadable", False):
            raise RuntimeError("the verified list could not be read")
        return [from_verified(v) for v in catalog.requests] + list(load_saved())
    return ("saved", "Saved requests", run)


# --------------------------------------------------------------------------------------------- fit and eligibility
@dataclass(frozen=True)
class Reason:
    fact: ApprovedFact
    shared: tuple[str, ...]           # the skill or deliverable terms both share (phrases first)


def fit(c: Candidate, caps: Capabilities) -> tuple[int, list[Reason], tuple[str, ...]]:
    """(score, reasons, service terms): which approved facts share skill or deliverable terms with the request."""
    request = " ".join(str(x) for x in (c.fields.get("scope"), c.fields.get("quote"),
                                        getattr(c.evidence.get("project"), "text", "")) if x)
    terms, phrases = _terms(request), _phrases(request)
    reasons: list[Reason] = []
    score = 0
    for f in caps.facts:
        both_phrases = sorted(phrases & _phrases(f.text))
        both_terms = sorted((terms & _terms(f.text)) - {w for p in both_phrases for w in p.split()})
        if both_phrases or both_terms:
            reasons.append(Reason(f, tuple(both_phrases + both_terms)))
            score += 3 * len(both_phrases) + len(both_terms)
    service = tuple(sorted((phrases & _phrases(caps.service)) | (terms & _terms(caps.service)))) if caps.service else ()
    score += 2 * len(service)
    reasons.sort(key=lambda r: -len(r.shared))
    return score, reasons, service


@dataclass(frozen=True)
class Eligibility:
    status: str                       # qualifying | needs_review | blocked
    blockers: tuple[str, ...]
    review: tuple[str, ...]           # unresolved requirements, in plain words


def eligibility(c: Candidate, on: date) -> Eligibility:
    """The structured checks for ``c`` on ``on``: never affected by skill fit."""
    blockers: list[str] = []
    review: list[str] = []
    try:
        result = qualify(to_request({"id": c.key, "fields": c.fields, "confirmed": {}}), on)
        checks = {x.name: x for x in result.checks}
    except (KeyError, TypeError, ValueError):
        return Eligibility("blocked", ("The request's details could not be read.",), ())
    opened, clear = checks.get("open_on_replay_date"), checks.get("deadline_clear")
    if opened is not None and opened.result == "fail":
        blockers.append("The deadline has passed.")
    elif opened is not None and opened.result == "review":
        review.append(opened.reason)
    if clear is not None and clear.result == "review" and (opened is None or clear.reason != opened.reason):
        review.append(clear.reason)
    email, instruction = str(c.fields.get("email") or ""), str(c.fields.get("instruction") or "")
    if not (email and instruction and names_address(instruction, email)):   # the buyer's own words must name it
        blockers.append("No proposal email designated by the buyer was found.")
    if (free := checks.get("response_free")) is not None and free.result == "fail":
        blockers.append("Responding requires paying for another service.")
    for caveat in c.context.unresolved():
        blockers.append(f"Unresolved caveat: {caveat.note}")
    for place in c.context.locations:
        if place.kind == "restriction":
            review.append(f'Location restriction to confirm: "{place.buyer_words}"')
    if c.context.recheck and c.context.recheck.due_on(on):
        review.append(f"A recheck is due: {c.context.recheck.reason}")
    for name in ("remote", "solo", "project"):
        if name not in c.evidence and name not in c.missing:
            review.append(_MISSING[name])
    review += [_MISSING[m] for m in c.missing if m in _MISSING]
    review += [f"The posting describes this in two ways: {x}" for x in c.conflicts]
    review += list(c.notes)
    status = "blocked" if blockers else "needs_review" if review else "qualifying"
    return Eligibility(status, tuple(dict.fromkeys(blockers)), tuple(dict.fromkeys(review)))


_MISSING = {"remote": "The posting does not show that the work is fully remote.",
            "solo": "The posting does not show that an individual consultant may apply.",
            "project": "The posting does not show a defined project.",
            "email": "The posting does not show a proposal email designated by the buyer.",
            "deadline": "The posting does not show a deadline with its time and time zone.",
            "free": "The posting does not show whether responding requires a paid service."}


# --------------------------------------------------------------------------------------------- the search
class StageUnavailable(Exception):
    """A stage that cannot run here (for example no search provider is configured); its message says why."""


@dataclass(frozen=True)
class StageReport:
    name: str
    label: str
    status: str                       # ran | skipped | unavailable | failed
    found: int = 0                    # candidates returned
    new: int = 0                      # candidates not already found by an earlier stage
    note: str = ""


@dataclass(frozen=True)
class Match:
    candidate: Candidate
    score: int
    reasons: tuple[Reason, ...]
    service_terms: tuple[str, ...]
    eligibility: Eligibility
    stage: str


@dataclass
class Outcome:
    matches: list[Match] = field(default_factory=list)
    stages: list[StageReport] = field(default_factory=list)
    target: int = DEFAULT_TARGET
    no_capabilities: bool = False

    @property
    def qualifying(self) -> int:
        return sum(1 for m in self.matches if m.eligibility.status == "qualifying")


Stage = tuple[str, str, Callable[[Capabilities, date], Iterable[Candidate]]]


def find_matches(caps: Capabilities, stages: list[Stage], *, on: date, target: int | None = None) -> Outcome:
    """Run ``stages`` in order until ``target`` qualifying matches are found. Only candidates that share a skill or
    deliverable term with the approved capabilities are kept; eligibility is read first and decides the order."""
    out = Outcome(target=target or target_count())
    if not caps:
        out.no_capabilities = True
        out.stages = [StageReport(name, label, "skipped", note="No approved facts or confirmed service to match.")
                      for name, label, _ in stages]
        return out
    seen: dict[str, str] = {}   # identity -> the origin of the copy kept
    for name, label, run in stages:
        if out.qualifying >= out.target:
            out.stages.append(StageReport(name, label, "skipped",
                                          note=f"Already {out.qualifying} qualifying matches (target {out.target})."))
            continue
        try:
            found = list(run(caps, on))
        except StageUnavailable as stop:
            out.stages.append(StageReport(name, label, "unavailable", note=str(stop)))
            continue
        except Exception as error:   # a failing stage never loses earlier results
            out.stages.append(StageReport(name, label, "failed", note=f"This search stage failed ({type(error).__name__})."))
            continue
        new = 0
        for c in found:
            who = identity(c)
            if who in seen:
                # A fresh read replaces this owner's saved copy of the same posting (2026-12-18), so a saved copy
                # never hides what the posting says now. A list record or another fresh read is kept as found first.
                if seen[who] != "saved" or c.origin in ("saved", "list"):
                    continue
                out.matches = [m for m in out.matches if identity(m.candidate) != who]
            seen[who] = c.origin
            new += 1
            score, reasons, service = fit(c, caps)
            if score <= 0:
                continue
            out.matches.append(Match(c, score, tuple(reasons), service, eligibility(c, on), name))
        out.stages.append(StageReport(name, label, "ran", len(found), new))
    out.matches.sort(key=lambda m: (ORDER[m.eligibility.status], -m.score, m.candidate.buyer))
    return out


# --------------------------------------------------------------------------------------------- results and handoff
FOUND_KEY, FOUND_VERSION, MATCH_FACTS = "found_key", "found_version", "match_facts"
_FORM_FIELDS = ("buyer", "source_url", "scope", "budget", "deadline_text", "email", "instruction", "quote", "paid",
                "deadline_date", "deadline_time", "deadline_tz")


def to_payload(out: Outcome, checked_at: str) -> dict[str, Any]:
    """The outcome as plain data for the page (kept as this owner's last search). Taking a match re-reads its record:
    nothing here is trusted when a request is taken."""
    return {"checked_at": checked_at, "target": out.target, "qualifying": out.qualifying,
            "no_capabilities": out.no_capabilities,
            "stages": [{"name": s.name, "label": s.label, "status": s.status, "found": s.found, "new": s.new,
                        "note": s.note} for s in out.stages],
            "matches": [{"key": m.candidate.key, "origin": m.candidate.origin, "version": m.candidate.version,
                         "buyer": m.candidate.buyer, "scope": m.candidate.fields.get("scope", ""),
                         "source_url": m.candidate.fields.get("source_url", ""),
                         "deadline_text": m.candidate.fields.get("deadline_text", ""),
                         "email": m.candidate.fields.get("email", ""), "source_name": m.candidate.source_name,
                         "stage": m.stage, "score": m.score, "status": m.eligibility.status,
                         "blockers": list(m.eligibility.blockers), "review": list(m.eligibility.review),
                         "reasons": [{"text": r.fact.text, "shared": list(r.shared), "source": r.fact.source}
                                     for r in m.reasons],
                         "service_terms": list(m.service_terms),
                         "evidence": {k: {"text": v.text, "source": v.source, "checked_at": v.checked_at}
                                      for k, v in m.candidate.evidence.items()}}
                        for m in out.matches]}


def found_handoff(c: Candidate, caps: Capabilities) -> dict[str, Any]:
    """The Phase 2 fields for a request found by a search: the form fields exactly as read, the buyer's words per fact
    with each fact's own page, the found record's key and version (server-owned) and the approved facts that matched."""
    fields = {k: str(c.fields.get(k) or "") for k in _FORM_FIELDS}
    _, reasons, _ = fit(c, caps)
    return {**fields, "added_from": c.origin if c.origin != "saved" else "search",
            "posting_evidence": {k: v.text for k, v in c.evidence.items()},
            "evidence_sources": {k: v.source for k, v in c.evidence.items()},
            **({"found_via": str(c.fields["found_via"])} if c.fields.get("found_via") else {}),
            FOUND_KEY: c.key, FOUND_VERSION: c.version, MATCH_FACTS: [r.fact.text for r in reasons][:3]}


def facts_no_longer_approved(fields: Mapping[str, Any], caps: Capabilities) -> list[str]:
    """The approved facts a taken match relied on that are no longer approved, exactly as they were (2026-12-19)."""
    cited = fields.get(MATCH_FACTS)
    if not isinstance(cited, list):
        return []
    current = {f.text for f in caps.facts}
    return [t for t in cited if isinstance(t, str) and t not in current]
