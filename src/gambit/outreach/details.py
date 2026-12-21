"""A prospect's phone, street address and background (2026-11-23, owner: "find the number and address of the business as
well (with a little bit of background) ... do not leave empty areas").

Free first: the business's own pages (structured JSON-LD business data, ``tel:`` links, contact and footer text) and its
map listing. Then, only for what is still missing, a paid web search whose answer is accepted only when a search
citation from an allowed source contains the value and names the business (``apply_gap_fill``). A value that cannot be
traced to a source is never shown: the field says where it was looked for instead."""

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import asdict, dataclass, field
from typing import Any

from gambit.outreach.htmlparse import INJECTION_RE, Page
from gambit.outreach.sources import Candidate

LABELS = ("Main", "Second location")
NOT_PUBLISHED_CHECKED = ["their website", "OpenStreetMap", "web search"]
_PHONE_TEXT_RE = re.compile(r"(?<![\d-])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}(?![\d-])")
_STREET_TYPES = (r"Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Way|Lane|Ln|Court|Ct|Place|Pl|Parkway|Pkwy|"
                 r"Highway|Hwy|Circle|Cir|Terrace|Ter|Trail|Trl|Loop|Plaza|Square|Sq")
_ADDRESS_RE = re.compile(
    # street words start with a letter or are ordinals ("1st"): a bare number is never a street word, so a phone's last
    # digits cannot join the house number (live run 2026-11-23)
    rf"(?<![\d-])\b\d{{1,6}}\s+(?:(?:[A-Za-z][A-Za-z0-9.'-]*|\d+(?:st|nd|rd|th))\s){{0,4}}(?:{_STREET_TYPES})\.?"
    r"(?:,?\s*(?:Suite|Ste|Unit|#)\s*[\w-]+)?,\s*[A-Z][A-Za-z .'-]+,\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?")
_FAX_RE = re.compile(r"\b(?:fax|fx|facsimile)\b", re.I)
_LINE_RE = re.compile(r"^\s*(PHONE|ADDRESS)\s*:\s*(.+?)\s*(?:\|\s*LABEL\s*:\s*(.+?)\s*)?(?:\|\s*SOURCE\s*:\s*(\S+)\s*)?$", re.I)
_ALLOWED_HOSTS = ("yelp.com", "bbb.org", "openstreetmap.org", "overturemaps.org")
_SUFFIX_RE = re.compile(r"[,.]?\s+\b(?:inc|llc|l\.l\.c|co|corp|corporation|company|ltd)\b\.?$", re.I)


@dataclass
class Contact:
    value: str
    label: str
    source_url: str
    how: str   # their website | OpenStreetMap | web search


@dataclass
class Details:
    phones: list[Contact] = field(default_factory=list)
    addresses: list[Contact] = field(default_factory=list)
    background: dict[str, Any] = field(default_factory=lambda: {"text": "", "sources": []})
    checked: list[str] = field(default_factory=list)
    needs: list[dict[str, Any]] = field(default_factory=list)   # 2026-11-25: what the lead lacks (needs.py), fits first
    pitch: str = ""                                               # what to offer them, from the needs that fit
    lead: bool = False                                            # counted toward the leads the user asked for
    brief: dict[str, Any] = field(default_factory=dict)           # 2026-11-26: the cited research brief (brief.Brief)
    distance: dict[str, Any] = field(default_factory=dict)        # {miles, from}: how far from the nearest run place
    email_from: dict[str, Any] = field(default_factory=dict)      # {how, source_url}: where the recipient address came from
    client_id: int = 0                                            # 2026-11-26 (one product): the client a Won made
    client_agency_id: int = 0
    # 2026-12-13 (Leads first run): the sentence on their own pages that ties them to the offer ({quote, url, terms}),
    # and their own contact form when there is one ({url}). Kept only when filled.
    match: dict[str, Any] = field(default_factory=dict)
    contact_form: dict[str, Any] = field(default_factory=dict)
    contact_research: dict[str, Any] = field(default_factory=dict)
    website_research: dict[str, Any] = field(default_factory=dict)   # 2026-12-19: website_discovery finding, review only
    buyer_type: dict[str, Any] = field(default_factory=dict)   # 2026-12-21: buyer_type.confirm, {ok, label, text, url}

    def missing(self) -> list[str]:
        return [name for name, values in (("phone", self.phones), ("address", self.addresses)) if not values]

    def to_dict(self) -> dict[str, Any]:
        return {"phones": [asdict(c) for c in self.phones], "addresses": [asdict(c) for c in self.addresses],
                "background": dict(self.background), "checked": list(self.checked), "needs": list(self.needs),
                "pitch": self.pitch, "lead": self.lead,
                **{k: dict(v) for k, v in (("brief", self.brief), ("distance", self.distance), ("email_from", self.email_from),
                                            ("match", self.match), ("contact_form", self.contact_form),
                                            ("contact_research", self.contact_research),
                                            ("website_research", self.website_research), ("buyer_type", self.buyer_type))
                   if v},   # 2026-11-26: only when filled, so earlier records keep their shape
                **({"client_id": self.client_id, "client_agency_id": self.client_agency_id} if self.client_id else {})}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


def normalize_phone(text: str) -> str:
    """The 10 digits of a US number, or "" when it is not one."""
    digits = re.sub(r"\D", "", str(text or ""))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 and digits[0] not in "01" else ""


def format_phone(digits: str) -> str:
    return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"


def _address_key(text: str) -> str:
    m = re.match(r"\s*(\d+)\s+([A-Za-z0-9]+)", text)
    return f"{m.group(1)} {m.group(2).lower()}" if m else " ".join(text.lower().split())


def _add(found: list[Contact], value: str, key: str, keys: set[str], url: str, how: str) -> None:
    if not value or key in keys or len(found) >= len(LABELS):
        return
    keys.add(key)
    found.append(Contact(value, LABELS[len(found)], url, how))


def _jsonld_items(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, list):
        return [item for n in node for item in _jsonld_items(n)]
    if not isinstance(node, dict):
        return []
    found = [node]
    for key in ("@graph", "location", "department", "subOrganization"):
        found += _jsonld_items(node.get(key))
    return found


def _postal(address: Any) -> str:
    if isinstance(address, str):
        return " ".join(address.split())
    if not isinstance(address, dict):
        return ""
    street = str(address.get("streetAddress") or "").strip()
    city = str(address.get("addressLocality") or "").strip()
    region = " ".join(str(address.get(k) or "").strip() for k in ("addressRegion", "postalCode")).strip()
    return ", ".join(part for part in (street, city, region) if part) if street else ""


def free_details(pages: list[Page], cand: Candidate) -> Details:
    """Phone and address from the business's own pages, then its map listing. No AI, no cost."""
    d = Details()
    phone_keys: set[str] = set()
    address_keys: set[str] = set()
    for page in pages:   # structured business data first: the site's own statement of its details
        for item in (i for block in page.jsonld for i in _jsonld_items(block)):
            digits = normalize_phone(str(item.get("telephone") or ""))
            if digits:
                _add(d.phones, format_phone(digits), digits, phone_keys, page.url, "their website")
            postal = _postal(item.get("address"))
            if postal:
                _add(d.addresses, postal, _address_key(postal), address_keys, page.url, "their website")
    for page in pages:
        for tel in page.phones:
            digits = normalize_phone(tel)
            if digits:
                _add(d.phones, format_phone(digits), digits, phone_keys, page.url, "their website")
    structured = len(d.phones)   # numbers from the site's own business data (JSON-LD) and tel: links
    text_phones: list[tuple[str, str]] = []
    for page in pages:
        for block in page.blocks:
            for m in _PHONE_TEXT_RE.finditer(block.text):
                digits = normalize_phone(m.group())
                if digits and not _FAX_RE.search(block.text[max(0, m.start() - 12):m.start()]):   # a fax is not a phone
                    text_phones.append((digits, page.url))
            for m in _ADDRESS_RE.finditer(block.text):
                value = " ".join(m.group().split())
                _add(d.addresses, value, _address_key(value), address_keys, page.url, "their website")
    for digits, url in text_phones:
        _add(d.phones, format_phone(digits), digits, phone_keys, url, "their website")
    if len(d.phones) > 1 and structured < 2 and len(d.addresses) < 2:
        d.phones[1].label = "Other number"   # a second location needs a second address (or the site's own data saying so)
    # the candidate's own listing: the map, or (2026-11-25) a listing page web search cited for a business with no website
    listing, how = ((cand.listing_url, "web search") if cand.source.endswith("_search")
                    else (cand.listing_url, "Google listing") if cand.source == "google"   # 2026-11-26: Places add on
                    else ("https://overturemaps.org", "Overture Maps") if cand.source == "overture"   # 2026-12-21
                    else ("https://www.openstreetmap.org", "OpenStreetMap"))
    if cand.phone and normalize_phone(cand.phone) and listing:
        digits = normalize_phone(cand.phone)
        _add(d.phones, format_phone(digits), digits, phone_keys, listing, how)
    if cand.address and re.match(r"\s*\d", cand.address) and listing:
        _add(d.addresses, " ".join(cand.address.split()), _address_key(cand.address), address_keys, listing, how)
    return d


def _allowed(url: str, own_domain: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if not host:
        return False
    if host == own_domain or host.endswith("." + own_domain) or any(host == h or host.endswith("." + h) for h in _ALLOWED_HOSTS):
        return True
    if (host == "google.com" or host.endswith(".google.com")) and "/maps" in urllib.parse.urlsplit(url).path:
        return True
    return "chamber" in host or host.endswith(".gov")


def _name_key(org: str) -> str:
    name = " ".join(org.split())
    while True:
        shorter = _SUFFIX_RE.sub("", name).strip()
        if shorter == name:
            return name.lower()
        name = shorter


NEAR_NAME = 160   # characters after the business's name in which its own phone or address must come first


def _cited(value: str, kind: str, url: str, org_key: str, citations: list[dict[str, str]]) -> str:
    """The value as the cited source states it, or "". Review fixes (2026-11-23): the first number (or address) after the
    business's name must be the claimed one, compared as whole numbers, never digits joined across the text; an address
    is shown as the source's own copy, never the AI's text."""
    for c in citations:
        if c.get("url") != url:
            continue
        text = " ".join(str(c.get("cited_text") or "").split())
        at = text.lower().find(org_key)
        while at >= 0:   # the value must sit next to this business's name (2026-11-26: any mention of the name)
            window = text[at + len(org_key): at + len(org_key) + NEAR_NAME]
            if kind == "phone":
                first = next((normalize_phone(m.group()) for m in _PHONE_TEXT_RE.finditer(window) if normalize_phone(m.group())), "")
                if first and first == normalize_phone(value):
                    return format_phone(first)
            else:
                found = _ADDRESS_RE.search(window)
                if found and _address_key(found.group()) == _address_key(value) and not INJECTION_RE.search(found.group()):
                    return found.group().strip()
            at = text.lower().find(org_key, at + 1)
    return ""


def apply_gap_fill(details: Details, org: str, own_domain: str, raw: dict[str, Any]) -> Details:
    """Add the gap fill's values that a cited, allowed source supports. Whatever is still missing is marked as looked for."""
    citations = [c for c in (raw.get("citations") or []) if isinstance(c, dict)]
    org_key = _name_key(org)
    phone_keys = {normalize_phone(c.value) for c in details.phones}
    address_keys = {_address_key(c.value) for c in details.addresses}
    for line in str(raw.get("text") or "").splitlines():
        m = _LINE_RE.match(line)
        if not m or m.group(2).strip().upper() == "NONE" or not m.group(4):
            continue
        kind, value, url = m.group(1).lower(), m.group(2).strip(), m.group(4).strip()
        cited = _cited(value, kind, url, org_key, citations) if _allowed(url, own_domain) else ""
        if not cited:
            continue
        if kind == "phone":
            _add(details.phones, cited, normalize_phone(cited), phone_keys, url, "web search")
        else:
            _add(details.addresses, cited[:200], _address_key(cited), address_keys, url, "web search")
    if details.missing():
        details.checked = list(NOT_PUBLISHED_CHECKED)
    return details


def details_from_json(text: str) -> Details:
    try:
        data = json.loads(text or "{}")
    except ValueError:
        data = {}
    def contacts(items: Any) -> list[Contact]:
        return [Contact(**{k: str(i.get(k) or "") for k in ("value", "label", "source_url", "how")})
                for i in items or [] if isinstance(i, dict)]
    return Details(contacts(data.get("phones")), contacts(data.get("addresses")),
                   data.get("background") if isinstance(data.get("background"), dict) else {"text": "", "sources": []},
                   [str(x) for x in data.get("checked") or []],
                   [n for n in data.get("needs") or [] if isinstance(n, dict)], str(data.get("pitch") or ""),
                   data.get("lead") is True,
                   *(data.get(k) if isinstance(data.get(k), dict) else {} for k in ("brief", "distance", "email_from")),
                   *(int(data.get(k) or 0) if str(data.get(k) or "0").isdigit() else 0 for k in ("client_id", "client_agency_id")),
                   *(data.get(k) if isinstance(data.get(k), dict) else {} for k in ("match", "contact_form", "contact_research", "website_research",
                                                                                             "buyer_type")))
