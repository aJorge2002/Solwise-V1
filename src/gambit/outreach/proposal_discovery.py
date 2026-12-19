"""Verified proposal requests to choose from (Phase 3, 2026-12-18).

The list is a file kept by hand (``proposal_discovery.json`` beside ``outreach.db``): each record holds one public
request that a person verified against the buyer's own posting and any amendments, with the buyer's words for the
remote, individual-applicant, project and free-to-respond terms. Nothing here collects, fetches or checks a posting:
Solwise never opens the source.

A record is shown only when the Phase 2 form would accept its fields (``parse_form``) and it already meets the pilot
criteria on paper: a deadline with its cutoff time and published time zone, a proposal email that the buyer's
instruction names, no paid second service, and the buyer's words for remote work and individual applicants. Others
are counted, not shown.

A record may also carry the buyer's required email subject (its exact text, the instruction that names it and its
source) and the posting's contract terms (each in the buyer's words, with its source). They are kept whole: a subject
or term that is blank, too long to show whole, or without a public source keeps the record out, and a subject must
appear in its instruction exactly as written. Contract terms are shown apart from where applicants may be, and showing
them never confirms that the user meets them (2026-12-18, RISE handoff review).

A record may also carry reviewer context (``review_context``, see ``proposal_context``): reviewer notes, eligibility
caveats, location restrictions or preferences and a recheck date. The ``evidence`` values are the buyer's words only;
the reviewer's own reading goes in that context, never in ``evidence``. A broken context keeps the record out, so a
caveat is never dropped on the way to the list (2026-12-18, AWID and RISE handoff review).

Taking a request copies its fields, its required subject and contract terms, its reviewer context and the buyer's
words for each fact, and where it came from (``handoff``) into
the owner's one Phase 2 request (``ManualRequestStore.add``) and confirms nothing: the owner still confirms every fact against the posting, and the Phase 2 checks still decide whether it may
be drafted. Each record carries a ``version`` (a hash of its content) so a page loaded before the file changed takes
nothing. The request taken keeps the record's key and version (``discovery_key``, ``discovery_version``, set only here,
never from a form); while it is in review, a record that changed, left the list or can no longer be read holds it
(``changed_since_taken``), so a caveat or restriction added later is never missed (2026-12-18).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from gambit.outreach import proposal_context
from gambit.outreach.proposal_context import CONTEXT_KEY, EMPTY, EVIDENCE_KEY, SOURCES_KEY, Context
from gambit.outreach.proposal_manual import assess, parse_form, to_request
from gambit.outreach.proposal_requests import names_address, qualify

__all__ = ["ADDED_FROM", "DISCOVERY_FILENAME", "EVIDENCE", "Catalog", "Verified", "is_open", "load"]

log = logging.getLogger(__name__)
DISCOVERY_FILENAME = "proposal_discovery.json"
# The buyer's words recorded at verification, in the order shown. "remote" and "solo" are required.
EVIDENCE = {"remote": "Remote work", "solo": "Individual applicants", "geography": "Where applicants may be",
            "project": "Defined project", "free": "Free to respond"}
_REQUIRED_EVIDENCE = ("remote", "solo")
_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
_VERSION = re.compile(r"^[0-9a-f]{12}$")
# The record a request was taken from, saved with the request (server-owned: ``parse_form`` never reads them).
TAKEN_KEY, TAKEN_VERSION = "discovery_key", "discovery_version"
_EVIDENCE_LIMIT = 400
_SUBJECT_LIMIT = 200   # kept whole: a longer subject keeps the record out rather than being cut
_TERM_LIMIT = 600
_MAX_TERMS = 8
ADDED_FROM = "verified_list"   # the Phase 2 field that says the request came from this list


@dataclass(frozen=True)
class Verified:
    key: str
    fields: dict[str, str]      # the Phase 2 form fields, cleaned by parse_form
    evidence: dict[str, str]
    verified_on: str
    version: str
    subject: dict[str, str] | None = None                           # text, instruction, source
    terms: tuple[dict[str, str], ...] = field(default_factory=tuple)  # text, source
    context: Context = EMPTY                                          # the reviewer's notes, caveats, places, recheck
    sources: dict[str, str] = field(default_factory=dict)             # fact name -> the page its words are on

    def entry(self) -> dict[str, Any]:
        """The record as an unconfirmed Phase 2 entry, for the shared checks."""
        return {"id": self.key, "fields": self.handoff(), "confirmed": {}}

    def handoff(self) -> dict[str, Any]:
        """The Phase 2 fields for this record: the form fields plus where it came from, the required subject, the
        contract terms, the buyer's words for each fact and the reviewer context, each exactly as verified."""
        out: dict[str, Any] = {**self.fields, "added_from": ADDED_FROM, EVIDENCE_KEY: dict(self.evidence),
                               TAKEN_KEY: self.key, TAKEN_VERSION: self.version}
        if self.subject:
            out.update(subject=self.subject["text"], subject_instruction=self.subject["instruction"],
                       subject_source=self.subject["source"])
        if self.terms:
            out["contract_terms"] = [dict(t) for t in self.terms]
        if self.context:
            out[CONTEXT_KEY] = self.context.to_json()
        if self.sources:
            out[SOURCES_KEY] = dict(self.sources)
        return out


@dataclass(frozen=True)
class Catalog:
    requests: tuple[Verified, ...]
    skipped: int = 0
    unreadable: bool = False

    def find(self, key: str) -> Verified | None:
        return next((r for r in self.requests if r.key == key), None)


def _version(raw: Any) -> str:
    return hashlib.sha256(json.dumps(raw, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def _text(value: Any, limit: int) -> str | None:
    """``value`` with its spacing tidied, or None when it is blank or too long to keep whole."""
    out = " ".join(str(value or "").split()) if isinstance(value, (str, type(None))) else ""
    return out if out and len(out) <= limit else None


def _public(url: Any) -> str | None:
    from urllib.parse import urlsplit
    text = _text(url, 500)
    parts = urlsplit(text) if text else None
    return text if parts is not None and parts.scheme in ("http", "https") and parts.hostname else None


def _subject(raw: Any) -> dict[str, str] | None | bool:
    """The required subject, None when the record gives none, or False when it is broken."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        return False
    text, instruction = _text(raw.get("text"), _SUBJECT_LIMIT), _text(raw.get("instruction"), _TERM_LIMIT)
    source = _public(raw.get("source"))
    if not (text and instruction and source) or text not in instruction:
        return False
    return {"text": text, "instruction": instruction, "source": source}


def _terms(raw: Any) -> tuple[dict[str, str], ...] | None:
    """The contract terms in the buyer's words, or None when any is broken."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or len(raw) > _MAX_TERMS:
        return None
    out = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        text, source = _text(item.get("text"), _TERM_LIMIT), _public(item.get("source"))
        if not (text and source):
            return None
        out.append({"text": text, "source": source})
    return tuple(out)


def _parse(raw: Any) -> Verified | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("fields"), dict) or not isinstance(raw.get("evidence"), dict):
        return None
    key = str(raw.get("key") or "")
    fields, errors = parse_form(raw["fields"])
    if not _KEY.match(key) or errors:
        return None
    if not (fields["deadline_date"] and fields["deadline_time"] and fields["deadline_tz"]):
        return None
    if not (fields["email"] and fields["instruction"]
            and names_address(fields["instruction"].lower(), fields["email"].lower())):
        return None
    if fields["paid"]:
        return None
    evidence = {name: " ".join(str(raw["evidence"].get(name) or "").split())[:_EVIDENCE_LIMIT] for name in EVIDENCE}
    if not all(evidence[name] for name in _REQUIRED_EVIDENCE):
        return None
    try:
        verified_on = date.fromisoformat(str(raw.get("verified_on") or "")).isoformat()
    except ValueError:
        return None
    subject, terms = _subject(raw.get("subject")), _terms(raw.get("contract_terms"))
    if subject is False or terms is None:
        return None
    context = proposal_context.parse(raw.get(CONTEXT_KEY))
    if context is None:   # a caveat that cannot be read is never dropped on the way to the list
        return None
    sources = _sources(raw.get(SOURCES_KEY), evidence)
    if sources is None:
        return None
    return Verified(key, fields, {k: v for k, v in evidence.items() if v}, verified_on, _version(raw),
                    subject or None, terms, context, sources)


def _sources(raw: Any, evidence: dict[str, str]) -> dict[str, str] | None:
    """Optional per-fact source pages (2026-12-19): each names a fact the record shows and a public page. None when
    any entry is broken, so a wrong link never passes as the buyer's page."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > len(EVIDENCE):
        return None
    out = {}
    for name, url in raw.items():
        if name not in EVIDENCE or not evidence.get(name) or _public(url) is None:
            return None
        out[name] = _public(url)
    return out


def load(path: str | os.PathLike[str]) -> Catalog:
    """The verified requests in the file at ``path``. A missing file is an empty list; an unreadable one is flagged."""
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return Catalog(())
    except (OSError, ValueError):
        log.warning("Proposal discovery: the list of verified requests could not be read")
        return Catalog((), unreadable=True)
    if not isinstance(raw, list):
        return Catalog((), unreadable=True)
    shown: list[Verified] = []
    seen: set[str] = set()
    skipped = 0
    for item in raw:
        parsed = _parse(item)
        if parsed is None or parsed.key in seen:
            skipped += 1
            continue
        seen.add(parsed.key)
        shown.append(parsed)
    return Catalog(tuple(shown), skipped)


def taken_from_list(fields: Any) -> bool:
    """True when the request carries any record identity (it then has to match the list)."""
    return isinstance(fields, dict) and (TAKEN_KEY in fields or TAKEN_VERSION in fields)


def changed_since_taken(fields: Any, catalog: Catalog) -> bool:
    """True when the request was taken from the list and that record is no longer the same: its identity is
    malformed, the list cannot be read, or the record changed, left the list or became invalid. False for a request
    typed in by hand or one saved before the identity was kept (2026-12-18)."""
    if not taken_from_list(fields):
        return False
    key, version = fields.get(TAKEN_KEY), fields.get(TAKEN_VERSION)
    if not (isinstance(key, str) and _KEY.match(key) and isinstance(version, str) and _VERSION.match(version)):
        return True
    if catalog.unreadable:
        return True
    found = catalog.find(key)
    return found is None or found.version != version


def is_open(request: Verified, on: date) -> bool:
    """True when the shared deadline check passes on ``on`` in every time zone (it never fetches the posting)."""
    result = qualify(to_request(request.entry()), on)
    return next(c for c in result.checks if c.name == "open_on_replay_date").result == "pass"


def view(request: Verified, on: date) -> dict[str, Any]:
    """What the list shows for one record: the shared deadline and budget wording, and whether it is open."""
    shown = assess(request.entry(), on)
    opened = is_open(request, on)
    when = f"{on.strftime('%b')} {on.day}, {on.year}"
    label = (f"Open on {when} in every time zone (from the verified deadline; not checked live)" if opened
             else f"Not open in every time zone on {when}")
    recheck = request.context.recheck
    return {"request": request, "open": opened, "deadline": shown["deadline"],
            "recheck_due": bool(recheck and recheck.due(on)),
            "deadline_words": shown["deadline_words"], "open_label": label, "budget": shown["budget"]}
