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

Ranking and duplicates (2026-12-19)
- Results are always grouped by eligibility first (qualifying, Needs review, blocked); a score only orders results
  inside a group and never changes a status, ticks a confirmation, approves an excerpt or starts a draft.
- Inside a group: meaning first when the local semantic model ran (``proposal_semantic``: the request's own words
  against this owner's approved facts, nothing else), then shared words (``fit``), then buyer and key, so ties are
  stable. A request that shares no words is kept only when its meaning is close (``KEEP_SIMILARITY``). When the model
  is missing, off or fails, ranking is by shared words alone and ``Outcome.ranking`` says why.
- Identity is the buyer with the canonical posting address (query kept, tracking parameters, fragment and "www."
  dropped), so two postings that differ only by "?job_id=" stay two. At the same address a buyer name spelled a little
  differently (RapidFuzz, ``BUYER_SAME_POSTING``) is the same posting; at different addresses requests are never
  merged, only flagged as possible duplicates when buyer and title are close and the deadline date is the same.
- Shared words tolerate small spelling differences in long words (``SPELLING_RATIO``). Emails, deadlines, subjects
  and eligibility wording are never compared loosely: the eligibility checks read them exactly as before.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from gambit.outreach.proposal_context import EMPTY, Context
from gambit.outreach.proposal_manual import to_request
from gambit.outreach.proposal_requests import names_address, qualify
from gambit.outreach import proposal_semantic as semantic
from gambit.outreach.textrules import content_tokens

try:   # optional: without it, buyer names and words are compared exactly (2026-12-19)
    from rapidfuzz import fuzz as _fuzz
except ImportError:   # pragma: no cover - exercised by monkeypatching in the tests
    _fuzz = None

__all__ = ["BUYER_SAME_POSTING", "DEFAULT_TARGET", "DUPLICATE_BUYER", "DUPLICATE_TITLE", "SPELLING_RATIO", "Capabilities",
           "Candidate", "Fact", "Match", "Outcome", "Ranking", "StageReport", "StageFailed", "StageResult",
           "StageUnavailable", "canonical_url", "cited_facts", "eligibility", "find_matches", "fit", "identity", "possible_duplicate",
           "request_text", "same_posting", "target_count"]

DEFAULT_TARGET = 5
# RapidFuzz thresholds (0-100), kept high on purpose: similar names alone never make two requests one.
BUYER_SAME_POSTING = 90   # same canonical address: buyer names this close are one posting ("Fund" vs "Fund, Inc.")
DUPLICATE_BUYER = 92      # different addresses: flagged (never merged) when buyer, title and deadline date all agree
DUPLICATE_TITLE = 95      # character similarity of the titles' words: "5-year" and "five-year" are close, while
                          # "strategic plan" and "fundraising plan" (88) or "mentoring" and "tutoring" (92) are not
SPELLING_RATIO = 90       # a word of SPELLING_MIN_LENGTH letters or more spelled this close counts as shared
SPELLING_MIN_LENGTH = 7
# Words that say nothing about a skill or deliverable: shared alone, they never make a match.
GENERIC = frozenset("""
consultant consultants consulting consultancy services service work works working project projects nonprofit nonprofits
non-profit organization organizations organisation organisations proposal proposals request requests rfp rfps support
provide provides providing help helping team teams experience experienced years year new including include based
seeking seeks looking qualified successful client clients partner partners partnership program programs programme
staff board community communities firm firms individual individuals contractor contractors scope deliverables
written report reports document documents business businesses local
""".split())   # 2026-12-19: the last line never shows fit alone ("both say written" was offered as a reason)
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
    # 2026-12-19 (business profiles): the selected services' own rules (delivery, area, exclusions, budget), each
    # checked on its own; empty keeps the checks exactly as before for owners without a profile
    services: tuple[Any, ...] = ()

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


_TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|mc_cid|mc_eid)$", re.I)


def canonical_url(url: str) -> str:
    """The posting address for identity: host without "www.", path without a trailing slash, the query kept (sorted,
    tracking parameters dropped), no scheme or fragment. "" when it is not a web address."""
    parts = urlsplit(str(url or "").strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k)))
    return f"{parts.hostname.lower().removeprefix('www.')}{parts.path.rstrip('/')}" + (f"?{query}" if query else "")


def _buyer_key(c: Candidate) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", c.buyer.lower()))


def _close(a: str, b: str, threshold: int) -> bool:
    return a == b or (_fuzz is not None and bool(a) and bool(b) and _fuzz.token_set_ratio(a, b) >= threshold)


def identity(c: Candidate) -> str:
    """Buyer and posting identity: the buyer's name with the canonical posting address, or with the proposal email and
    deadline date when no address is known."""
    where = canonical_url(str(c.fields.get("source_url") or "")) or \
        f"{str(c.fields.get('email') or '').lower()}|{c.fields.get('deadline_date') or ''}"
    return f"{_buyer_key(c)}|{where}"


def same_posting(a: Candidate, b: Candidate) -> bool:
    """True when ``a`` and ``b`` are one posting: the same canonical address and the same buyer, allowing a small
    spelling difference in the buyer's name. Without an address, the exact identity decides."""
    ua, ub = canonical_url(str(a.fields.get("source_url") or "")), canonical_url(str(b.fields.get("source_url") or ""))
    if ua or ub:
        return ua == ub and _close(_buyer_key(a), _buyer_key(b), BUYER_SAME_POSTING)
    return identity(a) == identity(b)


def possible_duplicate(a: Candidate, b: Candidate) -> bool:
    """True when two requests at different addresses look like one posting listed twice: buyer and title close and
    the same deadline date. Shown to the user only; the two are never merged."""
    day = str(a.fields.get("deadline_date") or "")
    if _fuzz is None or not day or day != str(b.fields.get("deadline_date") or "") or same_posting(a, b):
        return False
    title_a, title_b = (" ".join(re.findall(r"[a-z0-9]+", str(c.fields.get("scope") or "").lower())) for c in (a, b))
    return (_close(_buyer_key(a), _buyer_key(b), DUPLICATE_BUYER) and bool(title_a)
            and (title_a == title_b or _fuzz.ratio(title_a, title_b) >= DUPLICATE_TITLE))


def request_text(c: Candidate) -> str:
    """The request's own words for semantic ranking: the title first, then the buyer's quote and project wording."""
    parts = [c.fields.get("scope"), c.fields.get("quote"), getattr(c.evidence.get("project"), "text", "")]
    return semantic.clip(" ".join(dict.fromkeys(str(x) for x in parts if x)), semantic.MAX_REQUEST_CHARS)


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
        fact_terms = _terms(f.text)
        both_phrases = sorted(phrases & _phrases(f.text))
        both_terms = sorted((terms & fact_terms) - {w for p in both_phrases for w in p.split()})
        both_terms += _spelled(fact_terms - terms, terms - fact_terms)
        if both_phrases or both_terms:
            reasons.append(Reason(f, tuple(both_phrases + both_terms)))
            score += 3 * len(both_phrases) + len(both_terms)
    service = tuple(sorted((phrases & _phrases(caps.service)) | (terms & _terms(caps.service)))) if caps.service else ()
    score += 2 * len(service)
    reasons.sort(key=lambda r: -len(r.shared))
    return score, reasons, service


def _spelled(fact_terms: set[str], request_terms: set[str]) -> list[str]:
    """Approved-fact words the request writes slightly differently ("facilitation" / "facilitaton", "facilitated" /
    "facilitate"), each shown with the request's own spelling. Long words only, same first letter, RapidFuzz ratio from SPELLING_RATIO."""
    if _fuzz is None:
        return []
    out = []
    for word in sorted(w for w in fact_terms if len(w) >= SPELLING_MIN_LENGTH):
        near = sorted(r for r in request_terms if len(r) >= SPELLING_MIN_LENGTH and r[0] == word[0]
                      and _fuzz.ratio(word, r) >= SPELLING_RATIO)
        if near:
            out.append(f"{word} (the posting writes {near[0]})")
    return out


@dataclass(frozen=True)
class Eligibility:
    status: str                       # qualifying | needs_review | blocked
    blockers: tuple[str, ...]
    review: tuple[str, ...]           # unresolved requirements, in plain words


def eligibility(c: Candidate, on: date, rules: Any = None) -> Eligibility:
    """The structured checks for ``c`` on ``on``: never affected by skill fit. ``rules`` (a business_profile
    ServiceRules) adds that service's own requirements and decides which of the remote and individual questions
    matter; without it the checks are exactly the original ones."""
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
    asked = ("remote", "solo", "project") if rules is None else \
        tuple(n for n, on_ in (("remote", rules.asks_remote), ("solo", rules.individual), ("project", True)) if on_)
    for name in asked:
        if name not in c.evidence and name not in c.missing:
            review.append(_MISSING[name])
    review += [_MISSING[m] for m in c.missing if m in _MISSING and (m not in ("remote", "solo") or m in asked)]
    if rules is not None:
        more_blockers, more_review = profile_checks(c, rules)
        blockers += more_blockers
        review += more_review
    review += [f"The posting describes this in two ways: {x}" for x in c.conflicts]
    review += list(c.notes)
    status = "blocked" if blockers else "needs_review" if review else "qualifying"
    return Eligibility(status, tuple(dict.fromkeys(blockers)), tuple(dict.fromkeys(review)))


_ONSITE = re.compile(r"\b(on[- ]?site|in[- ]person|on[- ]premises?|at our (?:office|facility|site|building))\b", re.I)
# 2026-12-19 review: "1,500" and "1.500" (European) are thousands; "1.5 million" and "$2M" are millions
_AMOUNT = (r"(?P<digits>\d{1,3}(?:[,.]\d{3})+|\d+)(?:[.,](?P<cents>\d{1,2}))?(?!\d)\s?"
           r"(?P<scale>k|K|thousand|million|mil|M|MM|bn|billion)?\b")
_MONEY = re.compile(r"(?<![\w.$])(?P<sym>US\$|C\$|A\$|[$€£]|USD|CAD|AUD|EUR|GBP)\s?" + _AMOUNT)
_MONEY_AFTER = re.compile(r"(?<![\w.$€£,])" + _AMOUNT + r"\s?(?P<code>USD|CAD|AUD|EUR|GBP|dollars|euros|pounds)\b", re.I)
_SCALE = {"k": 1_000, "thousand": 1_000, "million": 1_000_000, "mil": 1_000_000, "m": 1_000_000, "mm": 1_000_000,
          "bn": 1_000_000_000, "billion": 1_000_000_000}
# a sentence that states what the work is worth; one about a fee, bond or deposit never does
_BUDGET_WORDS = re.compile(r"\b(budget|not to exceed|nte|contract (?:value|amount)|compensation|award(?:ed)? amount|"
                           r"funding (?:available|amount)|up to|maximum|ceiling|price range|fixed price|total cost)\b", re.I)
_NOT_BUDGET = re.compile(r"\b(fee|fees|bond|deposit|insurance|penalty|liability|per hour|hourly|/hr|an hour|(?:annual|yearly|operating|organi[sz]ation(?:al|'s)?|overall|total agency) (?:\w+ )?budget|"
                         r"annual (?:revenue|income)|fundrais\w*|endowment|(?:last|previous|current|old|existing) \w+ (?:cost|budget)|(?:spent|paid|cost us))\b", re.I)


def _whole(m: re.Match[str]) -> int:
    digits = re.sub(r"[,.]", "", m.group("digits"))
    value = int(digits)
    scale = (m.group("scale") or "").lower()
    if scale in _SCALE:
        cents = m.group("cents")
        value = int((value + (int(cents) / 10 ** len(cents) if cents else 0)) * _SCALE[scale])
    return value


_SYMBOL = {"$": ("USD", "CAD", "AUD"), "dollars": ("USD", "CAD", "AUD"), "€": ("EUR",), "euros": ("EUR",), "£": ("GBP",),
           "pounds": ("GBP",), "US$": ("USD",), "C$": ("CAD",), "A$": ("AUD",),
           **{code: (code,) for code in ("USD", "CAD", "AUD", "EUR", "GBP")}}


def published_amounts(text: str) -> list[tuple[str, int]]:
    """Money amounts the request publishes, as (symbol or currency code, whole amount): "$5k" is 5000, "USD 40,000"
    and "40,000 EUR" are read with their codes. Nothing is converted."""
    out = []
    for m in _MONEY.finditer(text or ""):
        out.append((m.group("sym"), _whole(m)))
    for m in _MONEY_AFTER.finditer(text or ""):
        code = m.group("code")
        out.append((code if code.isupper() else code.lower(), _whole(m)))
    return out


def budget_amounts(c: Candidate) -> tuple[list[tuple[str, int]], bool]:
    """2026-12-19 review: what the request says the work is worth, and whether that came from a stated budget. The
    request's own budget field first; else only sentences that speak of a budget, never ones about a fee, bond or
    deposit ("$25 submission fee" is not a budget)."""
    field = str(c.fields.get("budget") or "").strip()
    if field and field.lower() not in ("not listed", "none", "n/a"):
        got = [x for part in re.split(r"(?<=[.;!?])\s+|\n+", field) if not _NOT_BUDGET.search(part) for x in published_amounts(part)]   # "$45 per hour" is no budget
        if got:
            return got, True
    out: list[tuple[str, int]] = []
    for sentence in re.split(r"(?<=[.;!?])\s+|\n+", request_text(c)):
        if _BUDGET_WORDS.search(sentence) and not _NOT_BUDGET.search(sentence):
            out += published_amounts(sentence)
    return out, bool(out)


def profile_checks(c: Candidate, rules: Any) -> tuple[list[str], list[str]]:
    """2026-12-19 (business profiles): one service's own requirements against the request's published words. A known
    failure blocks; what the request does not say is held for review, never assumed either way."""
    blockers: list[str] = []
    review: list[str] = []
    text = " ".join(str(x) for x in (*c.fields.values(), *(getattr(f, "text", "") for f in c.evidence.values()), getattr(c, "context", "") or "") if x)   # everything kept of it, not only its summary
    low = " " + " ".join(re.findall(r"[a-z0-9]+", text.lower())) + " "
    for word in rules.exclude_words:
        w = " ".join(re.findall(r"[a-z0-9]+", word.lower()))
        if w and (f" {w} " in low or len(w) > 5 and w.replace(" ", "") in low.replace(" ", "")):   # "Word Press"
            blockers.append(f'Excluded by your profile: the request mentions "{word}".')
    onsite = bool(_ONSITE.search(text))
    remote = "remote" in c.evidence
    if rules.remote_only and onsite:
        blockers.append("The request asks for on-site work, and this service is delivered remotely only.")
    if rules.onsite_only and remote and not onsite:
        review.append("The request reads as remote work, and this service is delivered on site.")
    if rules.area_required and rules.areas and not remote:
        named = [a for a in rules.areas if " ".join(re.findall(r"[a-z0-9]+", a.split(",")[0].lower())) in low]
        if not named:
            review.append("Check the work location against your required service area (" + ", ".join(rules.areas[:4]) + ").")
    if getattr(rules, "size_required", False):   # 2026-12-19: never guessed from the posting's wording
        review.append("The request does not state the buyer's number of employees, and your profile requires a known "
                      "size. Check it before drafting.")
    if rules.value_min is not None:
        amounts, _ = budget_amounts(c)
        own = [v for sym, v in amounts if rules.currency in _SYMBOL.get(sym, ())]
        other = [f"{sym}{v:,}" for sym, v in amounts if rules.currency not in _SYMBOL.get(sym, ())]
        minimum = f"{rules.value_min:,} {rules.currency}"
        if own and max(own) < rules.value_min:
            line = f"The published budget ({max(own):,} {rules.currency}) is below your minimum of {minimum}."
            (blockers if rules.budget_required else review).append(line)
        elif not own and other:
            review.append(f"The budget is published in another currency ({other[0]}); nothing was converted.")
        elif not amounts and rules.budget_required:
            review.append(f"No budget is stated, and your profile requires at least {minimum}.")
    return blockers, review


_MISSING = {"remote": "The posting does not show that the work is fully remote.",
            "solo": "The posting does not show that an individual consultant may apply.",
            "project": "The posting does not show a defined project.",
            "email": "The posting does not show a proposal email designated by the buyer.",
            "deadline": "The posting does not show a deadline with its time and time zone.",
            "free": "The posting does not show whether responding requires a paid service."}


# --------------------------------------------------------------------------------------------- the search
class StageUnavailable(Exception):
    """A stage that cannot run here (for example no search provider is configured); its message says why."""


class StageFailed(RuntimeError):
    """A stage that ran but could read nothing; its message names each source and why (2026-12-18), shown as is."""


class StageResult(list):
    """A stage's candidates with per-source notes (what was read, refused or unreadable), shown beside the stage."""

    def __init__(self, items: Iterable[Candidate] = (), notes: Iterable[str] = ()):
        super().__init__(items)
        self.notes = [n for n in notes if n]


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
    semantic: float | None = None                      # best similarity with an approved fact, when the model ran
    support: tuple[tuple[ApprovedFact, float], ...] = ()   # approved facts from SUPPORT_SIMILARITY up, closest first
    duplicates: tuple[str, ...] = ()                   # other results that may be the same posting listed twice
    services: tuple[dict[str, Any], ...] = ()          # 2026-12-19: each selected service's own result for this request


@dataclass(frozen=True)
class Ranking:
    method: str                       # "semantic" (meaning, then shared words) or "words" (shared words only)
    note: str                         # what ran, or why semantic ranking did not
    model: str = ""
    revision: str = ""


@dataclass
class Outcome:
    matches: list[Match] = field(default_factory=list)
    stages: list[StageReport] = field(default_factory=list)
    target: int = DEFAULT_TARGET
    no_capabilities: bool = False
    ranking: Ranking = field(default_factory=lambda: Ranking("words", "Ranked by shared words."))

    @property
    def qualifying(self) -> int:
        return sum(1 for m in self.matches if m.eligibility.status == "qualifying")


Stage = tuple[str, str, Callable[[Capabilities, date], Iterable[Candidate]]]


def find_matches(caps: Capabilities, stages: list[Stage], *, on: date, target: int | None = None,
                 encoder: semantic.Encoder | None = None, encoder_note: str = "") -> Outcome:
    """Run ``stages`` in order until ``target`` qualifying matches are found. A candidate is kept when it shares a
    skill or deliverable term with the approved capabilities, or, when ``encoder`` is given, when its meaning is close
    to an approved fact (``KEEP_SIMILARITY``). Eligibility is read first and decides the order; within a status,
    meaning then shared words order the results. ``encoder_note`` says why no encoder was given."""
    out = Outcome(target=target or target_count())
    if not caps:
        out.no_capabilities = True
        out.stages = [StageReport(name, label, "skipped", note="No approved facts or confirmed service to match.")
                      for name, label, _ in stages]
        return out
    facts = caps.facts[:semantic.MAX_FACTS]
    if encoder is not None and not facts:
        encoder, encoder_note = None, "there are no approved facts to compare by meaning, only a confirmed service"
    budget = semantic.MAX_CANDIDATES
    unranked = 0
    kept: list[Candidate] = []   # every candidate taken from a stage, one per posting, for deduplication
    for name, label, run in stages:
        if out.qualifying >= out.target:
            out.stages.append(StageReport(name, label, "skipped",
                                          note=f"Already {out.qualifying} qualifying matches (target {out.target})."))
            continue
        try:
            result = run(caps, on)
            found = list(result)
        except StageUnavailable as stop:
            out.stages.append(StageReport(name, label, "unavailable", note=str(stop)))
            continue
        except StageFailed as error:   # the stage says which sources failed and why
            out.stages.append(StageReport(name, label, "failed", note=str(error)))
            continue
        except Exception as error:   # a failing stage never loses earlier results
            out.stages.append(StageReport(name, label, "failed", note=f"This search stage failed ({type(error).__name__})."))
            continue
        fresh: list[Candidate] = []
        for c in found:
            prev = next((k for k in kept if same_posting(k, c)), None)
            if prev is not None:
                # A fresh read replaces this owner's saved copy of the same posting (2026-12-18), so a saved copy
                # never hides what the posting says now. A list record or another fresh read is kept as found first.
                if prev.origin != "saved" or c.origin in ("saved", "list"):
                    continue
                kept.remove(prev)
                out.matches = [m for m in out.matches if m.candidate is not prev]
            kept.append(c)
            fresh.append(c)
        sims: list[list[float] | None] = [None] * len(fresh)
        if encoder is not None and fresh:
            take = min(len(fresh), budget)
            unranked += len(fresh) - take
            budget -= take
            try:
                rows = semantic.similarities(encoder, [f.text for f in facts], [request_text(c) for c in fresh[:take]])
                sims[:take] = rows
            except Exception as error:   # never half-applied: drop every semantic result and say why
                encoder, encoder_note = None, f"the semantic model failed while ranking ({type(error).__name__})"
                out.matches = [replace(m, semantic=None, support=()) for m in out.matches if m.score > 0]
                sims = [None] * len(fresh)
        for c, row in zip(fresh, sims):
            score, reasons, service = fit(c, caps)
            best = max(row) if row else None
            if score <= 0 and (best is None or best < semantic.KEEP_SIMILARITY):
                continue
            support = tuple(sorted(((f, s) for f, s in zip(facts, row or ()) if s >= semantic.SUPPORT_SIMILARITY),
                                   key=lambda pair: -pair[1])[:3])
            checks, per_service = by_service(c, on, caps)
            out.matches.append(Match(c, score, tuple(reasons), service, checks, name,
                                     best if encoder is not None else None, support, services=per_service))
        out.stages.append(StageReport(name, label, "ran", len(found), len(fresh), " ".join(getattr(result, "notes", ()))))
    if encoder is not None:
        note = (f"Ranked by meaning with a local model ({semantic.MODEL_ID}, revision {semantic.MODEL_REVISION[:7]}), "
                "then by shared words: your approved facts only, nothing sent anywhere.")
        if unranked:
            note += f" {unranked} requests beyond the first {semantic.MAX_CANDIDATES} were ranked by shared words only."
        out.ranking = Ranking("semantic", note, semantic.MODEL_ID, semantic.MODEL_REVISION)
    else:
        out.ranking = Ranking("words", "Ranked by shared words only" + (f": {encoder_note}." if encoder_note else "."))
    for i, m in enumerate(out.matches):
        dups = tuple(f"{o.candidate.buyer}: {o.candidate.fields.get('scope', '')}" for j, o in enumerate(out.matches)
                     if i != j and possible_duplicate(m.candidate, o.candidate))
        if dups:
            out.matches[i] = replace(m, duplicates=dups)
    out.matches.sort(key=lambda m: (ORDER[m.eligibility.status],
                                    -round(m.semantic, 2) if m.semantic is not None else 9, -m.score,
                                    m.candidate.buyer, m.candidate.key))
    return out


_RANK = {"qualifying": 0, "needs_review": 1, "blocked": 2}


def by_service(c: Candidate, on: date, caps: Capabilities) -> tuple[Eligibility, tuple[dict[str, Any], ...]]:
    """2026-12-19 (business profiles): each selected service checked on its own, so one service's settings never
    qualify a request for another. The request's result is the best result among the services whose own words it
    shares; when none shares any, every service's result is shown and it is held for review."""
    if not caps.services:
        return eligibility(c, on), ()
    request = request_text(c)
    terms, phrases = _terms(request), _phrases(request)
    rows = []
    for rules in caps.services:
        shared = tuple(sorted((phrases & _phrases(rules.text)) | (terms & _terms(rules.text))))
        e = eligibility(c, on, rules)
        rows.append((rules, shared, e))
    fitting = [r for r in rows if r[1]]
    pool = fitting or rows
    rules, shared, best = min(pool, key=lambda r: (_RANK[r[2].status], -len(r[1])))
    if not fitting:
        note = "None of the selected services shares words with this request; check that it fits one of them."
        best = Eligibility("blocked" if best.blockers else "needs_review", best.blockers, (*best.review, note))
    per = tuple({"id": r.service_id, "name": r.name, "status": e.status, "shared": list(sh)[:8], "blockers": list(e.blockers),
                 "review": list(e.review)} for r, sh, e in rows)
    return best, per


# --------------------------------------------------------------------------------------------- results and handoff
FOUND_KEY, FOUND_VERSION, MATCH_FACTS = "found_key", "found_version", "match_facts"
_FORM_FIELDS = ("buyer", "source_url", "scope", "budget", "deadline_text", "email", "instruction", "quote", "paid",
                "deadline_date", "deadline_time", "deadline_tz")


def to_payload(out: Outcome, checked_at: str) -> dict[str, Any]:
    """The outcome as plain data for the page (kept as this owner's last search). Taking a match re-reads its record:
    nothing here is trusted when a request is taken."""
    return {"checked_at": checked_at, "target": out.target, "qualifying": out.qualifying,
            "no_capabilities": out.no_capabilities,
            "ranking": {"method": out.ranking.method, "note": out.ranking.note, "model": out.ranking.model,
                        "revision": out.ranking.revision},
            "stages": [{"name": s.name, "label": s.label, "status": s.status, "found": s.found, "new": s.new,
                        "note": s.note} for s in out.stages],
            "matches": [{"key": m.candidate.key, "origin": m.candidate.origin, "version": m.candidate.version,
                         "buyer": m.candidate.buyer, "scope": m.candidate.fields.get("scope", ""),
                         "source_url": m.candidate.fields.get("source_url", ""),
                         "deadline_text": m.candidate.fields.get("deadline_text", ""),
                         "email": m.candidate.fields.get("email", ""), "source_name": m.candidate.source_name,
                         "subject": m.candidate.fields.get("subject", ""),
                         "subject_instruction": m.candidate.fields.get("subject_instruction", ""),
                         "subject_spacing": m.candidate.fields.get("subject_spacing", ""),
                         "stage": m.stage, "score": m.score, "status": m.eligibility.status,
                         "blockers": list(m.eligibility.blockers), "review": list(m.eligibility.review),
                         "reasons": [{"text": r.fact.text, "shared": list(r.shared), "source": r.fact.source}
                                     for r in m.reasons],
                         "service_terms": list(m.service_terms),
                         "semantic": m.semantic,
                         "support": [{"id": f.id, "text": f.text, "source": f.source, "similarity": sim}
                                     for f, sim in m.support],
                         "duplicates": list(m.duplicates),
                         **({"services": [dict(x) for x in m.services]} if m.services else {}),
                         "evidence": {k: {"text": v.text, "source": v.source, "checked_at": v.checked_at}
                                      for k, v in m.candidate.evidence.items()}}
                        for m in out.matches]}


def found_handoff(c: Candidate, caps: Capabilities, review: Iterable[str] = ()) -> dict[str, Any]:
    """The Phase 2 fields for a request found by a search: the form fields exactly as read, the buyer's words per fact
    with each fact's own page, the found record's key and version (server-owned) and the approved facts that matched."""
    fields = {k: str(c.fields.get(k) or "") for k in _FORM_FIELDS}
    _, reasons, _ = fit(c, caps)
    return {**fields, "added_from": c.origin if c.origin != "saved" else "search",
            "posting_evidence": {k: v.text for k, v in c.evidence.items()},
            "evidence_sources": {k: v.source for k, v in c.evidence.items()},
            **({"found_via": str(c.fields["found_via"])} if c.fields.get("found_via") else {}),
            # the buyer's required subject exactly as read, or only its instruction when it could not be read exactly
            # (review then holds drafting: no other subject is ever written in its place) (2026-12-19)
            **({k: str(c.fields.get(k) or "") for k in ("subject", "subject_instruction", "subject_source",
                                                          "subject_spacing") if c.fields.get(k) or k != "subject_spacing"}
               if c.fields.get("subject_instruction") else {}),
            # what the search held this match on, each with where it was read, shown again in review (2026-12-19)
            **({"search_review": [str(x) for x in review][:20]} if review else {}),
            FOUND_KEY: c.key, FOUND_VERSION: c.version, MATCH_FACTS: [r.fact.text for r in reasons][:3]}


def cited_facts(word_facts: Iterable[str], last: Mapping[str, Any] | None, key: str, version: str,
                caps: Capabilities, limit: int = 3) -> list[str]:
    """The approved facts a taken match relied on (2026-12-19): those sharing words first, then those the last search
    found close in meaning for this same key and version. Only texts that are approved now are kept, exactly as
    approved, so ``facts_no_longer_approved`` holds the draft when one of them is later removed."""
    approved = {f.text for f in caps.facts}
    out = [t for t in word_facts if t in approved]
    for m in (last or {}).get("matches") or []:
        if isinstance(m, dict) and m.get("key") == key and m.get("version") == version:
            out += [str(s.get("text")) for s in m.get("support") or [] if isinstance(s, dict)
                    and s.get("text") in approved]
    return list(dict.fromkeys(out))[:limit]


def facts_no_longer_approved(fields: Mapping[str, Any], caps: Capabilities) -> list[str]:
    """The approved facts a taken match relied on that are no longer approved, exactly as they were (2026-12-19)."""
    cited = fields.get(MATCH_FACTS)
    if not isinstance(cited, list):
        return []
    current = {f.text for f in caps.facts}
    return [t for t in cited if isinstance(t, str) and t not in current]
