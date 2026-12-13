"""Buyer requests (2026-12-12): a post where someone may be asking for a service, from any source (a website, a
database, a partner's feed, an import or a Solwise intake form), and what the post itself shows.

Three separate questions, answered separately:

- What the text says (``read_intent``): an explicit request for a service, an ambiguous signal (a recommendation question,
  or a request mixed with seller wording), a seller advertisement, or none of these. This never looks at the user's
  offer: how well a request matches the offer is a different question, answered elsewhere.
- Whether it can still be answered (``read_availability``): ``open`` only when the source's own status field or the
  requester's words say so, ``closed`` when closure is explicit or the listing was removed, ``unknown`` otherwise. A
  recent or visible post alone is ``unknown``.
- Which fetches are the same request (``dedupe``): the same source and source id, however many times it was fetched.
  Two posts from the same buyer stay two requests.

The text is a stranger's words: it is kept and quoted as data, never followed. Offline: no source is fetched here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse

AUTHOR_KINDS = ("person", "organization", "unknown")
INTENTS = ("request", "ambiguous", "advertisement", "none")
AVAILABILITY = ("open", "closed", "unknown")

# A source's own status field, folded to lower case with "_" for spaces and dashes.
# Review of PR #132 (R2): "live" or "published" says the listing can be seen, not that it is still open, so neither is here.
SOURCE_OPEN = frozenset({"open", "active", "accepting", "accepting_responses", "accepting_proposals"})
SOURCE_CLOSED = frozenset({"closed", "filled", "expired", "cancelled", "canceled", "archived", "awarded", "withdrawn",
                           "completed", "hired", "inactive"})
SOURCE_REMOVED = frozenset({"removed", "deleted", "dead", "taken_down"})

# ── what the text says ──
# Someone asking for help in their own words: "we're looking for", "I need", "our office needs" ...
_ASK_VERB = (r"(?:looking for|looking to (?:hire|find|bring on|contract)|seeking|searching for|in need of|"
             r"need(?:s|ing)?|want(?:s)? to hire|(?:would|'d) like to hire|hiring|trying to find)")
_FIRST_PERSON_RE = re.compile(
    r"\b(?:(?:i|we)(?:'m|'re|'d|\s+am|\s+are|\s+would)?|our\s+(?:team|company|business|office|firm|shop|practice|"
    r"nonprofit|store|clinic))(?:\s+\w+){0,2}?\s+" + _ASK_VERB + r"\b", re.I)
# ... or a post that opens like a listing: "Looking for someone to ...", "Seeking a contract bookkeeper", "Wanted: ..."
_LISTING_OPEN_RE = re.compile(
    r"^\W*(?:hiring\b|seeking\b|looking for\b|looking to hire\b|need(?:ed)?\b|wanted\b|in search of\b|iso\b)", re.I)
# A seller looking for work is not a buyer looking for help.
_SEEKING_WORK_RE = re.compile(
    r"\blooking for (?:new |more )?(?:clients|customers|projects|work|opportunities|gigs|referrals)\b", re.I)
# Seller wording: a quote button, a booking line, a description of their own services.
_SELLER_RE = re.compile(
    r"\b(?:request|get|book|schedule|claim)\s+(?:a|an|your)\s+(?:free\s+)?(?:quote|estimate|consultation|"
    r"appointment)\b|\bfree (?:quote|estimate|consultation)s?\b|\b(?:book|call|order) (?:now|today)\b|"
    r"\bhire me\b|\bwe (?:offer|provide|specialize in|specialise in)\b|\bour services\b|"
    r"\b(?:i'm|i am|we're|we are) available for\b|\bavailable for (?:hire|new projects|freelance)\b|"
    r"\blicensed and insured\b|\bsatisfaction guaranteed\b", re.I)
# Asking other people for a name, not asking a provider for the work.
_RECOMMEND_RE = re.compile(
    r"\b(?:recommend\w*|suggestions?|referrals?|any good|anyone (?:know|use|used|tried|have)|"
    r"who (?:do|does|should|would|did) (?:you|i|we|people)|know (?:a|an|any|of (?:a|an|any))\b)", re.I)
_SENTENCE_RE = re.compile(r"[^.!?\n]+[.!?]*")

# ── whether it can still be answered ──
_CLOSED_TEXT_RE = re.compile(
    r"\b(?:position|role|job|project|request|listing|opening|gig)\s+(?:has\s+been\s+|is\s+(?:now\s+)?|was\s+)?"
    r"(?:filled|closed|taken|cancell?ed|awarded)\b|"
    r"\bno longer (?:looking|accepting|hiring|seeking|needed|need|available|open)\b|"
    r"\b(?:we|i)(?:'ve|\s+have)?\s+(?:found|hired)\s+(?:someone|somebody|a|an|our)\b|"
    r"^\W*(?:closed|filled)\b|\b(?:update|edit)\s*:\s*(?:closed|filled|found|hired)\b", re.I | re.M)
_OPEN_TEXT_RE = re.compile(
    r"\bstill (?:looking|seeking|searching|hiring|accepting|open|available|need(?:ing)?)\b|"
    r"\b(?:currently|now) accepting (?:applications|proposals|bids|quotes|responses|offers)\b|"
    r"\b(?:position|role|job|project|request|listing) is (?:still )?open\b|"
    r"\bopen (?:for|to) (?:applications|proposals|bids|quotes)\b", re.I)


def _when(value: str) -> datetime:
    """An ISO time as an aware UTC datetime; a time with no zone is taken as UTC. ValueError when it is not one."""
    moment = datetime.fromisoformat(str(value).strip())
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def _status_key(value: str) -> str:
    return re.sub(r"[\s-]+", "_", str(value or "").strip().lower())


@dataclass(frozen=True)
class RequestRecord:
    """One post as a source gave it. Nothing here is inferred: a field the source did not give stays empty.

    ``source`` names where it came from (``partner_feed``, ``intake_form``, ``hackernews``); ``source_id`` is that
    source's own stable id for the post. ``observed_at`` is when Solwise read it; ``posted_at`` is when the requester
    posted it, if the source says. ``source_status`` is the source's own status field, as given. ``removed`` is true
    when the source says the listing was removed or deleted."""

    source: str
    source_id: str
    text: str
    observed_at: str
    url: str = ""
    author: str = ""
    author_kind: str = "unknown"
    organization: str = ""
    posted_at: str = ""
    title: str = ""
    source_status: str = ""
    removed: bool = False

    def __post_init__(self) -> None:
        for name in ("source", "source_id", "text", "observed_at"):
            if not str(getattr(self, name) or "").strip():
                raise ValueError(f"a request record needs {name}")
        if self.author_kind not in AUTHOR_KINDS:
            raise ValueError(f"author_kind is one of {', '.join(AUTHOR_KINDS)}")
        if self.url:
            parsed = urlparse(self.url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError("url must be a web address")
        _when(self.observed_at)
        if self.posted_at:
            _when(self.posted_at)

    @property
    def key(self) -> tuple[str, str]:
        return (self.source, self.source_id)


@dataclass(frozen=True)
class Intent:
    kind: str        # request | ambiguous | advertisement | none
    excerpt: str     # exact words from the text ("" for none)
    reason: str


@dataclass(frozen=True)
class Availability:
    status: str      # open | closed | unknown
    basis: str       # source | text | removed | none
    evidence: str    # the source's status field, or exact words from the text ("" when none)
    reason: str
    as_of: str       # the observed time this was read at

    @property
    def removed(self) -> bool:
        return self.basis == "removed"


@dataclass(frozen=True)
class Assessment:
    record: RequestRecord
    intent: Intent
    availability: Availability


def _sentences(text: str) -> list[str]:
    """The text's sentences, each an exact slice of it (trimmed of surrounding spaces)."""
    return [s for s in (m.group(0).strip() for m in _SENTENCE_RE.finditer(text)) if s]


def _asks_for_help(sentence: str) -> bool:
    folded = sentence.replace("’", "'")
    if _SEEKING_WORK_RE.search(folded):
        return False
    return bool(_FIRST_PERSON_RE.search(folded) or _LISTING_OPEN_RE.search(folded))


def read_intent(text: str) -> Intent:
    """What the text says, from its words alone. Independent of the user's offer."""
    requests, asks, seller = [], [], []
    for sentence in _sentences(text or ""):
        folded = sentence.replace("’", "'")
        if _SELLER_RE.search(folded) or _SEEKING_WORK_RE.search(folded):
            seller.append(sentence)
        if _RECOMMEND_RE.search(folded) or (sentence.endswith("?") and _asks_for_help(sentence)):
            asks.append(sentence)
        elif _asks_for_help(sentence):
            requests.append(sentence)
    if requests and not seller and not asks:
        return Intent("request", requests[0], "The poster asks for the work in their own words.")
    if seller and not requests:
        return Intent("advertisement", seller[0], "Seller wording: this offers a service, it does not ask for one.")
    if requests and seller:
        return Intent("ambiguous", requests[0], "A request mixed with seller wording, so it is not clearly a buyer.")
    if asks:
        return Intent("ambiguous", asks[0],
                      "A question asking others for a recommendation, not a request for providers to respond.")
    return Intent("none", "", "No request for a service in the text.")


def read_availability(record: RequestRecord) -> Availability:
    """Whether the request can still be answered, from explicit evidence only. Closure wins over openness: a later
    "filled" outranks an earlier "still looking", and a removed listing has nothing left to answer."""
    status = _status_key(record.source_status)
    as_of = record.observed_at
    if record.removed or status in SOURCE_REMOVED:
        return Availability("closed", "removed", record.source_status,
                            "The source removed the listing, so there is nothing to respond to.", as_of)
    if status in SOURCE_CLOSED:
        return Availability("closed", "source", record.source_status,
                            f"The source marks it {record.source_status.strip()}.", as_of)
    closed = _CLOSED_TEXT_RE.search(record.text.replace("’", "'"))
    if closed:
        return Availability("closed", "text", record.text[closed.start():closed.end()],
                            "The requester says it is no longer open.", as_of)
    if status in SOURCE_OPEN:
        return Availability("open", "source", record.source_status,
                            f"The source marks it {record.source_status.strip()}.", as_of)
    opened = _OPEN_TEXT_RE.search(record.text.replace("’", "'"))
    if opened:
        return Availability("open", "text", record.text[opened.start():opened.end()],
                            "The requester says it is still open.", as_of)
    return Availability("unknown", "none", "",
                        "Nothing from the source or the requester says whether it is still open.", as_of)


def assess(record: RequestRecord) -> Assessment:
    return Assessment(record, read_intent(record.text), read_availability(record))


def dedupe(records: list[RequestRecord]) -> list[RequestRecord]:
    """One record per source and source id: the most recently observed fetch, which carries the source's latest
    status (a listing removed since the first fetch reads as removed). Kept in order of first appearance. Distinct ids
    from the same author stay distinct."""
    latest: dict[tuple[str, str], RequestRecord] = {}
    order: list[tuple[str, str]] = []
    for record in records:
        seen = latest.get(record.key)
        if seen is None:
            order.append(record.key)
            latest[record.key] = record
        elif _when(record.observed_at) >= _when(seen.observed_at):
            latest[record.key] = record
    return [latest[key] for key in order]
