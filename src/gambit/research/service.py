"""Run one research pass for one saved business.

The order matters, because it is what keeps cost and risk low:

 1. check the business is eligible (live data, saved id, public website address)
 2. read the homepage and up to two chosen pages (no AI involved)
 3. if the text is too thin, save an honest "insufficient content" report and stop
 4. work out the cache key (business + the pages' content hashes + prompt version + model)
 5. if a saved report has the same key, return it: no API key and no AI request needed
 6. otherwise require GROQ_API_KEY, make exactly ONE model request, validate, save

Nothing here retries, falls back to another model, or runs in the background.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from gambit.discovery.service import BusinessRow

from . import groq, store, validation
from .pages import CLASSIFICATION_VERSION, MAX_PAGES, MIN_TOTAL_CHARS, PageSet, collect_pages, reclassify_saved_report
from .safe_fetch import FetchBlocked, SiteFetcher

MAX_RULE_SIGNALS = 12
ClientFactory = Callable[[str], groq.ModelClient]
FetcherFactory = Callable[[str], SiteFetcher]


class ResearchError(Exception):
    """Research stopped cleanly. ``message`` is safe to show to the user."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ResearchOutcome:
    report: dict[str, Any]
    from_cache: bool
    api_calls: int  # 0 or 1


def is_eligible(business: BusinessRow | None, mode: str) -> bool:
    """Whether Research Business may be offered. A website is not required: when none is saved,
    the workflow searches for one first (see workflow.py)."""
    return bool(business is not None and mode == "live" and business.business_id and not business.is_demo)


def cache_key(business_id: str, pages: PageSet) -> str:
    parts = [business_id, *sorted(f"{page.url}#{page.content_sha256}" for page in pages.pages)]
    parts += [groq.PROMPT_VERSION, groq.MODEL_ID]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


WEBSITE_NOTES = {
    "partially_corroborated": "This website is only partially corroborated: its name and city match the saved business, "
    "but no street address, map location or independent source ties it to this exact business.",
    "analyst_attested": "This website was saved on the analyst's confirmation; Solwise could not verify it automatically.",
}


FOUND_BY_SEARCH_NOTE = (
    "This website was found by an AI web search, not listed in OpenStreetMap or entered by the analyst. "
    "Research on it is provisional until an analyst confirms it."
)


def website_note(verification: str | None, source: str | None = None) -> list[dict[str, str]]:
    """gambit. unknowns that state how weakly the website is tied to the business, if it is."""
    texts = []
    if source == "groq_discovery":
        texts.append(FOUND_BY_SEARCH_NOTE)
    if WEBSITE_NOTES.get(verification or ""):
        texts.append(WEBSITE_NOTES[verification])
    return [{"origin": "gambit", "kind": "website_identity", "text": text} for text in texts]


def _unknowns(
    pages: PageSet, model_unknowns: list[str], verification: str | None = None, source: str | None = None
) -> list[dict[str, str]]:
    fixed = [
        f"{len(pages.pages)} page{'' if len(pages.pages) == 1 else 's'} of this one website "
        f"{'was' if len(pages.pages) == 1 else 'were'} read (never more than {MAX_PAGES}). Other pages, "
        "social media, reviews and other websites were not.",
        "Nothing is known about this business's internal data, finances, customers or operations.",
        "AI suggestions here are preliminary. Neither Solwise nor a person has verified them.",
    ]
    return (
        [{"origin": "gambit", "text": text} for text in fixed]
        + website_note(verification, source)
        + [{"origin": "ai", "text": text} for text in model_unknowns]
    )


def _report(
    business: BusinessRow,
    pages: PageSet,
    key: str,
    researched_at: str,
    status: str,
    output: validation.ValidatedOutput | None,
    *,
    sent_to_model: bool,
    discovery: dict[str, Any] | None = None,
    usage: dict[str, int] | None = None,
) -> dict[str, Any]:
    rule_based = [
        {"origin": "rule_based", "page_id": signal["page_id"], "signal_type": signal["signal_type"], "label": signal["statement"]}
        for page in pages.pages
        for signal in page.rule_signals
    ][:MAX_RULE_SIGNALS]
    output = output or validation.ValidatedOutput()
    return {
        "report_version": store.REPORT_VERSION,
        "schema": store.SCHEMA,
        "business_id": business.business_id,
        "business_name": business.name,
        "website_url": business.website_url,
        "researched_at": researched_at,
        "model_id": groq.MODEL_ID,
        "prompt_version": groq.PROMPT_VERSION,
        "cache_key": key,
        "website_source": business.website_source,
        "website_verification": business.website_verification,
        "website_discovery": discovery,
        "model_usage": usage,
        "source_pages": [page.public() for page in pages.pages],
        "skipped_pages": pages.skipped,
        "topic_coverage": pages.coverage,
        "classification_version": CLASSIFICATION_VERSION,
        "observed_signals": rule_based + output.observed_signals,
        "hypotheses": output.hypotheses,
        "suggested_service_categories": output.suggested_service_categories,
        "verification_questions": output.verification_questions,
        "unknowns": _unknowns(pages, output.unknowns, business.website_verification, business.website_source),
        "overall_research_status": status,
        "rejected_items": output.rejected,
        "provenance": {
            "fetched_by_gambit": True,
            "page_text_sent_to_model": sent_to_model,
            "verified_by_gambit": False,
            "preliminary": True,
            "ai_generated": [
                "hypotheses",
                "verification_questions",
                "labels of observed_signals with origin page_quote",
                "unknowns with origin ai",
            ],
        },
    }


def run_research(
    business: BusinessRow,
    *,
    research_dir: str | os.PathLike[str],
    fetcher_factory: FetcherFactory = SiteFetcher,
    client_factory: ClientFactory | None = None,
    environ: Mapping[str, str] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    discovery: dict[str, Any] | None = None,
) -> ResearchOutcome:
    """Research one business. Raises ResearchError (with a user-safe message) if it stops.

    ``discovery`` is the summary of the website search that found this business's website, if one
    was needed; it is recorded in the report."""
    if not business.business_id or not business.website_url or business.is_demo:
        raise ResearchError("not_eligible", "Only saved, real businesses with a public website can be researched.")
    directory = Path(research_dir)

    try:
        fetcher = fetcher_factory(business.website_url)
        pages = collect_pages(business.website_url, fetcher)
    except FetchBlocked as error:
        raise ResearchError(error.code, error.message) from None

    key = cache_key(business.business_id, pages)
    researched_at = now().astimezone(timezone.utc).isoformat(timespec="seconds")

    try:
        existing = store.load_report(business.business_id, directory)
    except store.ReportError:
        existing = None  # unusable file: it will be replaced by the new report
    if existing is not None and existing.get("cache_key") == key:
        # The pages are unchanged, so no AI request is needed. A report saved before pages were
        # classified by their own address is corrected from what it already holds (no fetching), and
        # the website's verification status may have changed, so keep that part current too.
        corrected = reclassify_saved_report(existing)
        if corrected is not existing:
            existing = corrected
            store.save_report(existing, directory)
        if (existing.get("website_source"), existing.get("website_verification"), existing.get("website_discovery")) != (
            business.website_source, business.website_verification, discovery
        ):
            existing = dict(
                existing,
                website_source=business.website_source,
                website_verification=business.website_verification,
                website_discovery=discovery,
                unknowns=[u for u in existing["unknowns"] if u.get("kind") != "website_identity"]
                + website_note(business.website_verification, business.website_source),
            )
            store.save_report(existing, directory)
        return ResearchOutcome(existing, from_cache=True, api_calls=0)

    if pages.total_characters < MIN_TOTAL_CHARS:
        report = _report(
            business, pages, key, researched_at, "insufficient_content", None, sent_to_model=False, discovery=discovery
        )
        store.save_report(report, directory)
        return ResearchOutcome(report, from_cache=False, api_calls=0)

    api_key = groq.api_key_from(environ)
    if api_key is None:
        raise ResearchError("missing_key", groq.MISSING_KEY_MESSAGE)
    try:
        client = (client_factory or (lambda value: groq.GroqClient(value)))(api_key)
        raw = client.generate_json(
            groq.SYSTEM_INSTRUCTION,
            groq.build_prompt(business.name, business.industry, business.location, pages.pages),
        )
    except groq.GroqError as error:
        raise ResearchError(error.code, error.message) from None

    try:
        output = validation.validate_model_output(raw, pages.pages)
    except validation.ModelOutputError:
        raise ResearchError(
            "malformed",
            "The AI's answer could not be used (it was not in the expected format), so nothing was saved. "
            "This used one AI request.",
        ) from None
    report = _report(
        business, pages, key, researched_at, output.status, output, sent_to_model=True,
        discovery=discovery, usage=getattr(client, "usage", None),
    )
    store.save_report(report, directory)
    return ResearchOutcome(report, from_cache=False, api_calls=1)
