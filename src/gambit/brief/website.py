"""The owner's website in the free brief (2026-11-10): read once, shown back, quoted by the brief.

The read is the Research reader (``research.pages.collect_pages`` over a ``SiteFetcher``): the homepage and up to two
more pages, same safety rules (public addresses only, robots.txt, size and time limits), with a shorter time budget so
the question screen answers quickly. What is kept is small and already redacted: the host, which pages were read, one
short quote for the owner and an excerpt of up to ``EXCERPT_CHARS`` for the model. The raw pages are never stored.
No AI call happens here; the excerpt rides in the one brief request."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlsplit

from gambit.research.pages import collect_pages, redact_personal
from gambit.research.safe_fetch import FetchBlocked, TransportError

log = logging.getLogger(__name__)

TIME_BUDGET_SECONDS = 8.0
EXCERPT_CHARS = 1_500
QUOTE_CHARS = 200
READS_PER_DRAFT = 3
NONE: dict[str, Any] = {"status": "none"}
TOPIC_LABELS = {"homepage": "Home", "services": "Services", "pricing": "Pricing", "booking": "Booking", "faq": "FAQ",
                "about": "About"}
REASONS = {
    "deadline": "it took too long to answer",
    "http_error": "it answered with an error",
    "not_html": "that address is not a web page",
    "robots": "it asks automated readers to stay out",
    "robots_unavailable": "its robots file could not be checked",
    "transport": "it could not be reached",
    "limit": "the limit on website reads for one brief was reached",
}


def normalise(text: str) -> str | None:
    """A typed address as a URL, or None when it cannot be one. A bare host gets https; only http(s) is allowed."""
    value = " ".join((text or "").split())
    if not value or " " in value or len(value) > 200:
        return None
    if "://" not in value:
        value = "https://" + value
    parts = urlsplit(value)
    host = (parts.hostname or "").strip(".")
    if parts.scheme not in ("http", "https") or not host or "." not in host or parts.username or parts.password:
        return None
    return value


def host_of(url: str) -> str:
    host = urlsplit(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


def pending(url: str) -> dict[str, Any]:
    return {"url": url, "host": host_of(url), "status": "pending"}


def was_read(site: dict[str, Any] | None) -> bool:
    return bool(site) and site.get("status") == "read"


def read(site: dict[str, Any], fetcher_factory: Any) -> dict[str, Any]:
    """Read the pending site. Always returns a finished record (``read`` or ``failed``); never raises."""
    url = site["url"]
    out = {"url": url, "host": host_of(url)}
    try:
        fetcher = fetcher_factory(url)
        limit = getattr(fetcher, "limit_total", None)
        if limit is not None:
            limit(TIME_BUDGET_SECONDS)
        pages = collect_pages(url, fetcher)
    except FetchBlocked as blocked:
        return {**out, "status": "failed", "reason": blocked.code}
    except TransportError:
        return {**out, "status": "failed", "reason": "transport"}
    except Exception as error:  # noqa: BLE001 - a site must never break the questions
        log.warning("Website read failed (%s)", type(error).__name__)
        return {**out, "status": "failed", "reason": "transport"}
    home = pages.pages[0].text if pages.pages else ""
    text = redact_personal(home)
    return {**out, "status": "read", "pages": [{"topic": p.topic, "url": p.url} for p in pages.pages],
            "quote": _quote(text), "excerpt": text[:EXCERPT_CHARS].rstrip()}


def _quote(text: str) -> str:
    """The first real sentence of the homepage (not the title or a menu), for the owner to recognise their own site."""
    blocks = [" ".join(b.split()) for b in text.split("\n")]
    text = next((b for b in blocks if len(b) >= 40 and b.rstrip()[-1:] in ".!?"), next((b for b in blocks if len(b) >= 40), ""))
    if len(text) <= QUOTE_CHARS:
        return text
    cut = text[:QUOTE_CHARS]
    for mark in (". ", "! ", "? "):
        if (at := cut.rfind(mark)) > 60:
            return cut[: at + 1]
    return cut.rsplit(" ", 1)[0] + "…"


def reason_text(site: dict[str, Any] | None) -> str:
    return REASONS.get((site or {}).get("reason", ""), REASONS["transport"])


def page_labels(site: dict[str, Any] | None) -> list[str]:
    return [TOPIC_LABELS.get(p.get("topic", ""), p.get("topic", "").capitalize() or "Page") for p in (site or {}).get("pages") or []]


def recap_text(site: dict[str, Any] | None) -> str:
    """One line for the context rail: the host, or that there is none."""
    status = (site or {}).get("status")
    if status == "read":
        return site["host"]
    if status == "failed":
        return f"{site['host']} (could not be read)"
    if status == "none":
        return "None yet"
    return ""


def for_model(site: dict[str, Any] | None) -> dict[str, Any]:
    """What the model may see: host, page topics and the redacted excerpt. Nothing else."""
    if not was_read(site):
        return {}
    return {"host": site.get("host", ""), "pages_read": page_labels(site), "excerpt": site.get("excerpt", "")}
