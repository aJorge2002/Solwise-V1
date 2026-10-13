"""Offline diagnostics for one saved HTML page.

Bytes in, JSON-compatible dict out. Everything here is deterministic and uses no network,
database or AI. Every statement is about the saved page that was inspected, never about the
whole website or business. The result keeps three things apart:

* facts        what the saved HTML directly shows, or for absences does not show
* hypotheses   unverified readings of those facts, each citing the facts it rests on
* unknowns     what this analysis cannot see or did not test

The HTML is supplied by the user, so it is never described as fetched or verified by Gambit.
Personal data is kept out of the output: email addresses and phone numbers are redacted,
link text on those links is dropped, and URLs lose their query strings.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

SCHEMA = "gambit.html_diagnosis.v1"
MAX_HTML_BYTES = 2_000_000
MAX_EVIDENCE_PER_FACT = 5
LABEL_LIMIT = 40

# English-only keyword lists. They classify links by their address or visible label.
_CONTACT_PATHS = {"contact", "contact-us", "contactus", "get-in-touch", "inquiry", "enquiry"}
_CONTACT_LABELS = {
    "contact",
    "contact us",
    "get in touch",
    "inquire",
    "enquire",
    "reach us",
    "send a message",
}
_BOOKING_PATHS = {
    "book",
    "booking",
    "book-now",
    "book-online",
    "schedule",
    "appointment",
    "appointments",
    "reserve",
    "reservations",
}
_BOOKING_LABEL = re.compile(
    r"^(book(ing)?|schedule|reserve|reservations?|appointments?|request (an )?appointment)\b"
)
_NOT_INSTAGRAM_PROFILES = {"p", "reel", "reels", "explore", "accounts", "stories", "tv"}
_MESSAGE_FIELD_TYPES = {"email", "tel", "textarea"}
_STRUCTURED_CONTACT_KEYS = ("telephone", "email", "contactPoint")
_CONTENT_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li"}

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_EMAIL_ADDRESS = re.compile(r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+$")
_NUMBER = re.compile(r"\+?\d[\d\s().-]{5,}\d")
_PHONE_FORMAT = re.compile(r"^\+?[\d\s().-]+$")
_EMPTY_ROOT_BY_ID = re.compile(
    r"<(div|main|section)\b[^>]*\bid\s*=\s*[\"']?(?:root|app|__next|__nuxt)(?=[\"'\s>/])"
    r"[^>]*>(?:\s|<!--.*?-->)*</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_EMPTY_APP_ROOT_TAG = re.compile(
    r"<app-root\b[^>]*>(?:\s|<!--.*?-->)*</app-root\s*>", re.IGNORECASE | re.DOTALL
)


class HtmlTooLargeError(ValueError):
    """The page is larger than MAX_HTML_BYTES."""


class _PageParser(HTMLParser):
    """Collects the few things the analysis needs from a page, tolerating messy markup."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, str]] = []
        self.forms: list[set[str]] = []
        self.has_viewport = False
        self.saw_document_tags = False  # an html, head or body tag appeared
        self.scripts = 0
        self.content_blocks = 0  # headings, paragraphs and list items
        self.jsonld: list[str] = []
        self.noscript_text: list[str] = []
        self._link: dict[str, Any] | None = None
        self._form: set[str] | None = None
        self._raw: str | None = None  # inside a script or style element
        self._script_type = ""
        self._jsonld_buffer: list[str] = []
        self._in_noscript = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name: value or "" for name, value in attrs}
        if tag in ("html", "head", "body"):
            self.saw_document_tags = True
        elif tag == "meta" and attributes.get("name", "").lower() == "viewport":
            self.has_viewport = True
        elif tag == "a" and "href" in attributes:
            self._close_link()
            self._link = {"href": attributes["href"].strip(), "text": []}
        elif tag == "form":
            self._close_form()
            self._form = set()
        elif tag == "input" and self._form is not None:
            self._form.add(attributes.get("type", "").lower() or "text")
        elif tag == "textarea" and self._form is not None:
            self._form.add("textarea")
        elif tag == "script":
            self.scripts += 1
            self._raw = "script"
            self._script_type = attributes.get("type", "").lower()
            self._jsonld_buffer = []
        elif tag == "style":
            self._raw = "style"
        elif tag == "noscript":
            self._in_noscript += 1
        elif tag in _CONTENT_TAGS:
            self.content_blocks += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._close_link()
        elif tag == "form":
            self._close_form()
        elif tag == "script":
            if self._script_type == "application/ld+json":
                self.jsonld.append("".join(self._jsonld_buffer))
            self._raw = None
        elif tag == "style":
            self._raw = None
        elif tag == "noscript" and self._in_noscript:
            self._in_noscript -= 1

    def handle_data(self, data: str) -> None:
        if self._raw == "script":
            if self._script_type == "application/ld+json":
                self._jsonld_buffer.append(data)
        elif self._raw is None:
            if self._link is not None:
                self._link["text"].append(data)
            if self._in_noscript:
                self.noscript_text.append(data)

    def _close_link(self) -> None:
        if self._link is not None:
            text = " ".join("".join(self._link["text"]).split())
            self.links.append({"href": self._link["href"], "text": text})
            self._link = None

    def _close_form(self) -> None:
        if self._form is not None:
            self.forms.append(self._form)
            self._form = None

    def finish(self) -> None:
        self.close()
        self._close_link()
        self._close_form()


def extract_links(content: bytes | str) -> list[dict[str, str]]:
    """Every ``<a href>`` on a page as ``{"href", "text"}`` (the href is not resolved).

    Shares the parser used by analyze_html, so research and diagnostics read pages alike.
    """
    data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
    if len(data) > MAX_HTML_BYTES:
        raise HtmlTooLargeError(f"The page is larger than {MAX_HTML_BYTES} bytes.")
    parser = _PageParser()
    parser.feed(data.decode("utf-8", errors="replace"))
    parser.finish()
    return [dict(link) for link in parser.links]


def _redact(text: str, limit: int = LABEL_LIMIT) -> str:
    """Shorten link text and hide anything that looks like an email address or phone number."""
    text = _NUMBER.sub("[number redacted]", _EMAIL.sub("[email redacted]", " ".join(text.split())))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _public_url(url: str) -> str:
    """Scheme, host and path only: no credentials, query string or fragment."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    try:
        if parts.port:
            host += f":{parts.port}"
    except ValueError:
        pass
    return f"{parts.scheme}://{host}{parts.path}"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


def _social_platform(host: str, segments: list[str]) -> str | None:
    if host == "instagram.com" or host.endswith(".instagram.com"):
        if segments and segments[0] not in _NOT_INSTAGRAM_PROFILES:
            return "instagram"
    elif host == "linkedin.com" or host.endswith(".linkedin.com"):
        if segments[:1] == ["company"] and len(segments) > 1:
            return "linkedin_company"
        if segments[:1] == ["in"]:
            return "personal_profile"  # never recorded
    return None


def _classify_links(links: list[dict[str, str]], page_url: str) -> dict[str, list[dict[str, Any]]]:
    found: dict[str, list[dict[str, Any]]] = {
        "email": [],
        "phone": [],
        "contact": [],
        "booking": [],
        "social": [],
        "malformed": [],
    }
    for link in links:
        href, label = link["href"], link["text"]
        lowered = href.lower()
        if not href or lowered.startswith(("#", "javascript:", "data:")):
            continue
        if lowered.startswith("mailto:"):
            address = unquote(href[7:]).split("?")[0].strip()
            if _EMAIL_ADDRESS.match(address):
                found["email"].append({"domain": address.rsplit("@", 1)[1].lower()})
            else:
                found["malformed"].append({"kind": "email"})
        elif lowered.startswith("tel:"):
            number = unquote(href[4:]).split(";")[0].strip()
            digits = len(re.sub(r"\D", "", number))
            if _PHONE_FORMAT.match(number) and 7 <= digits <= 15:
                found["phone"].append({})
            else:
                found["malformed"].append({"kind": "phone", "digit_count": digits})
        else:
            try:
                target = urljoin(page_url, href)
                parts = urlsplit(target)
                host = (parts.hostname or "").lower()
            except ValueError:
                continue
            if parts.scheme not in ("http", "https") or not host:
                continue
            segments = [part for part in parts.path.lower().split("/") if part]
            plain_label = " ".join(label.lower().split())
            entry = {"url": _public_url(target), "label": _redact(label)}
            platform = _social_platform(host, segments)
            if platform == "personal_profile":
                continue
            if platform:
                found["social"].append({**entry, "platform": platform})
                continue
            if any(part in _BOOKING_PATHS for part in segments) or _BOOKING_LABEL.match(plain_label):
                found["booking"].append(entry)
            if any(part in _CONTACT_PATHS for part in segments) or plain_label in _CONTACT_LABELS:
                found["contact"].append(entry)
    return found


def _structured_contact_fields(blocks: list[str]) -> tuple[list[str], bool]:
    """Names of contact fields present in JSON-LD blocks (never their values)."""
    fields: set[str] = set()
    unparseable = False
    for block in blocks:
        try:
            data = json.loads(block)
        except (ValueError, RecursionError):
            unparseable = True
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                for key, value in item.items():
                    if key in _STRUCTURED_CONTACT_KEYS and value:
                        fields.add(key)
                    stack.append(value)
            elif isinstance(item, list):
                stack.extend(item)
    return sorted(fields), unparseable


def _javascript_rendering(text: str, parser: _PageParser) -> dict[str, Any]:
    """Signs that the page is built by JavaScript. Text length is deliberately not used."""
    strong = []
    if _EMPTY_ROOT_BY_ID.search(text) or _EMPTY_APP_ROOT_TAG.search(text):
        strong.append("empty_app_root_container")
    if any("javascript" in chunk.lower() for chunk in parser.noscript_text):
        strong.append("noscript_asks_for_javascript")
    weak = []
    if not strong and parser.scripts and not parser.content_blocks:
        weak.append("scripts_without_content_elements")
    return {
        "suspected": bool(strong or weak),
        "strength": "strong" if strong else "weak" if weak else "none",
        "indicators": strong + weak,
    }


def _build_facts(
    found: dict[str, list[dict[str, Any]]],
    contact_forms: list[set[str]],
    structured_fields: list[str],
    fragment: bool,
    javascript: dict[str, Any],
    has_viewport: bool,
) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    scope = "The saved HTML of this page"

    def add(
        signal_type: str,
        statement: str,
        evidence: list[dict[str, Any]],
        *,
        uncertainty: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        facts.append(
            {
                "id": f"fact_{len(facts) + 1}",
                "signal_type": signal_type,
                "statement": statement,
                "uncertainty": uncertainty,
                "count": len(evidence),
                "details": details or {},
                "evidence": evidence[:MAX_EVIDENCE_PER_FACT],
            }
        )

    def link_evidence(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {"element": "a", "excerpt": f'<a href="{item["url"]}">{item["label"]}</a>'}
            for item in items
        ]

    if found["email"]:
        domains = sorted({item["domain"] for item in found["email"]})
        plural = "" if len(domains) == 1 else "s"
        add(
            "contact_email_link",
            f"{scope} includes {_count(len(found['email']), 'email link')} "
            f"(domain{plural}: {', '.join(domains)}).",
            [
                {"element": "a", "excerpt": f'<a href="mailto:[redacted]@{item["domain"]}">'}
                for item in found["email"]
            ],
            details={"domains": domains},
        )
    if found["phone"]:
        add(
            "contact_phone_link",
            f"{scope} includes {_count(len(found['phone']), 'phone link')} "
            "with a plausible number format.",
            [{"element": "a", "excerpt": '<a href="tel:[redacted]">'} for _ in found["phone"]],
        )
    if found["contact"]:
        urls = sorted({item["url"] for item in found["contact"]})
        add(
            "contact_page_link",
            f"{scope} includes {_count(len(found['contact']), 'link')} labeled or addressed as "
            f"contact (for example: {', '.join(urls[:3])}).",
            link_evidence(found["contact"]),
            uncertainty="link_target_untested",
        )
    if found["booking"]:
        hosts = sorted({urlsplit(item["url"]).hostname for item in found["booking"]})
        plural = "" if len(hosts) == 1 else "s"
        add(
            "booking_link",
            f"{scope} includes {_count(len(found['booking']), 'link')} labeled or addressed as "
            f"booking (host{plural}: {', '.join(hosts)}).",
            link_evidence(found["booking"]),
            uncertainty="link_target_untested",
            details={"hosts": hosts},
        )
    if contact_forms:
        add(
            "contact_form_present",
            f"{scope} includes {_count(len(contact_forms), 'form')} "
            "with an email, phone or message field.",
            [
                {"element": "form", "excerpt": "<form> with field types: " + ", ".join(sorted(f))}
                for f in contact_forms
            ],
            uncertainty="form_function_untested",
        )
    if structured_fields:
        add(
            "contact_in_structured_data",
            f"Structured data (JSON-LD) in the saved HTML of this page includes contact fields: "
            f"{', '.join(structured_fields)}.",
            [
                {
                    "element": "script[type=application/ld+json]",
                    "excerpt": "structured data includes: " + ", ".join(structured_fields),
                }
            ],
            details={"fields": structured_fields},
        )
    if found["social"]:
        names = {"instagram": "an Instagram profile", "linkedin_company": "a LinkedIn company page"}
        platforms = sorted({item["platform"] for item in found["social"]})
        add(
            "social_profile_link",
            f"{scope} links to {' and '.join(names[p] for p in platforms)}.",
            link_evidence(found["social"]),
            uncertainty="link_target_untested",
            details={"platforms": platforms},
        )
    if found["malformed"]:
        evidence = []
        for item in found["malformed"]:
            if item["kind"] == "phone":
                excerpt = f'<a href="tel:[redacted, {item["digit_count"]} digits]">'
            else:
                excerpt = '<a href="mailto:[redacted, not an address]">'
            evidence.append({"element": "a", "excerpt": excerpt})
        number = len(found["malformed"])
        add(
            "malformed_contact_link",
            f"{scope} includes {_count(number, 'contact link')} that "
            f"{'does' if number == 1 else 'do'} not look like a standard phone number "
            "or email address.",
            evidence,
            uncertainty="format_heuristic_only",
            details={"links": found["malformed"]},
        )

    has_contact = (
        any(found[key] for key in ("email", "phone", "contact", "booking", "malformed"))
        or bool(contact_forms)
        or bool(structured_fields)
    )
    if not has_contact:
        codes = ["javascript_rendering_possible" if javascript["suspected"] else "static_html_only"]
        if fragment:
            codes.append("partial_html_document")
        add(
            "no_visible_contact_method",
            f"{scope} contains no email link, phone link, contact or booking link, "
            "contact form or structured contact data.",
            [{"element": None, "excerpt": "Absence check over the saved HTML found no matching elements."}],
            uncertainty=", ".join(codes),
        )
    if not fragment and not has_viewport:
        add(
            "missing_viewport_meta",
            f"{scope} has no meta viewport tag.",
            [{"element": None, "excerpt": "Absence check over the saved HTML found no meta viewport tag."}],
            uncertainty="static_html_only",
        )
    return facts


def _build_hypotheses(
    facts: list[dict[str, Any]], javascript: dict[str, Any], fragment: bool
) -> list[dict[str, Any]]:
    """Fixed-wording hypotheses. Absence-based ones need a complete, static-looking page."""
    by_type = {fact["signal_type"]: fact["id"] for fact in facts}
    wording = {
        "no_visible_contact_method": (
            "Visitors reading this page may find it harder to contact the business from this page."
        ),
        "malformed_contact_link": (
            "A visitor who uses the contact link on this page may not reach the business."
        ),
        "missing_viewport_meta": "This page may be harder to read on a phone.",
    }
    reliable_absence = not javascript["suspected"] and not fragment
    hypotheses: list[dict[str, Any]] = []
    for signal_type, statement in wording.items():
        if signal_type not in by_type:
            continue
        if signal_type == "no_visible_contact_method" and not reliable_absence:
            continue
        hypotheses.append(
            {
                "id": f"hyp_{len(hypotheses) + 1}",
                "statement": statement,
                "label": "Unverified hypothesis",
                "supported_by": [by_type[signal_type]],
                "uncertainty": "unverified_hypothesis, impact_not_measured",
            }
        )
    return hypotheses


def _build_unknowns(
    javascript: dict[str, Any],
    has_contact_form: bool,
    fragment: bool,
    structured_unparseable: bool,
    retrieved_at: str | None,
) -> list[dict[str, str]]:
    if javascript["suspected"]:
        script_statement = (
            "The saved HTML shows signs that parts of the page are built by JavaScript "
            f"({', '.join(javascript['indicators'])}). Contact options added that way would "
            "not appear in it."
        )
    else:
        script_statement = (
            "Content added by JavaScript after the page loads, if any, is not visible in "
            "saved HTML."
        )
    unknowns = [
        ("scope_single_page", "Only this saved page was examined. Other pages of the site were not seen."),
        (
            "link_targets_not_checked",
            "Whether linked pages (contact, booking or social profile) load or work was not tested.",
        ),
        ("javascript_content_not_seen", script_statement),
        (
            "capture_not_verified",
            "The HTML was supplied as a saved file. Solwise did not fetch it and has not verified "
            "that it matches the live page.",
        ),
        (
            "impact_not_measured",
            "No data about visitor behavior or business results was available, so any effect "
            "of these observations is unknown.",
        ),
    ]
    if retrieved_at is None:
        unknowns.append(("capture_time_unknown", "No time was given for when the HTML was saved."))
    if has_contact_form:
        unknowns.append(
            ("form_function_not_tested", "Whether the form works was not tested and is not claimed.")
        )
    if fragment:
        unknowns.append(
            (
                "partial_html_document",
                "The saved HTML has no html, head or body tag, so it may be only part of a page.",
            )
        )
    if structured_unparseable:
        unknowns.append(
            ("structured_data_unparseable", "Structured data on the page could not be read.")
        )
    return [{"topic": topic, "statement": statement} for topic, statement in unknowns]


def _validate_url(url: str) -> str:
    url = (url or "").strip()
    try:
        parts = urlsplit(url)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("url must be the page's original http(s) address.")
    return url


def _validate_timestamp(value: str) -> None:
    try:
        datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("retrieved_at must be an ISO-8601 timestamp.") from None


def analyze_html(
    content: bytes | str,
    *,
    url: str,
    retrieved_at: str | None = None,
    source_file: str | None = None,
) -> dict[str, Any]:
    """Analyse one saved page.

    ``url`` is the page's original address. ``retrieved_at`` is when the HTML was saved; it is
    never guessed, so leave it out if it is not known. Raises ValueError for a bad url or
    timestamp and HtmlTooLargeError for a page over MAX_HTML_BYTES.
    """
    data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
    if len(data) > MAX_HTML_BYTES:
        raise HtmlTooLargeError(f"The page is larger than {MAX_HTML_BYTES} bytes.")
    page_url = _validate_url(url)
    if retrieved_at is not None:
        _validate_timestamp(retrieved_at)

    text = data.decode("utf-8", errors="replace")
    parser = _PageParser()
    parser.feed(text)
    parser.finish()

    found = _classify_links(parser.links, page_url)
    contact_forms = [fields for fields in parser.forms if fields & _MESSAGE_FIELD_TYPES]
    structured_fields, structured_unparseable = _structured_contact_fields(parser.jsonld)
    fragment = not parser.saw_document_tags
    javascript = _javascript_rendering(text, parser)

    facts = _build_facts(found, contact_forms, structured_fields, fragment, javascript, parser.has_viewport)
    return {
        "schema": SCHEMA,
        "page": {
            "url": page_url,
            "retrieved_at": retrieved_at,
            "content_sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data),
            "source_file": source_file,
            "scope": "single_saved_page",
            "provenance": "user_supplied_file",
            "fetched_by_gambit": False,
            "verified_by_gambit": False,
        },
        "javascript_rendering": javascript,
        "facts": facts,
        "hypotheses": _build_hypotheses(facts, javascript, fragment),
        "unknowns": _build_unknowns(
            javascript, bool(contact_forms), fragment, structured_unparseable, retrieved_at
        ),
    }
