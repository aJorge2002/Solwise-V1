"""Curated sources and the wider web for proposal search (2026-12-19). Stages 2 and 3 of ``proposal_match``.

Nothing here runs on its own: a search starts only from the user's Find matches press, and every fetch goes through
an injected fetcher. In the app that fetcher is the existing safe fetcher (``research.safe_fetch.SiteFetcher``):
public addresses only, robots.txt obeyed for every page and redirect, HTML only, size and time limits. No login,
paywall or form is ever passed: a source that needs one is listed as ``manual`` and never fetched.

Source facts and posting facts are kept apart. A source's categories or its "remote" filter say where to look; they
never verify a request. Every fact on a candidate is read from the posting page itself, kept as the buyer's exact
words with the page it is on and the time it was read. A listing page that is not the buyer's own is followed to the
buyer's posting when it links to one; otherwise the request is marked as read from a listing page (Needs review).
Missing or conflicting evidence is recorded, never filled in: no eligibility, deadline, email or budget is guessed.

The wider web (stage 3) needs a search provider. None is built in for free: the existing web-search paths are paid
AI tools (Claude, OpenAI) or need a key (Groq), so ``web_stage`` reports the stage as unavailable until a provider is
passed in. Its results, when there are any, are read with the same rules.

``FoundStore`` (``proposal_found.db`` beside ``outreach.db``) keeps, per owner, the requests found by earlier
searches (reused by stage 1), the sources proposed for review and the last search shown; every query filters by
owner and ``delete_owner`` is part of Delete all data. Fetched public pages are cached for ``CACHE_HOURS`` in a
shared table (no owner data), so a repeat search within that time fetches nothing. Nothing here changes the shared
verified list.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from gambit.outreach.htmlparse import Page, parse
from gambit.outreach.proposal_context import EMPTY
from gambit.outreach.proposal_manual import FOUND_STALE_DAYS, TIME_ZONES, quote_problem
from gambit.outreach.proposal_match import (Candidate, Capabilities, Fact, Stage, StageUnavailable, _terms,
                                            version_of)
from gambit.outreach.proposal_requests import names_address
from gambit.research.safe_fetch import FetchedPage, SiteFetcher

__all__ = ["CACHE_HOURS", "FOUND_DB_FILENAME", "SOURCES", "FoundStore", "Source", "curated_stage", "extract_posting",
           "site_fetch", "web_stage"]

FOUND_DB_FILENAME = "proposal_found.db"
CACHE_HOURS = 12
MAX_POSTINGS_PER_SOURCE = 5
MAX_FETCHES = 24                      # pages per search, across every source and result
Fetcher = Callable[[str], FetchedPage]
WebSearch = Callable[[str], list[dict[str, str]]]   # query -> [{"url", "title", "snippet"}]


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    url: str                          # where postings are listed
    categories: tuple[str, ...]       # what kind of work it lists ("general" matches every search)
    access: str                       # "html_listing" (fetched) or "manual" (login, paywall or script-only: never fetched)
    retrieval: str                    # how to reach the original posting from it
    note: str = ""


# The starting directory (2026-12-19). Not checked live from Solwise yet: the fetcher still obeys each site's
# robots.txt, and a site that refuses is reported, never worked around. Proposed additions wait for the owner's review.
SOURCES: tuple[Source, ...] = (
    Source("pnd-rfps", "Philanthropy News Digest: RFPs", "https://philanthropynewsdigest.org/rfps",
           ("general", "grants", "evaluation", "strategy"), "html_listing",
           "Each listing summarises a request and links to the issuing organization's own page; follow that link."),
    Source("reliefweb-jobs", "ReliefWeb: jobs and consultancies", "https://reliefweb.int/jobs",
           ("general", "evaluation", "research", "humanitarian"), "html_listing",
           "Listings are posted by the hiring organization; the posting page names how to apply.",
           "Most listings are employment; only consultancies with a proposal email can qualify."),
    Source("ungm-notices", "UN Global Marketplace: notices", "https://www.ungm.org/Public/Notice",
           ("evaluation", "research", "training"), "html_listing",
           "Each notice links to the issuing agency's documents.",
           "Many notices require supplier registration to respond, which holds them for review."),
    Source("chronicle-jobs", "Chronicle of Philanthropy: jobs", "https://jobs.philanthropy.com",
           ("fundraising", "communications", "general"), "html_listing",
           "Listings link to the employer's posting.", "Mostly employment; consulting requests are rare."),
    Source("candid-learning", "Candid: consultant requests", "https://candid.org/find-funding/requests-for-proposals",
           ("general", "strategy"), "html_listing", "Points to Philanthropy News Digest listings."),
    Source("idealist", "Idealist", "https://www.idealist.org", ("general",), "manual",
           "Search results are built by scripts; open the site and follow a posting to the organization's page."),
    Source("devex", "Devex funding and jobs", "https://www.devex.com/funding", ("evaluation", "research"), "manual",
           "Most tenders need a paid membership to read in full; never fetched."),
    Source("linkedin", "LinkedIn jobs", "https://www.linkedin.com/jobs", ("general",), "manual",
           "Needs a signed-in account; never fetched."),
)


def site_fetch(url: str) -> FetchedPage:
    """The app's fetcher: one safe-fetcher run per address (its own host, robots.txt and limits)."""
    return SiteFetcher(url).fetch_page(url)


# --------------------------------------------------------------------------------------------- reading a posting
_EMAIL = re.compile(r"[\w.%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_MONTHS = {m: i for i, m in enumerate(("january february march april may june july august september october "
                                       "november december").split(), 1)}
_DATE = re.compile(r"(?P<m1>[A-Z][a-z]+)\.? (?P<d1>\d{1,2}),? (?P<y1>\d{4})|(?P<d2>\d{1,2}) (?P<m2>[A-Z][a-z]+),? "
                   r"(?P<y2>\d{4})|(?P<iso>\d{4}-\d{2}-\d{2})")
_TIME = re.compile(r"\b(?P<h>\d{1,2})(?::(?P<mi>\d{2}))?\s*(?P<ap>[ap]\.?m\.?)|\b(?P<h24>[01]?\d|2[0-3]):(?P<m24>\d{2})\b"
                   r"|\b(?P<noon>noon)\b", re.I)
# Only unambiguous zone names: "PT" or "Pacific time" could be standard or daylight time, so they are not read.
_ZONES = {"PST": "-8", "PDT": "-7", "MST": "-7", "MDT": "-6", "CST": "-6", "CDT": "-5", "EST": "-5", "EDT": "-4",
          "UTC": "0", "GMT": "0", "CET": "1", "CEST": "2", "EAT": "3", "IST": "5.5"}
_AMBIGUOUS_ZONE = re.compile(r"\b(PT|MT|CT|ET|Pacific|Mountain|Central|Eastern)( time)?\b", re.I)
_DEADLINE_WORDS = re.compile(r"\b(due|deadline|no later than|closing date|closes|must be (received|submitted))\b", re.I)
_SUBMIT = re.compile(r"\b(submit|send|e-?mail|sent)\b.*\b(proposal|bid|application|response|quotation|expression)", re.I)
# 2026-12-18: an inbox or a date for questions is not where or when proposals go. A clause that names questions is
# read as a questions instruction unless it also plainly says proposals are sent there (then it is ambiguous).
_QUESTIONS = re.compile(r"\b(questions?|inquir\w*|enquir\w*|clarifications?|quer(y|ies))\b", re.I)
_SUBMIT_STRONG = re.compile(r"\b(submit|send|e-?mail|deliver)\w*\s+(your\s+|the\s+|all\s+|completed\s+|full\s+|final\s+)?"
                            r"(proposals?|bids?|applications?|quotations?|expressions? of interest|offers?)\b"
                            r"|\b(proposals?|bids?|applications?|quotations?|offers?)\s+(must|should|shall|may|are to|will)"
                            r"\s+be\s+(submitted|sent|e-?mailed|received|delivered)\b"
                            r"|\b(proposals?|bids?|applications?|quotations?|offers?)\s+(are\s+)?(due|close)\b", re.I)
_REMOTE = re.compile(r"\b(remote(ly)?|virtual(ly)?|from anywhere|home-based|work from home)\b", re.I)
_ONSITE = re.compile(r"\b(on-?site|in-person|in person|relocat\w*|must travel|travel (is )?required)\b", re.I)
_SOLO = re.compile(r"\b(individual consultants?|independent consultants?|individuals? (or|and) (firms?|organi[sz]ations?)"
                   r"|(firms?|organi[sz]ations?) (or|and) individuals?|sole proprietors?|individuals? may apply)\b", re.I)
_FIRMS_ONLY = re.compile(r"\b(firms only|only firms|must be a (registered )?(firm|company)|no individual)", re.I)
_PROJECT = re.compile(r"\b(scope of work|deliverables?|period of performance|timeline|duration|"
                      r"\d+[- ](weeks?|months?))\b", re.I)
# 2026-12-18: only words that say responding costs money block a request. A bare "fee", "membership" or "purchase"
# near the response is ambiguous (Needs review); the consultant's own fee and plain "no fee" wording are neither.
_RESPOND = r"(apply|applying|submit\w*|respond\w*|bid\w*|access\w*|register\w*|participat\w*|download\w*)"
_PAID = re.compile(r"\b((application|submission|registration|bid(ding)?|tender|participation|entry|processing|portal|"
                   r"access|document) fees?|non-?refundable fees?|fees? (is |are )?(required|charged|payable) (to|for|"
                   rf"before) {_RESPOND}|pay(ment|ing)? (is |are )?required (to|for|before) {_RESPOND}|"
                   r"(must|required to) (pay|purchase|buy)|purchase (of )?(the )?(bid|tender|rfp|solicitation) "
                   r"(documents?|package)|paid (membership|subscription)s? (is |are )?required)\b", re.I)
_PAID_MAYBE = re.compile(r"\b(fees?|membership|subscription|purchase|paid)\b", re.I)
_RESPONDING = re.compile(rf"\b({_RESPOND}|proposals?|applications?|responses?)\b", re.I)
_OWN_FEE = re.compile(r"\b((daily|hourly|consult\w*|professional|proposed|your|flat|fixed|total|expected) fees?|"
                      r"fees? (schedule|structure|proposal|rate|quote|and expenses))\b", re.I)
_UNPAID = re.compile(r"\b(no|without|free of|waived?)\b[^.,;]{0,15}\b(fees?|charge|cost|payment)\b|\bfree (of charge|to "
                     rf"{_RESPOND})\b|\bat no cost\b|\b(fees?|payments?|memberships?|subscriptions?|purchases?)\b"
                     r"[^.,;]{0,15}\bnot required\b", re.I)
_PORTAL = re.compile(r"\b(portal|registration|register|sign[- ]?up|log ?in)\b", re.I)
_BUDGET = re.compile(r"(\$|USD|US\$|€|EUR|£)\s?\d[\d,]*(\.\d+)?|\bbudget\b", re.I)
_BUYER_LABEL = re.compile(r"^(issued by|organi[sz]ation|buyer|client|posted by|employer)\s*:\s*(?P<name>.{2,120})$", re.I)
# 2026-12-18: a posting with no buyer label often names the buyer in its opening sentence ("The X Trust invites
# proposals"). That name is read, but only as Needs review: it is the buyer's words, not a labeled field.
_INVITES = re.compile(r"^(?:The\s+)?(?P<name>[A-Z][\w&.'’-]*(?:\s+(?:of|for|and|the|on|in|&|[A-Z][\w&.'’-]*)){0,8}?)"
                      r"\s+(?:\([^)]{1,60}\)\s+)?(?:invites|is (?:seeking|soliciting|inviting|requesting|accepting)|seeks|"
                      r"requests|solicits|welcomes)\b.*\b(proposals?|bids?|applications?|consultants?|quotations?|"
                      r"expressions? of interest)\b")
_OFFICIAL = re.compile(r"\b(official|full (rfp|request|posting|announcement)|original posting|view (the )?(rfp|request)|"
                       r"download (the )?(rfp|request|terms)|more information|apply)\b", re.I)
_POSTING_LINK = re.compile(r"\b(rfp|request for (proposals?|quotations?|applications?)|consultan\w*|tender|call for "
                           r"(proposals|consultants)|expression of interest|terms of reference)\b", re.I)


def _sentences(page: Page) -> list[str]:
    out: list[str] = []
    for block in page.blocks:
        for line in [block.heading, *block.lines]:
            line = " ".join((line or "").split())
            if not line:
                continue
            out += [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line) if s.strip()]
    return out


def _clauses(sentences: list[str]) -> list[str]:
    """Each sentence split at semicolons, so "proposals to A; questions to B" is read as two instructions."""
    return [c.strip() for s in sentences for c in re.split(r";\s+", s) if c.strip()]


def _kind(clause: str) -> str:
    """"questions", "proposals", "mixed" (both, ambiguous) or "" for one clause."""
    questions, proposals = bool(_QUESTIONS.search(clause)), bool(_SUBMIT_STRONG.search(clause))
    if questions:
        return "mixed" if proposals else "questions"
    return "proposals" if proposals or _SUBMIT.search(clause) else ""


def _deadline(clauses: list[str]) -> tuple[dict[str, str], list[str], str]:
    """(deadline fields, conflicts, the clause read). Only a clause that says it is a deadline is read; a deadline for
    questions is never read as the proposal deadline, and one clause naming both is ambiguous (2026-12-18)."""
    found: list[tuple[str, str, str, str]] = []
    conflicts: list[str] = []
    for s in clauses:
        if not _DEADLINE_WORDS.search(s) or not (m := _DATE.search(s)):
            continue
        kind = _kind(s)
        if kind == "questions":
            continue
        if kind == "mixed":
            conflicts.append(f'one sentence gives a deadline for questions and for proposals: "{s[:160]}"')
            continue
        try:
            if m["iso"]:
                day = date.fromisoformat(m["iso"])
            else:
                month = _MONTHS[(m["m1"] or m["m2"]).lower()]
                day = date(int(m["y1"] or m["y2"]), month, int(m["d1"] or m["d2"]))
        except (KeyError, ValueError):
            continue
        hhmm = ""
        if t := _TIME.search(s[m.end():] if _TIME.search(s[m.end():]) else s):
            if t["noon"]:
                hhmm = "12:00"
            elif t["h24"] is not None:
                hhmm = f"{int(t['h24']):02d}:{t['m24']}"
            else:
                h = int(t["h"]) % 12 + (12 if t["ap"].lower().startswith("p") else 0)
                hhmm = f"{h:02d}:{t['mi'] or '00'}"
        zone = next((_ZONES[z] for z in re.findall(r"\b[A-Z]{2,4}\b", s) if z in _ZONES), "")
        found.append((day.isoformat(), hhmm, zone, s))
    if not found:
        return {}, conflicts, ""
    days = {f[0] for f in found}
    # A clause that names proposals ("Proposals are due ...") is read before a general one ("The deadline is ...").
    first = next((f for f in found if _kind(f[3]) == "proposals"), found[0])
    if len(days) > 1:
        conflicts.append(f"two different deadline dates ({', '.join(sorted(days))})")
    if first[1] and not first[2] and _AMBIGUOUS_ZONE.search(first[3]):
        conflicts.append("the time zone is named without saying standard or daylight time")
    zone = first[2] if first[2] in {value for value, _ in TIME_ZONES} else ""
    return ({"deadline_date": first[0], "deadline_time": first[1], "deadline_tz": zone, "deadline_text": first[3][:200]},
            conflicts, first[3])


def _buyer(page: Page, sentences: list[str]) -> tuple[str, str]:
    """(buyer, note). A labeled field or the page's structured data is read as is; a name read from an opening
    sentence comes with a note that holds it for review. ("", "") when the page names no buyer at all."""
    for s in sentences:
        if m := _BUYER_LABEL.match(s):
            return m["name"].strip().rstrip("."), ""
    for item in page.jsonld:
        for node in item if isinstance(item, list) else [item]:
            if isinstance(node, dict):
                org = node.get("hiringOrganization") or node.get("publisher") or node.get("author")
                if isinstance(org, dict) and isinstance(org.get("name"), str) and org["name"].strip():
                    return org["name"].strip(), ""
    for s in sentences:
        if (m := _INVITES.match(s)) and len(name := m["name"].strip(" .,")) >= 3:
            return name, (f'The buyer\'s name was read from the sentence "{s[:160]}", not from a labeled field: confirm '
                          "who issued the request.")
    return "", ""


def extract_posting(page: Page, url: str, checked_at: str, *, origin: str, source_name: str,
                    listing: bool = False, via: str = "") -> Candidate | None:
    """The request on one posting page, from that page's own words only. None when the page names no buyer or no
    work (it is then not a posting this can use). ``listing``: the page is not known to be the buyer's own (a board's
    listing, or a page one links to); ``via``: the listing page it was reached from, kept as its provenance."""
    sentences = _sentences(page)
    clauses = _clauses(sentences)
    buyer, buyer_note = _buyer(page, sentences)
    scope = " ".join((page.title or "").split())[:200]
    if not buyer or not scope:
        return None
    facts: dict[str, Fact] = {}
    missing: list[str] = []
    conflicts: list[str] = []
    notes: list[str] = [buyer_note] if buyer_note else []

    def first(pattern: re.Pattern[str], limit: int = 400) -> str:
        return next((s[:limit] for s in sentences if pattern.search(s)), "")

    def addresses(found: list[str]) -> set[str]:
        return {e.lower().rstrip(".") for s in found for e in _EMAIL.findall(s)}

    with_email = [c for c in clauses if _EMAIL.search(c)]
    instructions = [c for c in with_email if _kind(c) == "proposals"]
    mixed = [c for c in with_email if _kind(c) == "mixed"]
    questions = addresses([c for c in with_email if _kind(c) == "questions"])
    emails = addresses(instructions)
    if not emails and mixed:   # one clause names the inbox for proposals and for questions: kept, held for review
        instructions, emails = mixed, addresses(mixed)
        conflicts.append(f'one sentence gives the email for proposals and for questions: "{mixed[0][:160]}"')
    email, instruction = "", ""
    if len(emails) > 1:
        conflicts.append(f"more than one proposal email ({', '.join(sorted(emails))})")
    elif emails:
        email = next(iter(emails))
        instruction = next((c for c in instructions if names_address(c.lower(), email)), "")[:400]
        if not instruction:   # the address could not be matched to the buyer's own words: never assumed
            email = ""
    if len(emails) <= 1 and not email:
        missing.append("email")
    if not email and (only_questions := sorted(questions - emails)):
        notes.append(f"An email for questions was found ({', '.join(only_questions)}); it is not where proposals go.")
    deadline, deadline_conflicts, _ = _deadline(clauses)
    conflicts += deadline_conflicts
    if not deadline.get("deadline_date") or not deadline.get("deadline_time") or not deadline.get("deadline_tz"):
        missing.append("deadline")
    if remote := first(_REMOTE):
        facts["remote"] = Fact(remote, url, checked_at)
        if onsite := first(_ONSITE):
            conflicts.append(f'remote work, but also "{onsite[:160]}"')
    if solo := first(_SOLO):
        facts["solo"] = Fact(solo, url, checked_at)
    if firms := first(_FIRMS_ONLY):
        conflicts.append(f'individual eligibility, but also "{firms[:160]}"')
    if project := first(_PROJECT):
        facts["project"] = Fact(project, url, checked_at)
    paid = next((c[:200] for c in clauses if _PAID.search(c) and not _UNPAID.search(c)), "")
    maybe_paid = "" if paid else next((c for c in clauses if _PAID_MAYBE.search(c) and _RESPONDING.search(c)
                                       and not _OWN_FEE.search(c) and not _UNPAID.search(c)), "")
    portal = first(_PORTAL, 200)
    if maybe_paid:
        conflicts.append(f'responding may need a paid service: "{maybe_paid[:160]}"')
    if instruction and not paid and not portal and not maybe_paid:
        facts["free"] = Fact(instruction, url, checked_at)
    elif portal and not paid:
        conflicts.append(f'responding may need a registration or portal: "{portal[:160]}"')
    elif not instruction and not maybe_paid:
        missing.append("free")
    if geo := first(re.compile(r"\b(anywhere in|based in|located in|resident of|eligible countries)\b", re.I)):
        facts["geography"] = Fact(geo, url, checked_at)
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    domain = email.rsplit("@", 1)[-1] if email else ""
    if listing and domain and (host == domain or host.endswith("." + domain)):
        listing = False   # the proposal email is on the page's own domain: the buyer's own posting
    if listing and via:
        notes.append(f"Reached from the listing at {via}, but this page is not shown to be the buyer's own (its proposal "
                     "email is not on its own web address): confirm it is the buyer's posting before relying on it.")
    elif listing:
        notes.append("Read on a listing page, not the buyer's own posting: open the buyer's posting before relying on it.")
    budget = first(_BUDGET, 200)
    quote = next((s for s in sentences if quote_problem(s) is None and _terms(s) & _terms(scope) and s != scope), "")
    fields = {"buyer": buyer[:120], "source_url": url, "scope": scope, "budget": budget, "email": email,
              "instruction": instruction, "quote": quote, "paid": paid, "added_from": origin,
              **({"found_via": via} if via else {}),
              "deadline_date": "", "deadline_time": "", "deadline_tz": "", "deadline_text": "", **deadline}
    key = "f-" + hashlib.sha256(f"{buyer.lower()}|{url}".encode()).hexdigest()[:14]
    payload = {"fields": fields, "evidence": {k: asdict(v) for k, v in facts.items()}}
    return Candidate(key, origin, fields, facts, version_of({**payload, "checked_at": None, "evidence": {
        k: v["text"] for k, v in payload["evidence"].items()}}), EMPTY, tuple(dict.fromkeys(missing)),
                     tuple(conflicts), source_name, tuple(notes))


def _follow_official(page: Page, base: str, fetch: Fetcher, budget: list[int]) -> tuple[Page, str] | None:
    """The buyer's own posting linked from a listing page (another host), read once."""
    host = urlsplit(base).hostname or ""
    for link in page.links:
        target = urljoin(base, link.href)
        parts = urlsplit(target)
        if parts.scheme in ("http", "https") and parts.hostname and parts.hostname != host and \
                _OFFICIAL.search(f"{link.text} {link.context}") and budget[0] > 0:
            budget[0] -= 1
            try:
                got = fetch(target)
                return parse(got.url, got.html), got.url
            except Exception:   # the listing page itself is still read
                return None
    return None


# --------------------------------------------------------------------------------------------- the store
class FoundStore:
    """Per-owner found requests, proposed sources and the last search; a shared, short-lived page cache."""

    def __init__(self, path: str | Path, clock: Callable[[], float] = time.time):
        self.path = Path(path)
        self._clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._open()) as conn:
            conn.executescript(
                "CREATE TABLE IF NOT EXISTS found (owner_id TEXT NOT NULL, key TEXT NOT NULL, payload TEXT NOT NULL, "
                "version TEXT NOT NULL, saved_at REAL NOT NULL, PRIMARY KEY (owner_id, key));"
                "CREATE TABLE IF NOT EXISTS proposed_sources (owner_id TEXT NOT NULL, host TEXT NOT NULL, "
                "example_url TEXT NOT NULL, reason TEXT NOT NULL, proposed_at REAL NOT NULL, PRIMARY KEY (owner_id, host));"
                "CREATE TABLE IF NOT EXISTS last_search (owner_id TEXT PRIMARY KEY, payload TEXT NOT NULL, at REAL NOT NULL);"
                "CREATE TABLE IF NOT EXISTS page_cache (url TEXT PRIMARY KEY, final_url TEXT NOT NULL, html TEXT NOT NULL, "
                "fetched_at REAL NOT NULL);")

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    # pages (shared: public pages only, no owner data)
    def cached(self, url: str) -> FetchedPage | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT final_url, html, fetched_at FROM page_cache WHERE url = ?", (url,)).fetchone()
        if row is None or self._clock() - row["fetched_at"] > CACHE_HOURS * 3600:
            return None
        return FetchedPage(row["final_url"], row["html"])

    def cache(self, url: str, page: FetchedPage) -> None:
        with closing(self._open()) as conn:
            conn.execute("INSERT OR REPLACE INTO page_cache VALUES (?, ?, ?, ?)", (url, page.url, page.html, self._clock()))
            conn.execute("DELETE FROM page_cache WHERE fetched_at < ?", (self._clock() - CACHE_HOURS * 3600,))

    def fetcher(self, fetch: Fetcher) -> Fetcher:
        """``fetch`` behind the cache: a page read within CACHE_HOURS is not fetched again."""
        def cached_fetch(url: str) -> FetchedPage:
            if (hit := self.cached(url)) is not None:
                return hit
            page = fetch(url)
            self.cache(url, page)
            return page
        return cached_fetch

    # found requests (per owner)
    def save(self, owner: str, candidates: Iterable[Candidate]) -> None:
        with closing(self._open()) as conn:
            for c in candidates:
                conn.execute("INSERT OR REPLACE INTO found VALUES (?, ?, ?, ?, ?)",
                             (owner, c.key, json.dumps(_to_json(c)), c.version, self._clock()))

    def saved(self, owner: str) -> list[Candidate]:
        """This owner's saved copies. One read more than FOUND_STALE_DAYS ago is held for review (2026-12-18), so it
        never counts toward the target and a later stage reads the posting afresh (the fresh read replaces it)."""
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT payload, saved_at FROM found WHERE owner_id = ? ORDER BY saved_at",
                                (owner,)).fetchall()
        out = []
        for row in rows:
            c = _from_json(row["payload"])
            if c is None:
                continue
            if self._clock() - row["saved_at"] > FOUND_STALE_DAYS * 86400:
                on = datetime.fromtimestamp(row["saved_at"], timezone.utc).strftime("%Y-%m-%d")
                c = replace(c, notes=(*c.notes, f"Saved from a search on {on}, more than {FOUND_STALE_DAYS} days ago: "
                                                "search again so the posting is read afresh."))
            out.append(replace(c, origin="saved"))
        return out

    def get(self, owner: str, key: str) -> Candidate | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT payload FROM found WHERE owner_id = ? AND key = ?", (owner, key)).fetchone()
        return _from_json(row["payload"]) if row else None

    def propose(self, owner: str, url: str, reason: str) -> None:
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        if host:
            with closing(self._open()) as conn:
                conn.execute("INSERT OR IGNORE INTO proposed_sources VALUES (?, ?, ?, ?, ?)",
                             (owner, host, url, reason, self._clock()))

    def proposed(self, owner: str) -> list[dict[str, Any]]:
        with closing(self._open()) as conn:
            return [dict(r) for r in conn.execute("SELECT host, example_url, reason FROM proposed_sources "
                                                  "WHERE owner_id = ? ORDER BY proposed_at", (owner,))]

    def remember(self, owner: str, payload: Mapping[str, Any]) -> None:
        with closing(self._open()) as conn:
            conn.execute("INSERT OR REPLACE INTO last_search VALUES (?, ?, ?)", (owner, json.dumps(payload), self._clock()))

    def last(self, owner: str) -> dict[str, Any] | None:
        with closing(self._open()) as conn:
            row = conn.execute("SELECT payload FROM last_search WHERE owner_id = ?", (owner,)).fetchone()
        try:
            return json.loads(row["payload"]) if row else None
        except ValueError:
            return None

    def delete_owner(self, owner: str) -> None:
        with closing(self._open()) as conn:
            for table in ("found", "proposed_sources", "last_search"):
                conn.execute(f"DELETE FROM {table} WHERE owner_id = ?", (owner,))


def _to_json(c: Candidate) -> dict[str, Any]:
    return {"key": c.key, "origin": c.origin, "fields": c.fields, "evidence": {k: asdict(v) for k, v in c.evidence.items()},
            "version": c.version, "missing": list(c.missing), "conflicts": list(c.conflicts),
            "source_name": c.source_name, "notes": list(c.notes)}


def _from_json(raw: str) -> Candidate | None:
    """A saved candidate, or None when the row cannot be read (it is then left out, never half-shown)."""
    try:
        d = json.loads(raw)
        return Candidate(str(d["key"]), str(d["origin"]), dict(d["fields"]),
                         {k: Fact(str(v["text"]), str(v["source"]), str(v.get("checked_at") or ""))
                          for k, v in d["evidence"].items()}, str(d["version"]), EMPTY, tuple(d.get("missing") or ()),
                         tuple(d.get("conflicts") or ()), str(d.get("source_name") or ""), tuple(d.get("notes") or ()))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


# --------------------------------------------------------------------------------------------- stages 2 and 3
def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _relevant(source: Source, caps: Capabilities) -> bool:
    words = _terms(" ".join([caps.service, *[f.text for f in caps.facts]]))
    return source.access == "html_listing" and ("general" in source.categories or bool(words & set(source.categories)))


def _read(url: str, fetch: Fetcher, budget: list[int], *, origin: str, source_name: str,
          listing: bool) -> Candidate | None:
    """One posting: the page itself, then the buyer's own posting when a listing page links to one."""
    if budget[0] <= 0:
        return None
    budget[0] -= 1
    got = fetch(url)
    page = parse(got.url, got.html)
    if listing and (official := _follow_official(page, got.url, fetch, budget)) is not None:
        # The linked page is not assumed to be the buyer's own (2026-12-18): it is read as unconfirmed unless its own
        # proposal email is on its own web address, and it keeps the listing it was reached from.
        followed, where = official
        found = extract_posting(followed, where, _now(), origin=origin, source_name=source_name, listing=True,
                                via=got.url)
        if found is not None:
            return found
    return extract_posting(page, got.url, _now(), origin=origin, source_name=source_name, listing=listing)


def curated_stage(fetch: Fetcher, sources: Iterable[Source] = SOURCES) -> Stage:
    """Stage 2: the curated listing pages relevant to the approved capabilities, and the postings they link to."""
    def run(caps: Capabilities, on: date) -> list[Candidate]:
        chosen = [s for s in sources if _relevant(s, caps)]
        if not chosen:
            raise StageUnavailable("No curated source lists this kind of work yet.")
        words = _terms(" ".join([caps.service, *[f.text for f in caps.facts]]))
        budget, out, failures = [MAX_FETCHES], [], 0
        for source in chosen:
            try:
                budget[0] -= 1
                got = fetch(source.url)
                listing = parse(got.url, got.html)
            except Exception:   # 2026-12-18: one source that cannot be fetched or read never loses the others
                failures += 1
                continue
            host = urlsplit(got.url).hostname
            links = [urljoin(got.url, link.href) for link in listing.links
                     if _POSTING_LINK.search(f"{link.text} {link.context}") and _terms(link.text) & words]
            for url in list(dict.fromkeys(u for u in links if urlsplit(u).hostname == host))[:MAX_POSTINGS_PER_SOURCE]:
                try:
                    found = _read(url, fetch, budget, origin="curated", source_name=source.name, listing=True)
                except Exception:   # nor does one posting that cannot be fetched or read
                    failures += 1
                    continue
                if found is not None:
                    out.append(found)
        if failures and not out and failures >= len(chosen):
            raise RuntimeError("no curated source could be read")
        return out
    return ("curated", "Curated sources", run)


def web_stage(search: WebSearch | None, fetch: Fetcher, store: FoundStore | None = None, owner: str = "",
              known_hosts: Iterable[str] = ()) -> Stage:
    """Stage 3: focused web searches from the approved capabilities, each result followed to the buyer's posting.
    Unavailable (with the reason) until a search provider is passed in."""
    known = {h.removeprefix("www.") for h in known_hosts} | {(urlsplit(s.url).hostname or "").removeprefix("www.")
                                                              for s in SOURCES}

    def run(caps: Capabilities, on: date) -> list[Candidate]:
        if search is None:
            raise StageUnavailable("No web search provider is configured for the app, so the wider web was not "
                                   "searched. The existing web-search options are paid AI tools or need a key.")
        budget, out = [MAX_FETCHES], []
        for query in caps.queries():
            for hit in search(f'"{query}" request for proposals consultant')[:5]:
                url = str(hit.get("url") or "")
                if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
                    continue
                try:
                    found = _read(url, fetch, budget, origin="web", source_name="Web search", listing=True)
                except Exception:   # one result that cannot be fetched or read never loses the others
                    continue
                if found is not None:
                    out.append(found)
                    host = (urlsplit(found.fields["source_url"]).hostname or "").removeprefix("www.")
                    if store is not None and owner and host and host not in known:
                        store.propose(owner, found.fields["source_url"],
                                      f"A request was found here by a web search for \"{query}\".")
        return out
    return ("web", "Wider web", run)
