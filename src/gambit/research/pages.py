"""Choose and read the few pages that research may use.

A research run reads the business homepage plus at most two other pages from the same site.
The two extra pages are picked by fixed rules (no AI, no scoring weights): the first link found
for each topic in this order, until two pages are chosen:

    1. services   2. pricing   3. booking / scheduling   4. FAQ   5. about

The order follows the consulting objective. What a business sells, what it charges and how
customers book or schedule are what the six consulting categories (marketing, retention,
revenue, operations, demand, pricing) can actually be tied to; generic "about us" text rarely
is, so it comes last. The homepage is always read first.

Page text is cleaned before anything else sees it: scripts, styles and visibly hidden elements
are dropped, email addresses and phone-like numbers are redacted, and each page and the whole
set are length-limited. Pages are numbered p1, p2, p3 and carry a SHA-256 of the cleaned text,
which is what the AI is shown and what its quotes are checked against.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

from gambit.diagnostics.html_signals import analyze_html, extract_links

from .safe_fetch import FetchBlocked, SiteFetcher

MAX_PAGES = 3
MAX_EXTRA_PAGES = MAX_PAGES - 1
MAX_PAGE_CHARS = 6_000
MAX_TOTAL_CHARS = 15_000
MIN_TOTAL_CHARS = 200  # below this there is too little text to ask an AI about
MAX_RULE_FACTS_PER_PAGE = 4
MAX_PATH_SEGMENTS = 3

# (topic, path words, link-text phrases). The tuple order is the priority order.
TOPICS: tuple[tuple[str, frozenset[str], tuple[str, ...]], ...] = (
    (
        "services",
        frozenset({"services", "service", "treatments", "treatment", "programs", "program",
                   "classes", "class", "offerings", "solutions", "menu"}),
        ("services", "our services", "treatments", "programs", "classes", "what we do", "offerings"),
    ),
    (
        "pricing",
        frozenset({"pricing", "prices", "price", "rates", "membership", "memberships",
                   "plans", "packages", "fees"}),
        ("pricing", "prices", "rates", "membership", "memberships", "plans", "packages"),
    ),
    (
        "booking",
        frozenset({"book", "booking", "bookings", "book-now", "book-online", "schedule",
                   "schedules", "timetable", "appointment", "appointments", "reservations", "reserve"}),
        ("book", "book now", "book online", "booking", "schedule", "class schedule", "appointments", "reservations"),
    ),
    (
        "faq",
        frozenset({"faq", "faqs", "questions"}),
        ("faq", "faqs", "frequently asked questions"),
    ),
    (
        "about",
        frozenset({"about", "about-us", "aboutus", "team", "story", "who-we-are"}),
        ("about", "about us", "our story", "our team", "meet the team", "who we are"),
    ),
)
_EXCLUDED_WORDS = frozenset({
    "login", "log-in", "signin", "sign-in", "account", "my-account", "cart", "checkout",
    "admin", "wp-admin", "wp-login", "register", "signup", "sign-up", "portal", "password",
})
_ALLOWED_EXTENSIONS = frozenset({"", ".html", ".htm", ".php", ".aspx"})
_SKIPPED_SCHEMES = ("mailto:", "tel:", "javascript:", "sms:", "data:", "#")
_HOMEPAGE_ONLY_SIGNALS = frozenset({"no_visible_contact_method", "missing_viewport_meta"})

_SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "svg", "iframe", "canvas",
                        "object", "embed", "select", "option", "textarea"})
_VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
                        "meta", "param", "source", "track", "wbr"})
_BLOCK_TAGS = frozenset({"p", "div", "section", "article", "header", "footer", "main", "nav",
                         "aside", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "br",
                         "tr", "td", "th", "table", "form", "blockquote", "figure",
                         "figcaption", "title", "dd", "dt", "dl", "details", "summary",
                         "button", "address", "hr", "body"})
_HIDDEN_STYLE = re.compile(r"display:none|visibility:hidden|font-size:0(?:px|pt|em|rem)?(?![.\d])|opacity:0(?![.\d])")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LONG_NUMBER = re.compile(r"\+?\d[\d\s().-]{7,}\d")


def redact_personal(text: str) -> str:
    """Hide email addresses and phone-like numbers (nine or more digits)."""
    text = _EMAIL.sub("[email redacted]", text)

    def number(match: re.Match[str]) -> str:
        digits = sum(character.isdigit() for character in match.group(0))
        return "[number redacted]" if digits >= 9 else match.group(0)

    return _LONG_NUMBER.sub(number, text)


def normalize_text(text: str) -> str:
    """Canonical form used to compare quotes with page text: NFC, single spaces."""
    return " ".join(unicodedata.normalize("NFC", text).split())


class _TextParser(HTMLParser):
    """Collects the text a visitor could read, one line per block of the page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._blocks: list[str] = []
        self._current: list[str] = []
        self._skip: list[str] = []  # open tags inside a skipped or hidden element

    def _flush(self) -> None:
        line = " ".join("".join(self._current).split())
        if line:
            self._blocks.append(line)
        self._current = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name: (value or "") for name, value in attrs}
        if tag == "meta" and attributes.get("name", "").lower() == "description" and not self._skip:
            self._flush()
            self._current.append(attributes.get("content", ""))
            self._flush()
            return
        if tag in _VOID_TAGS:
            if tag == "br" and not self._skip:
                self._flush()
            return
        hidden = (
            tag in _SKIP_TAGS
            or "hidden" in attributes
            or attributes.get("aria-hidden", "").lower() == "true"
            or bool(_HIDDEN_STYLE.search("".join(attributes.get("style", "").lower().split())))
        )
        if self._skip or hidden:
            self._skip.append(tag)
            return
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if self._skip:
            if tag in self._skip:
                while self._skip.pop() != tag:
                    pass
            return
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._current.append(data)

    def text(self) -> str:
        self.close()
        self._flush()
        return "\n".join(self._blocks)


def visible_text(html: str) -> str:
    """Readable text of a page, redacted and normalised, one block per line (not yet length-limited)."""
    parser = _TextParser()
    parser.feed(html)
    text = redact_personal(unicodedata.normalize("NFC", parser.text()))
    # Angle brackets become look-alike quotes so page text can never imitate the <source> wrapper
    return text.replace("<", "\u2039").replace(">", "\u203a")


# -- choosing pages -------------------------------------------------------------------------


def _tokens(path: str) -> set[str]:
    segments = [segment for segment in path.lower().split("/") if segment]
    words = set(segments)
    for segment in segments:
        words.update(re.split(r"[-_.]+", segment))
    return words


def candidate_links(page_url: str, links: list[dict[str, str]], fetcher: SiteFetcher) -> dict[str, list[str]]:
    """Eligible same-site links per topic, best first (address matches before link-text matches,
    then shorter paths, then the address itself). Nothing here is fetched."""
    home = urlsplit(page_url)
    candidates: dict[str, list[tuple[int, int, int, str]]] = {topic: [] for topic, _, _ in TOPICS}
    for link in links:
        href = (link.get("href") or "").strip()
        if not href or href.lower().startswith(_SKIPPED_SCHEMES):
            continue
        absolute = urljoin(page_url, href)
        if not fetcher.same_site(absolute):
            continue
        parts = urlsplit(absolute)
        path = parts.path or "/"
        segments = [segment for segment in path.split("/") if segment]
        if parts.query or not segments or len(segments) > MAX_PATH_SEGMENTS:
            continue
        if path.rstrip("/") == (home.path or "/").rstrip("/") and parts.hostname == home.hostname:
            continue
        extension = ("." + segments[-1].rsplit(".", 1)[-1].lower()) if "." in segments[-1] else ""
        if extension not in _ALLOWED_EXTENSIONS:
            continue
        words = _tokens(path)
        text = " ".join((link.get("text") or "").lower().split())
        if words & _EXCLUDED_WORDS or any(word in text.split() for word in _EXCLUDED_WORDS):
            continue
        url = parts._replace(fragment="").geturl()
        # The address decides the topic. Link text is only a fallback for addresses that say nothing,
        # so a link labelled "Classes" that points to /schedule is a scheduling page, not services.
        match = next(((rank, name, 0) for rank, (name, path_words, _p) in enumerate(TOPICS) if words & path_words), None)
        if match is None:
            match = next(((rank, name, 1) for rank, (name, _w, phrases) in enumerate(TOPICS) if text in phrases), None)
        if match is not None:
            rank, topic, source = match
            candidates[topic].append((source, len(path), rank, url))
    ranked: dict[str, list[str]] = {}
    for topic, found in candidates.items():
        ordered = [item[3] for item in sorted(found, key=lambda item: item[:2] + (item[3],))]
        ranked[topic] = list(dict.fromkeys(ordered))
    return ranked


def select_links(page_url: str, links: list[dict[str, str]], fetcher: SiteFetcher) -> list[tuple[str, str]]:
    """Up to MAX_EXTRA_PAGES same-site links as (url, topic), chosen by the fixed rules."""
    return _choose(candidate_links(page_url, links, fetcher))


def _choose(candidates: dict[str, list[str]]) -> list[tuple[str, str]]:
    chosen: list[tuple[str, str]] = []
    seen: set[str] = set()
    for topic, _, _ in TOPICS:
        for url in candidates.get(topic, []):
            if url not in seen:
                seen.add(url)
                chosen.append((url, topic))
                break
        if len(chosen) == MAX_EXTRA_PAGES:
            break
    return chosen


def topic_for_url(url: str) -> str | None:
    """The topic a page's address says it is about (first match in priority order), or None."""
    words = _tokens(urlsplit(url).path or "/")
    return next((name for name, path_words, _phrases in TOPICS if words & path_words), None)


_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)


def classify_page(final_url: str, selected_as: str, html: str) -> tuple[str, str]:
    """(topic, how) for a page that was actually fetched.

    The page's own address wins; failing that, the words in its title or main heading; failing that,
    the topic it was chosen for. ``how`` is "url", "content" or "link_text"."""
    by_url = topic_for_url(final_url)
    if by_url:
        return by_url, "url"
    for pattern in (_TITLE, _H1):
        found = pattern.search(html or "")
        if found:
            words = {w for w in re.split(r"[^a-z0-9]+", re.sub(r"<[^>]+>", " ", found.group(1)).lower()) if w}
            by_content = next((name for name, path_words, _p in TOPICS if words & path_words), None)
            if by_content:
                return by_content, "content"
    return selected_as, "link_text"


def _same_page(a: str, b: str) -> bool:
    pa, pb = urlsplit(a), urlsplit(b)
    host = lambda p: (p.hostname or "").lower().removeprefix("www.")  # noqa: E731
    return host(pa) == host(pb) and (pa.path or "/").rstrip("/") == (pb.path or "/").rstrip("/") and pa.query == pb.query


# -- reading pages --------------------------------------------------------------------------


@dataclass
class ResearchPage:
    id: str  # p1, p2, p3
    url: str
    topic: str  # what the page actually is: homepage | services | pricing | booking | faq | about
    text: str  # cleaned and length-limited: exactly what the AI is shown
    content_sha256: str
    text_truncated: bool
    rule_signals: list[dict[str, str]] = field(default_factory=list)
    selected_as: str | None = None  # the topic it was chosen for (before the page was seen)
    classified_by: str = "url"  # url | content | link_text

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "topic": self.topic,
            "selected_as": self.selected_as or self.topic,
            "classified_by": self.classified_by,
            "content_sha256": self.content_sha256,
            "characters": len(self.text),
            "text_truncated": self.text_truncated,
        }


@dataclass
class PageSet:
    pages: list[ResearchPage]
    skipped: list[dict[str, str]]  # pages that were chosen but could not be read
    coverage: list[dict[str, Any]] = field(default_factory=list)  # one entry per topic, see topic_coverage

    @property
    def total_characters(self) -> int:
        return sum(len(page.text) for page in self.pages)


def _origin_root(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}/"


def _rule_signals(html: str, url: str, page_id: str) -> list[dict[str, str]]:
    """Milestone 3 facts about the page's HTML, reworded for a page Gambit fetched itself."""
    try:
        facts = analyze_html(html, url=url)["facts"]
    except ValueError:
        return []
    if page_id != "p1":  # "nothing found" statements only make sense for the homepage
        facts = [fact for fact in facts if fact["signal_type"] not in _HOMEPAGE_ONLY_SIGNALS]
    return [
        {
            "page_id": page_id,
            "signal_type": fact["signal_type"],
            "statement": fact["statement"].replace("The saved HTML of this page", "The HTML of this page").replace(
                "saved HTML", "HTML"
            ),
        }
        for fact in facts[:MAX_RULE_FACTS_PER_PAGE]
    ]


def _build_page(
    index: int, topic: str, fetched_url: str, html: str, budget: int, selected_as: str | None = None, classified_by: str = "url"
) -> ResearchPage:
    text = visible_text(html)
    limit = max(0, min(MAX_PAGE_CHARS, budget))
    truncated = len(text) > limit
    text = text[:limit].rstrip()
    page_id = f"p{index}"
    return ResearchPage(
        id=page_id,
        url=fetched_url,
        topic=topic,
        text=text,
        content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        text_truncated=truncated,
        rule_signals=_rule_signals(html, fetched_url, page_id),
        selected_as=selected_as or topic,
        classified_by=classified_by,
    )


COVERAGE_LABELS = {
    "read": "Read",
    "not_read_page_limit": "Linked on the homepage but not read (three-page limit): not yet investigated",
    "could_not_read": "Chosen but could not be read",
    "not_found_on_homepage": "No link found on the homepage: unavailable here, which does not show the business has none",
    "not_rechecked": "Not rechecked: this saved report predates a page-classification fix. Run Research again to refresh it",
}


def topic_coverage(
    candidates: dict[str, list[str]], pages: list[ResearchPage], skipped: list[dict[str, str]]
) -> list[dict[str, Any]]:
    """For each topic, was it read, left unread by the page limit, unreadable, or not linked?

    Pages are counted under what they actually are (see classify_page) and each fetched address is
    counted once: an address that was read can never also be listed as not read. "Not investigated"
    (a page is linked but was not read) is kept apart from "unavailable" (no link to such a page was
    found on the homepage). Neither proves anything about the business."""
    read: dict[str, ResearchPage] = {}
    for page in pages[1:]:  # the homepage is always read and is not one of the topics
        read.setdefault(page.topic, page)
    failed = {item["topic"]: item for item in skipped}
    entries = []
    for topic, _, _ in TOPICS:
        entry: dict[str, Any] = {"topic": topic}
        linked = candidates.get(topic, [])
        unread = [u for u in linked if not any(_same_page(u, page.url) for page in pages)]
        if topic in read:
            entry.update(status="read", page_id=read[topic].id, url=read[topic].url)
        elif topic in failed:
            entry.update(status="could_not_read", url=failed[topic]["url"], reason=failed[topic]["message"])
        elif unread:
            entry.update(status="not_read_page_limit", url=unread[0])
        elif linked:  # every linked page was read, but classified as another topic
            page = next(p for p in pages if any(_same_page(u, p.url) for u in linked))
            entry.update(status="read", page_id=page.id, url=page.url, note=f"same page as {page.topic}")
        else:
            entry.update(status="not_found_on_homepage")
        entries.append(entry)
    return entries


CLASSIFICATION_VERSION = 2


def reclassify_saved_report(report: dict[str, Any]) -> dict[str, Any]:
    """Correct a report saved before pages were classified by their own address.

    Uses only what the report already holds: no website is fetched and no AI is asked. Each page is
    re-labelled from its address (the earlier label is kept as ``selected_as``), and the coverage list
    is rebuilt so that no address is both read and unread. A topic whose answer would need the
    homepage's links, which the report does not keep, is marked "not_rechecked" rather than guessed.
    Quotes, hypotheses, provenance and the cache key are untouched. Returns the same object if
    nothing needs correcting, otherwise a corrected copy."""
    if report.get("classification_version") == CLASSIFICATION_VERSION or "source_pages" not in report:
        return report
    pages_in = [dict(p) for p in report["source_pages"]]
    for page in pages_in:
        if page.get("topic") == "homepage":
            page.setdefault("selected_as", "homepage")
            page.setdefault("classified_by", "url")
            continue
        by_url = topic_for_url(page["url"])
        page.setdefault("selected_as", page["topic"])
        page["classified_by"] = "url" if by_url else page.get("classified_by", "link_text")
        if by_url and by_url != page["topic"]:
            page["topic"] = by_url
            page["reclassified_from_saved_report"] = True
    read: dict[str, dict[str, Any]] = {}
    for page in pages_in[1:]:
        read.setdefault(page["topic"], page)
    read_urls = [p["url"] for p in pages_in]
    old = {entry["topic"]: entry for entry in report.get("topic_coverage") or []}
    coverage = []
    for topic, _, _ in TOPICS:
        before = old.get(topic, {})
        entry: dict[str, Any] = {"topic": topic}
        if topic in read:
            entry.update(status="read", page_id=read[topic]["id"], url=read[topic]["url"])
        elif before.get("status") == "could_not_read":
            entry = dict(before)
        elif before.get("status") == "not_read_page_limit" and not any(_same_page(before["url"], u) for u in read_urls):
            entry = dict(before)
        elif before.get("status") == "not_found_on_homepage":
            entry = dict(before)
        else:  # it was recorded as read or unread because of the old labelling; the links are not saved
            entry.update(status="not_rechecked")
        coverage.append(entry)
    return dict(report, source_pages=pages_in, topic_coverage=coverage, classification_version=CLASSIFICATION_VERSION)


def collect_pages(website_url: str, fetcher: SiteFetcher) -> PageSet:
    """Read the homepage and up to two chosen internal pages.

    Raises FetchBlocked if the homepage cannot be read (the whole run stops cleanly). Problems
    with the extra pages are recorded in ``skipped`` and the run continues with what was read.
    """
    home = fetcher.fetch_page(_origin_root(website_url))
    pages = [_build_page(1, "homepage", home.url, home.html, MAX_TOTAL_CHARS)]
    skipped: list[dict[str, str]] = []
    try:
        candidates = candidate_links(home.url, extract_links(home.html), fetcher)
    except ValueError:  # page too large for the link parser
        candidates = {}
    read_urls = {home.url}
    for url, topic in _choose(candidates):
        remaining = MAX_TOTAL_CHARS - sum(len(page.text) for page in pages)
        if remaining <= 0:
            break
        try:
            fetched = fetcher.fetch_page(url)
        except FetchBlocked as error:
            skipped.append({"url": url, "topic": topic, "code": error.code, "message": error.message})
            if error.code in ("deadline", "robots_unavailable"):
                break
            continue
        if fetched.url in read_urls:
            continue
        read_urls.add(fetched.url)
        actual, how = classify_page(fetched.url, topic, fetched.html)
        pages.append(_build_page(len(pages) + 1, actual, fetched.url, fetched.html, remaining, selected_as=topic, classified_by=how))
    return PageSet(pages=pages, skipped=skipped, coverage=topic_coverage(candidates, pages, skipped))
