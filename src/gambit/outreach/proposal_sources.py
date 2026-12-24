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
import html as html_text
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

from html.parser import HTMLParser

from gambit.outreach.htmlparse import Block, Page, parse
from gambit.outreach.proposal_context import EMPTY
from gambit.outreach.proposal_manual import FOUND_STALE_DAYS, TIME_ZONES, quote_problem
from gambit.outreach.proposal_match import (Candidate, Capabilities, Fact, Stage, StageFailed, StageResult,
                                            StageUnavailable, _terms,
                                            version_of)
from gambit.outreach.proposal_requests import names_address
from gambit.research.safe_fetch import FetchBlocked, FetchedPage, SiteFetcher

try:   # optional (2026-12-19): main-text extraction of an already fetched page; without it the whole page is read
    import trafilatura as _trafilatura
except ImportError:   # pragma: no cover - exercised by monkeypatching in the tests
    _trafilatura = None
MAIN_TEXT_MIN_CHARS = 120   # a shorter main text is not trusted to hold the posting: the whole page is read instead

__all__ = ["CACHE_HOURS", "FOUND_DB_FILENAME", "SOURCES", "FoundStore", "MAIN_TEXT_MIN_CHARS", "Source", "curated_stage",
           "attribute", "extract_checked", "extract_posting", "keep_uncertain", "keep_whole_page", "main_text_view", "posting_view", "required_subject",
           "SEARCH_FETCH_SECONDS", "site_fetch", "web_stage", "within"]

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
    posting_link: str = ""            # a pattern every posting address on the listing matches ("" = any same-site link)


# The directory, checked live from Solwise on 2026-12-18 (read-only, one bounded search per source, robots.txt
# obeyed). A site that refuses, cannot be checked or builds its listings by script is manual: never fetched, never
# worked around, and never reported as "no matches". Proposed additions wait for the owner's review.
SOURCES: tuple[Source, ...] = (
    Source("devnetjobs", "DevNetJobs: consultancies and RFPs", "https://devnetjobs.org/",
           ("general", "evaluation", "research", "training", "communications", "strategy"), "html_listing",
           "The home page lists open postings; each posting page carries the buyer's own terms of reference.",
           "Postings marked for value members are never followed (they need a paid membership to read).",
           r"^https://devnetjobs\.org/jobdescription\.aspx\?job_id=\d+$"),
    Source("unjobnet", "UN Job Net: consultancies", "https://www.unjobnet.org/jobs?keywords=Consultant",
           ("general", "evaluation", "research", "training", "communications", "humanitarian"), "html_listing",
           "Each listing summarises a UN or development-bank posting and links to the agency's own site.",
           "Most agencies take applications through their own portal, which holds or blocks a request here.",
           r"^https://www\.unjobnet\.org/jobs/detail/[\w-]+$"),
    Source("pnd-rfps", "Philanthropy News Digest: RFPs", "https://philanthropynewsdigest.org/rfps",
           ("general", "grants", "evaluation", "strategy"), "manual",
           "Open the RFP listings on Candid's site and follow a listing to the issuing organization's page.",
           "Moved: philanthropynewsdigest.org now redirects (robots.txt included) to candid.org, whose robots.txt "
           "cannot be read (HTTP 403), so Solwise does not read it."),
    Source("reliefweb-jobs", "ReliefWeb: jobs and consultancies", "https://reliefweb.int/jobs", ("general",
           "evaluation", "research", "humanitarian"), "manual",
           "Listings are posted by the hiring organization; the posting page names how to apply.",
           "Unavailable to Solwise: reliefweb.int answers robots.txt with HTTP 202 (a check page), and the ReliefWeb "
           "API's robots.txt asks automated tools not to read it."),
    Source("ungm-notices", "UN Global Marketplace: notices", "https://www.ungm.org/Public/Notice",
           ("evaluation", "research", "training"), "manual",
           "Each notice links to the issuing agency's documents.",
           "Unavailable to Solwise: the notice list is filled in by a script after the page loads, so the page Solwise "
           "reads lists no notices. Many notices also require supplier registration."),
    Source("chronicle-jobs", "Chronicle of Philanthropy: jobs", "https://jobs.philanthropy.com",
           ("fundraising", "communications", "general"), "manual",
           "Listings link to the employer's posting.",
           "Unavailable to Solwise: its robots.txt cannot be read (HTTP 403). Mostly employment."),
    Source("candid-learning", "Candid: consultant requests", "https://candid.org/find-funding/requests-for-proposals",
           ("general", "strategy"), "manual", "Lists the requests formerly on Philanthropy News Digest.",
           "Unavailable to Solwise: its robots.txt cannot be read (HTTP 403)."),
    Source("idealist", "Idealist", "https://www.idealist.org", ("general",), "manual",
           "Search results are built by scripts; open the site and follow a posting to the organization's page.",
           "Its pages load, but the listings are not in them, so Solwise does not read it."),
    Source("devex", "Devex funding and jobs", "https://www.devex.com/funding", ("evaluation", "research"), "manual",
           "Most tenders need a paid membership to read in full; never fetched."),
    Source("linkedin", "LinkedIn jobs", "https://www.linkedin.com/jobs", ("general",), "manual",
           "Needs a signed-in account; never fetched."),
)


def site_fetch(url: str, *, total_timeout: float | None = None) -> FetchedPage:
    """The app's fetcher: one safe-fetcher run per address (its own host, robots.txt and limits)."""
    return SiteFetcher(url, **({"total_timeout": total_timeout} if total_timeout is not None else {})).fetch_page(url)


# 2026-12-19 (deployment): every page one search reads, together. The safe fetcher's own limits apply per page
# (10 s per operation, 45 s per page), and a search reads up to MAX_FETCHES pages, so without this a few slow sites
# could keep the search request open past the Cloudflare tunnel's limit (about 100 s to the first response byte, then
# a 524 error to the user while the search went on). The search stops reading when this runs out: the stages say so
# and the results already found are kept.
SEARCH_FETCH_SECONDS = 60.0


def within(fetch: Fetcher, seconds: float = SEARCH_FETCH_SECONDS,
           clock: Callable[[], float] = time.monotonic) -> Fetcher:
    """``fetch`` with one deadline for a whole search: after ``seconds`` every further read is refused, and the safe
    fetcher is never given more time than is left."""
    end = clock() + seconds

    def timed(url: str) -> FetchedPage:
        left = end - clock()
        if left <= 0:
            raise FetchBlocked("deadline", "The search reached its time limit for reading pages.")
        if fetch is site_fetch:
            return site_fetch(url, total_timeout=min(left, 45.0))
        return fetch(url)
    return timed


# --------------------------------------------------------------------------------------------- reading a posting
_EMAIL = re.compile(r"[\w.%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_MONTHS = {m: i for i, m in enumerate(("january february march april may june july august september october "
                                       "november december").split(), 1)}
_MONTHS |= {m[:3]: i for m, i in list(_MONTHS.items())} | {"sept": 9}   # "11 Jan 2027" (seen live, 2026-12-18)
# A numeric date is read only when its order is certain (2026-12-18): a stated format, or a part above 12.
_DATE = re.compile(r"(?P<m1>[A-Z][a-z]+)\.? (?P<d1>\d{1,2}),? (?P<y1>\d{4})|(?P<d2>\d{1,2}) (?P<m2>[A-Z][a-z]+)\.?,? "
                   r"(?P<y2>\d{4})|(?P<iso>\d{4}-\d{2}-\d{2})|\b(?P<n1>\d{1,2})/(?P<n2>\d{1,2})/(?P<ny>\d{4})\b"
                   r"(?:\s*\((?P<fmt>(?i:MM/DD/YYYY|DD/MM/YYYY))\))?")
_NUMERIC_ORDER_UNCLEAR = "unclear"


def _read_date(m: re.Match[str]) -> date | str | None:
    """The date in one match; _NUMERIC_ORDER_UNCLEAR when it could be day/month or month/day; None when unreadable."""
    try:
        if m["iso"]:
            return date.fromisoformat(m["iso"])
        if m["ny"]:
            a, b, year = int(m["n1"]), int(m["n2"]), int(m["ny"])
            fmt = (m["fmt"] or "").upper()
            if fmt == "MM/DD/YYYY" or (not fmt and a <= 12 < b):
                return date(year, a, b)
            if fmt == "DD/MM/YYYY" or (not fmt and b <= 12 < a):
                return date(year, b, a)
            return date(year, a, b) if a == b else _NUMERIC_ORDER_UNCLEAR
        month = _MONTHS[(m["m1"] or m["m2"]).lower()]
        return date(int(m["y1"] or m["y2"]), month, int(m["d1"] or m["d2"]))
    except (KeyError, ValueError):
        return None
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
                            r"\s+(also\s+|instead\s+)?be\s+(submitted|sent|e-?mailed|received|delivered)\b"   # "may also be"
                            r"|\b(proposals?|bids?|applications?|quotations?|offers?)\s+(are\s+)?(due|close)\b", re.I)
# "virtual" alone also describes how something is delivered ("a virtual training course", seen live 2026-12-18), so
# only virtual work counts.
_REMOTE = re.compile(r"\b(remote(ly)?|work(ed|ing|s)? virtually|virtual (position|role|assignment|consultancy|engagement|"
                     r"contract)|from anywhere|home-based|work from home)\b", re.I)
# "This is not a remote position" names the word and says the opposite (independent test, 2026-12-23)
_NOT_REMOTE = re.compile(r"\b(?:not|no|never|cannot|can't|isn't)\b[^.;]{0,40}\b(?:remote(?:ly)?|virtual(?:ly)?|from home|from anywhere|home-based)\b|\bremote(?: \w+){0,3} (?:is|are) (?:not|un)\w*", re.I)
_ONSITE = re.compile(r"\b(on[- ]?site|in-person|in person|relocat\w*|must travel|travel (is )?required)\b", re.I)
_SOLO = re.compile(r"\b(individual consultants?|independent consultants?|individuals? (or|and) (firms?|organi[sz]ations?)"
                   r"|(firms?|organi[sz]ations?) (or|and) individuals?|sole proprietors?|individuals? may apply)\b", re.I)
# 2026-12-19 (review): "only registered firms may apply" and "individuals are not eligible" also say it.
_FIRMS_ONLY = re.compile(r"\b(firms only|only (registered |legally registered )?(firms|companies)|must be a (registered )?"
                         r"(firm|company)|no individual|(individuals?|individual consultants?) (are|is) not eligible|"
                         r"not open to individuals?)", re.I)
# 2026-12-19 (review): a buyer's required email subject. "subject to approval" or "the subject of the study" is not one.
_SUBJECT = re.compile(r"\b(subject[- ](lines?|headings?|fields?)|e-?mail subject|(in|as|with|use|under) (the|this|a|your) "
                      r"(e-?mail )?subject\b|subject\s*:|subject (must|should|shall) (read|be|include|state|contain|"
                      r"reference))", re.I)
_QUOTED = re.compile(r'"([^"]{1,250})"|\u201c([^\u201c\u201d]{1,250})\u201d|\u2018([^\u2018\u2019]{1,250})\u2019')
# Words that say the subject is a pattern to fill in, or needs more than the quoted words: never read as exact.
_SUBJECT_OPEN = re.compile(r"[\[\]<>{}]|\.\.\.|\u2026|\b(your|the consultant'?s?|applicant'?s?|bidder'?s?|vendor'?s?) "
                           r"(full |own )?(name|company|organi[sz]ation|firm)\b|\bfollowed by\b|\bXXX\b", re.I)
SUBJECT_MAX = 200
# 2026-12-19 (review): how a found subject's spacing was read. The page's text is read as a browser displays it: runs
# of spaces, line breaks, tabs and non-breaking spaces show as one plain space. Letters, digits, punctuation, quotes
# inside the subject and letter case are kept unchanged. So a found subject is labelled "as the posting displays it",
# never "exactly as written".
SUBJECT_SPACING = "as displayed"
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
_UNPAID = re.compile(r"\b(does|do|will|shall|would) not (charge|request|require|ask for)\b|\bnever (charges?|asks? for)\b"
                     r"|\b(no|without|free of|waived?)\b[^.,;]{0,15}\b(fees?|charge|cost|payment)\b|\bfree (of charge|to "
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


_LD_SCRIPT = re.compile(r"<script[^>]+type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.I | re.S)


def _structured(raw_html: str) -> list[Any]:
    """The page's JSON-LD blocks read tolerantly (2026-12-18): the first object of each block, so a stray character
    after it (seen live on DevNetJobs) does not lose the posting's structured details. Data only, never run."""
    out: list[Any] = []
    decoder = json.JSONDecoder()
    for raw in _LD_SCRIPT.findall(raw_html)[:10]:
        try:
            node, _ = decoder.raw_decode(raw.strip())
        except ValueError:
            continue
        out.append(node)
    return out


def _job_posting(nodes: Iterable[Any]) -> dict[str, Any] | None:
    """The first schema.org JobPosting in ``nodes`` (a list, a node or an ``@graph``), or None."""
    stack = list(nodes)
    while stack:
        node = stack.pop(0)
        if isinstance(node, list):
            stack[:0] = node
        elif isinstance(node, dict):
            kind = node.get("@type")
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                return node
            if isinstance(node.get("@graph"), list):
                stack[:0] = node["@graph"]
    return None


def main_text_view(page: Page, raw_html: str) -> Page | None:
    """The page's main text (2026-12-19), read by Trafilatura from the HTML the safe fetcher already returned (it never
    downloads or follows anything itself): the article without menus, sidebars, footers and other listings. Links,
    ``mailto:`` addresses and their context stay the whole page's (an address in a link alone is never read as a
    proposal instruction: only the buyer's own sentences are). None when Trafilatura is not installed, fails, or finds
    too little text to hold a posting, so the whole page is read as before."""
    if _trafilatura is None or not isinstance(raw_html, str) or not raw_html.strip():
        return None
    try:
        out = _trafilatura.extract(raw_html, url=page.url or None, output_format="html", include_links=True,
                                   include_tables=True, include_comments=False, include_images=False,
                                   favor_recall=True, deduplicate=False, with_metadata=False)
    except Exception:   # website text is untrusted: a page Trafilatura cannot read is read whole instead
        return None
    if not isinstance(out, str) or not out.strip():
        return None
    body = parse(page.url, out)
    if sum(len(line) for b in body.blocks for line in b.lines) < MAIN_TEXT_MIN_CHARS:
        return None
    return replace(page, blocks=body.blocks)


def _reading(page: Page, raw_html: str, *, main: bool = True) -> tuple[Page, str]:
    """(view, how it was read): "posting" (a schema.org JobPosting description), "main" (Trafilatura's main text) or
    "page" (the whole page)."""
    nodes = page.jsonld or _structured(raw_html)
    job = _job_posting(nodes)
    description = job.get("description") if job else None
    if not isinstance(description, str) or not description.strip():
        whole = page if page.jsonld or not nodes else replace(page, jsonld=nodes)
        if main and (view := main_text_view(whole, raw_html)) is not None:
            return view, "main"
        return whole, "page"
    return posting_view(page, raw_html), "posting"


def extract_checked(page: Page, raw_html: str, url: str, checked_at: str, **kw: Any) -> Candidate | None:
    """``extract_posting`` on the posting's own words (2026-12-19), checked against the rest of the page whenever a
    narrower reading was used: a schema.org JobPosting description ("posting") or Trafilatura's main text ("main").
    A narrower reading may only add review, never remove what the rest of the page shows (2026-12-19, review). Each
    sentence outside the narrow reading is attributed (``attribute``):

    - site navigation, headers and footers, and adverts with nothing about this posting are left out;
    - a sentence about this posting (proposals, bids, submitting, this request, or the buyer by name) counts as the
      whole page would count it: a paid requirement blocks, a conflict holds (``keep_whole_page``);
    - any other sentence is uncertain: what it would block or hold becomes an explicit review reason instead, never a
      block and never silently dropped (``keep_uncertain``).

    When the narrow reading names no buyer or title, the whole page is read as before."""
    view, how = _reading(page, raw_html)
    found = extract_posting(view, url, checked_at, **kw)
    if how == "page":
        return found
    whole_page = _reading(page, raw_html, main=False)[0] if how == "main" else _plain(page, raw_html)
    if found is None:
        return extract_posting(whole_page, url, checked_at, **kw)
    inside = _norm(" ".join(_sentences(view)))
    chrome = _chrome_text(raw_html) | {_norm(link.text) for link in page.links if link.text.strip()}
    sure, unsure = [], []
    for sentence in _sentences(whole_page):
        if _norm(sentence) in inside:
            continue
        kind = attribute(sentence, chrome, found.buyer)
        if kind == "posting":
            sure.append(sentence)
        elif kind == "uncertain":
            unsure.append(sentence)
    if not sure and not unsure:
        return found
    narrow = _sentences(view)
    certain = extract_posting(_as_page(view, narrow + sure), url, checked_at, **kw)
    out = keep_whole_page(found, certain, url) if certain is not None else found
    if unsure:
        widest = extract_posting(_as_page(view, narrow + sure + unsure), url, checked_at, **kw)
        if widest is not None:
            out = keep_uncertain(out, certain or found, widest, url)
    return out


def _norm(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def _as_page(view: Page, sentences: list[str]) -> Page:
    """``view`` holding exactly ``sentences`` (one per line), with the page's own title, links and structured data."""
    return replace(view, blocks=[Block(heading="", lines=list(sentences))])


def _plain(page: Page, raw_html: str) -> Page:
    """The whole page as parsed, with its structured data but read as plain text (never its posting description)."""
    nodes = page.jsonld or _structured(raw_html)
    return page if page.jsonld or not nodes else replace(page, jsonld=nodes)


class _Chrome(HTMLParser):
    """The text inside a page's navigation, header, footer and menus (``nav``, ``header``, ``footer``, ``menu`` and
    their ARIA roles), one normalised line per element."""
    TAGS = {"nav", "header", "footer", "menu"}
    ROLES = {"navigation", "banner", "contentinfo", "menu", "menubar"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth: list[str] = []
        self.parts: list[list[str]] = []
        self.out: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        role = (dict(attrs).get("role") or "").strip().lower()
        if tag in self.TAGS or role in self.ROLES:
            self.depth.append(tag)
            self.parts.append([])

    def handle_endtag(self, tag: str) -> None:
        if self.depth and self.depth[-1] == tag:
            self.depth.pop()
            text = _norm(" ".join(self.parts.pop()))
            if text:
                self.out.add(text)
                if self.parts:
                    self.parts[-1].append(text)

    def handle_data(self, data: str) -> None:
        if self.parts:
            self.parts[-1].append(data)


def _chrome_text(raw_html: str) -> set[str]:
    try:
        reader = _Chrome()
        reader.feed(raw_html if isinstance(raw_html, str) else "")
        reader.close()
        return reader.out
    except Exception:   # untrusted markup: nothing is treated as navigation, so everything stays attributable
        return set()


# What says a sentence is about this posting: its proposals, bids, submission or response, or "this request".
_ABOUT_POSTING = re.compile(r"\b(proposals?|bids?|bidders?|bidding|submi(t|ts|tted|tting|ssions?)|respond(ing|ents?)?|"
                            r"responses?|tenders?|quotations?|this (request|posting|rfp|rfq|solicitation|assignment|"
                            r"consultancy|contract|opportunity|project|position|engagement|call)|rfps?|rfqs?|"
                            r"terms of reference|expressions? of interest|applicants?|apply(ing)? for|eligib\w*|"
                            r"(may|may not|must|can|cannot|to) apply)\b", re.I)
# An advert or site offer, when it says nothing about this posting.
_ADVERT = re.compile(r"\b(membership|members only|subscribe|subscription|newsletter|advertis\w*|sponsored|premium|"
                     r"upgrade|donate|per month|a month|per year|a year|free trial|sign up for|create an account|"
                     r"other (jobs|listings|postings|opportunities)|similar (jobs|listings|postings)|related (jobs|"
                     r"listings|postings)|cookies?)\b", re.I)


# A site's own safety notice ("no genuine employer charges a fee to apply ... treat it as a scam"): it says that no fee
# is charged, on every page of the site, so it is never read as this posting's paid requirement (seen live, 2026-12-19).
_SITE_NOTICE = re.compile(r"\b(scams?|fraud(ulent|sters?)?|phishing)\b|\bno (genuine |legitimate |reputable )?"
                          r"(employers?|organi[sz]ations?|recruiters?) (will |would )?(ever )?(charges?|asks?)\b|"
                          r"\bnever (charges?|asks? for) (a |any )?(fees?|payment|money)\b", re.I)


def attribute(sentence: str, chrome: set[str], buyer: str) -> str:
    """"navigation", "advert", "posting" or "uncertain" for a sentence outside the narrow reading. A site's scam or
    fraud notice that does not name the buyer counts as an advert (a site notice). Navigation is text
    inside the page's navigation, header, footer or menus, or a link's own text, with nothing about this posting; an
    advert is a site offer with nothing about this posting. Outside those, a sentence that names the posting's
    proposals, bids or submission, or the buyer, is the posting's. Anything else, including navigation that does name
    them, is uncertain, and is never dropped silently."""
    text = _norm(sentence)
    if _SITE_NOTICE.search(sentence) and not (buyer and _norm(buyer) in text):
        return "advert"
    about = bool(_ABOUT_POSTING.search(sentence)) or bool(buyer and _norm(buyer) in text)
    if text in chrome or any(text and text in c for c in chrome):
        return "uncertain" if about else "navigation"   # a menu's "Submit a proposal" is not this posting's instruction
    if about:
        return "posting"
    if _ADVERT.search(sentence):
        return "advert"
    return "uncertain"


_OUTSIDE = "read outside the posting text used, on"
_UNSURE = "found elsewhere on"


def keep_whole_page(found: Candidate, whole: Candidate, url: str) -> Candidate:
    """``found`` (the narrow reading) with everything ``whole`` (it plus the page's sentences about this posting)
    would block or hold on: a paid requirement blocks, every other difference is a conflict (Needs review)."""
    return _merge(found, whole, url, sure=True)


def keep_uncertain(out: Candidate, base: Candidate, widest: Candidate, url: str) -> Candidate:
    """``out`` with a review reason for everything ``widest`` (also the page's sentences of uncertain attribution)
    shows beyond ``base``. Nothing here blocks: a paid requirement of uncertain attribution holds for review."""
    return _merge(out, widest, url, sure=False, base=base)


def _merge(found: Candidate, other: Candidate, url: str, *, sure: bool, base: Candidate | None = None) -> Candidate:
    base = base or found
    fields = dict(found.fields)
    where = f"{_OUTSIDE} {url}" if sure else f"{_UNSURE} {url}, not clearly part of this posting: check it"
    added: list[str] = []
    for x in other.conflicts:
        if x not in base.conflicts and x not in found.conflicts:
            added.append(f"{x} ({where})")
    paid = other.fields.get("paid")
    if paid and not base.fields.get("paid") and not fields.get("paid"):
        if sure:
            fields["paid"] = paid   # blocks, as the whole page did
        added.append(f'a paid requirement ({where}): "{str(paid)[:160]}"')
    for name, label, said in (("email", "a proposal email", "instruction"),
                              ("deadline_date", "a deadline", "deadline_text")):
        if (w := other.fields.get(name)) and w != base.fields.get(name) and w != fields.get(name):
            added.append(f'the page also shows {label} ({w}) that the posting text used does not ({where}): '
                         f'"{str(other.fields.get(said) or "")[:160]}"')
    geo_other, geo_base = other.evidence.get("geography"), base.evidence.get("geography")
    if geo_other is not None and (geo_base is None or geo_base.text != geo_other.text):
        added.append(f'a location requirement ({where}): "{geo_other.text[:160]}"')
    o_said, o_subject = str(other.fields.get("subject_instruction") or ""), str(other.fields.get("subject") or "")
    if o_said and (o_subject != str(base.fields.get("subject") or "") or not base.fields.get("subject_instruction")):
        if not any(x.startswith(("the posting asks for a specific email subject", "more than one required email"))
                   for x in other.conflicts if x not in base.conflicts):
            added.append(f'a required email subject ({where}): "{o_said[:160]}"')
        # never drafted with a subject the narrow reading alone chose, nor with none: held until reviewed
        fields.update(subject="", subject_instruction=o_said, subject_source=url)
        fields.pop("subject_spacing", None)
    added = [x for x in dict.fromkeys(added) if x not in found.conflicts]
    if not added and fields == found.fields:
        return found
    evidence, missing = dict(found.evidence), found.missing
    payment_doubt = paid and not base.fields.get("paid") or any(
        x.startswith("responding may need") for x in other.conflicts if x not in base.conflicts)
    if "free" in evidence and payment_doubt:
        del evidence["free"]   # "free to respond" no longer stands on the narrow reading alone
        missing = tuple(dict.fromkeys((*missing, "free")))
    version = version_of({"base": found.version, "fields": fields, "evidence": {k: v.text for k, v in evidence.items()},
                          "conflicts": added})
    return replace(found, fields=fields, evidence=evidence, missing=missing, conflicts=found.conflicts + tuple(added),
                   version=version)


def posting_view(page: Page, raw_html: str) -> Page:
    """The posting's own words (2026-12-18). When the page publishes the posting as a schema.org JobPosting with a
    description, only its title, hiring organization and description are read, without the site's menus, adverts,
    membership offers and other listings around it. Otherwise the page as parsed (``_reading`` then tries the main
    text). The address stays the page's own, so every fact keeps its source."""
    nodes = page.jsonld or _structured(raw_html)
    job = _job_posting(nodes)
    description = job.get("description") if job else None
    if not isinstance(description, str) or not description.strip():
        return page if page.jsonld or not nodes else replace(page, jsonld=nodes)
    if "<" not in description and "&lt;" in description:
        description = html_text.unescape(description)   # some sites publish the description as escaped HTML
    body = parse(page.url, f"<html><body>{description}</body></html>")
    title = " ".join(str(job.get("title") or "").split()) or page.title
    return replace(page, title=title, blocks=body.blocks, jsonld=[job])


def _sentences(page: Page) -> list[str]:
    """The page's text as sentences (2026-12-18, layouts seen live). A short label line ending in a colon ("Closing
    Date:") is joined with the line after it. A longer line ending in a colon ("... must be submitted by email ...
    to:") is joined with up to three short lines after it, stopping at the first that gives an address, so an
    instruction and the inbox it names are read together, in the buyer's words and order."""
    lines = [" ".join((line or "").split()) for block in page.blocks for line in [block.heading, *block.lines]]
    lines = [line for line in lines if line]
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.endswith(":") and len(line) <= 40 and i < len(lines):
            line, i = f"{line} {lines[i]}", i + 1
        elif line.endswith(":"):
            joined = 0
            while joined < 3 and i < len(lines) and len(lines[i]) <= 80 and not _EMAIL.search(line):
                line, i, joined = f"{line} {lines[i]}", i + 1, joined + 1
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
        if not _DEADLINE_WORDS.search(s) or not _DATE.search(s):
            continue
        kind = _kind(s)
        if kind == "questions":
            continue
        if kind == "mixed":
            conflicts.append(f'one sentence gives a deadline for questions and for proposals: "{s[:160]}"')
            continue
        read = [(match, _read_date(match)) for match in _DATE.finditer(s)]
        m, day = next(((match, d) for match, d in read if isinstance(d, date)), (None, None))
        if m is None or day is None:
            unclear = next((match[0] for match, d in read if d == _NUMERIC_ORDER_UNCLEAR), "")
            if unclear:
                conflicts.append(f'the deadline date "{unclear}" could be day/month or month/day: "{s[:160]}"')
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
        said = "; ".join(f'"{c[:120]}"' for c in dict.fromkeys(instructions[:3]))   # the buyer's own sentences
        conflicts.append(f"more than one proposal email ({', '.join(sorted(emails))}): {said}")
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
    if remote := next((s[:400] for s in sentences if _REMOTE.search(s) and not _NOT_REMOTE.search(s)), ""):
        facts["remote"] = Fact(remote, url, checked_at)
        if onsite := first(_ONSITE):
            conflicts.append(f'remote work, but also "{onsite[:160]}"')
    if (solo := first(_SOLO)) and not _FIRMS_ONLY.search(solo):   # "individual consultants are not eligible" is not one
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
    subject, conflicts_subject = required_subject(clauses)
    conflicts += conflicts_subject
    budget = first(_BUDGET, 200)
    quote = next((s for s in sentences if quote_problem(s) is None and _terms(s) & _terms(scope) and s != scope), "")
    fields = {"buyer": buyer[:120], "source_url": url, "scope": scope, "budget": budget, "email": email,
              "instruction": instruction, "quote": quote, "paid": paid, "added_from": origin,
              **({"found_via": via} if via else {}),
              **({"subject": subject[0], "subject_instruction": subject[1][:400], "subject_source": url,
                  **({"subject_spacing": SUBJECT_SPACING} if subject[0] else {})} if subject else {}),
              "deadline_date": "", "deadline_time": "", "deadline_tz": "", "deadline_text": "", **deadline}
    key = "f-" + hashlib.sha256(f"{buyer.lower()}|{url}".encode()).hexdigest()[:14]
    payload = {"fields": fields, "evidence": {k: asdict(v) for k, v in facts.items()}}
    version = version_of({**payload, "checked_at": None, "evidence": {k: v["text"] for k, v in payload["evidence"].items()}})
    # all its words, for the words a profile excludes: "must stay on WordPress" can stand in any sentence (2026-12-23)
    return Candidate(key, origin, {**fields, "full_text": " ".join(sentences)[:12_000]}, facts, version, EMPTY, tuple(dict.fromkeys(missing)),
                     tuple(conflicts), source_name, tuple(notes))


def required_subject(clauses: list[str]) -> tuple[tuple[str, str] | None, list[str]]:
    """((subject, instruction) or ("", instruction) or None, conflicts) for the buyer's required email subject
    (2026-12-19, review). It is read only as one quoted text in a clause that asks for a subject, with its words and
    punctuation unchanged and its spacing as the page displays it (``SUBJECT_SPACING``). A clause that asks for a subject without one exact text (no quotes, more than one,
    a pattern to fill in such as "[your name]", or more words than the quote) gives ("", instruction): the request is
    held and never drafted with another subject. Two different subjects are a conflict."""
    asked = [c for c in clauses if _SUBJECT.search(c)]
    if not asked:
        return None, []
    read: dict[str, str] = {}
    unclear = ""
    for clause in asked:
        spans = list(dict.fromkeys(" ".join(next(g for g in m.groups() if g is not None).split())
                                   for m in _QUOTED.finditer(clause)))
        if len(spans) != 1 or not spans[0] or len(spans[0]) > SUBJECT_MAX or _SUBJECT_OPEN.search(clause):
            unclear = unclear or clause
        else:
            read.setdefault(spans[0], clause)
    conflicts = []
    if len(read) > 1:
        conflicts.append(f"more than one required email subject ({'; '.join(repr(x) for x in sorted(read))})")
        return ("", next(iter(read.values()))), conflicts
    if unclear:
        conflicts.append(f'the posting asks for a specific email subject that could not be read exactly: "{unclear[:160]}"')
        return ("", unclear), conflicts
    text, clause = next(iter(read.items()))
    return (text, clause), conflicts


def _follow_official(page: Page, base: str, fetch: Fetcher, budget: list[int]) -> tuple[Page, str, str] | None:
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
                return parse(got.url, got.html), got.html, got.url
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
          listing: bool) -> tuple[Candidate | None, str]:
    """One posting: the page itself, then the buyer's own posting when a listing page links to one. Returns the
    candidate with "read", or None with "unreadable" (no buyer or title found) or "no_budget" (fetch limit reached)."""
    if budget[0] <= 0:
        return None, "no_budget"
    budget[0] -= 1
    got = fetch(url)
    page = parse(got.url, got.html)
    if listing and (official := _follow_official(page, got.url, fetch, budget)) is not None:
        # The linked page is not assumed to be the buyer's own (2026-12-18): it is read as unconfirmed unless its own
        # proposal email is on its own web address, and it keeps the listing it was reached from.
        followed, raw, where = official
        found = extract_checked(followed, raw, where, _now(), origin=origin, source_name=source_name, listing=True,
                                via=got.url)
        if found is not None:
            return found, "read"
    found = extract_checked(page, got.html, got.url, _now(), origin=origin, source_name=source_name, listing=listing)
    return found, "read" if found is not None else "unreadable"


def _why(error: Exception) -> str:
    """A failure in words, safe to show: the fetcher's own reason, else the kind of error (never its details)."""
    if isinstance(error, FetchBlocked):
        return error.message.rstrip(".")
    return f"the page could not be read ({type(error).__name__})"


def _posting_links(listing: Page, base: str, source: Source, words: set[str]) -> tuple[int, list[str], list[str]]:
    """(postings listed at all, the consultancy or request postings among them, those sharing words with the
    approved facts). Same site only; with ``source.posting_link`` only addresses matching it count as postings."""
    host = urlsplit(base).hostname
    pattern = re.compile(source.posting_link) if source.posting_link else None
    listed: set[str] = set()
    requests: list[str] = []
    relevant: list[str] = []
    for link in listing.links:
        url = urljoin(base, link.href)
        if urlsplit(url).hostname != host or (pattern is not None and not pattern.match(url)):
            continue
        is_request = bool(_POSTING_LINK.search(f"{link.text} {link.context}"))
        if pattern is not None or is_request:
            listed.add(url)
        if is_request:
            requests.append(url)
            if _terms(link.text) & words:
                relevant.append(url)
    return len(listed), list(dict.fromkeys(requests)), list(dict.fromkeys(relevant))


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def curated_stage(fetch: Fetcher, sources: Iterable[Source] = SOURCES) -> Stage:
    """Stage 2: the curated listing pages relevant to the approved capabilities, and the postings they link to.
    Each source reports what happened to it (2026-12-18): read, refused, unreadable or no listed posting relevant,
    so an unavailable source or a broken page is never shown as "no matches". One source failing keeps the others."""
    def run(caps: Capabilities, on: date) -> StageResult:
        chosen = [s for s in sources if _relevant(s, caps)]
        if not chosen:
            raise StageUnavailable("No curated source lists this kind of work yet.")
        words = _terms(" ".join([caps.service, *[f.text for f in caps.facts]]))
        budget, out, notes, refused = [MAX_FETCHES], [], [], 0
        for source in chosen:
            if budget[0] <= 0:
                notes.append(f"{source.name}: not read, the search reached its limit of {MAX_FETCHES} pages.")
                continue
            try:
                budget[0] -= 1
                got = fetch(source.url)
                listing = parse(got.url, got.html)
            except Exception as error:   # one source that cannot be fetched or read never loses the others
                refused += 1
                notes.append(f"{source.name}: the listing page was not read: {_why(error)}.")
                continue
            listed, requests, relevant = _posting_links(listing, got.url, source, words)
            if not listed:
                notes.append(f"{source.name}: the listing page was read but showed no posting links, so it may have "
                             "changed; nothing was matched from it.")
                continue
            if not requests:
                notes.append(f"{source.name}: {_count(listed, 'posting', 'postings')} listed, none a consultancy or "
                             "request for proposals.")
                continue
            if not relevant:
                kinds = _count(len(requests), "consultancy or request", "consultancies or requests")
                notes.append(f"{source.name}: {kinds} listed, none sharing words with your approved facts.")
                continue
            tried = relevant[:MAX_POSTINGS_PER_SOURCE]
            read = unreadable = skipped = 0
            failed: list[str] = []
            for url in tried:
                try:
                    found, status = _read(url, fetch, budget, origin="curated", source_name=source.name, listing=True)
                except Exception as error:   # nor does one posting that cannot be fetched or read
                    failed.append(_why(error))
                    continue
                if found is not None:
                    read += 1
                    out.append(found)
                elif status == "unreadable":
                    unreadable += 1
                else:
                    skipped += 1
            parts = [f"{source.name}: {read} of {_count(len(tried), 'relevant posting', 'relevant postings')} read"]
            if unreadable:
                parts.append(f"{_count(unreadable, 'page', 'pages')} did not show a buyer and a title, so "
                             f"{'it was' if unreadable == 1 else 'they were'} not used")
            if failed:
                parts.append(f"{_count(len(failed), 'page', 'pages')} could not be read ({failed[0]})")
            if skipped:
                parts.append(f"{skipped} not read (the search reached its limit of {MAX_FETCHES} pages)")
            notes.append("; ".join(parts) + ".")
        if refused == len(chosen):
            raise StageFailed(" ".join(notes))
        return StageResult(out, notes)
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
                    found, _ = _read(url, fetch, budget, origin="web", source_name="Web search", listing=True)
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
