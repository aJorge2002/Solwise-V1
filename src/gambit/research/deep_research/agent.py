"""The Deep Research agent: one company + one research question -> a bounded, evidence-linked report.

    validate request and owner      -> DeepResearchError (invalid_request / forbidden)
    resolve the saved company       -> ClarificationNeeded / DeepResearchError (company_not_found)
    reuse a recent identical report -> returned without any Groq request
    up to 2 rounds:
        plan the search             (the question, then the most important gap)
        Groq-assisted discovery     (one browser-search request; addresses only, untrusted)
        safely fetch original pages (the company's own site in round 1, plus new external pages)
        analyse and validate        (one strict-JSON request; quotes checked against fetched text)
        stop if answered, out of rounds/queries/requests/time, or nothing new was found
    classify, rank competing explanations, store with usage, return

It reuses website research throughout: ``SiteFetcher`` (public addresses only, robots.txt, limits),
``collect_pages`` for the company's own site, the page cleaner and redaction, ``check_quote`` and
the Groq client. Budgets in ``Limits`` are checked in code before every Groq request and fetch.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from gambit.discovery.service import BusinessRow, business_by_id
from gambit.research import discovery as site_discovery
from gambit.research import groq, websites
from gambit.research.pages import collect_pages
from gambit.research.safe_fetch import FetchBlocked, SiteFetcher

from . import analysis, sources as src
from . import store
from .contracts import (EXPANDED, EXPANDED_FLAG, MODES, SOURCE_FIRST, SOURCE_FIRST_LIMITS, ClarificationNeeded,
                        DeepResearchError, Limits, ResearchRequest, ResearchResult, Usage, UsageLimitReached, clamp_to)
from gambit.research.pages import MIN_TOTAL_CHARS

TRANSIENT = frozenset({"timeout", "quota", "service_unavailable", "network"})
QUESTION_MIN, QUESTION_MAX = 10, 400
_QUESTION_ALLOWED = re.compile(r"^[^<>\x00-\x08\x0b\x0c\x0e-\x1f]+$")


class _Stop(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def question_key(question: str) -> str:
    return hashlib.sha256(" ".join(question.lower().split()).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ request and identity


def validate_request(request: ResearchRequest) -> str:
    if not isinstance(request.owner_id, str) or not request.owner_id.strip():
        raise DeepResearchError("forbidden", "Deep Research needs a signed-in user.")
    question = " ".join((request.question or "").split())
    problems = []
    if len(question) < QUESTION_MIN:
        problems.append(f"The question must be at least {QUESTION_MIN} characters.")
    if len(question) > QUESTION_MAX:
        problems.append(f"The question must be at most {QUESTION_MAX} characters.")
    if question and not _QUESTION_ALLOWED.fullmatch(question):
        problems.append("The question contains characters that are not allowed.")
    if bool(request.business_id) == bool(request.company_name):
        problems.append("Choose exactly one company.")
    if request.mode not in MODES:
        problems.append("Unknown research mode.")
    if problems:
        raise DeepResearchError("invalid_request", "The research request is not valid: " + " ".join(problems), problems)
    return question


def resolve_company(conn: sqlite3.Connection, request: ResearchRequest, websites_dir: Any,
                    discovery_dir: Any) -> BusinessRow:
    """A saved, real (non-demo) business with its best-known website (analyst-confirmed, then
    OpenStreetMap, then a previously selected search result: the same rules as website research)."""
    if request.business_id:
        business = business_by_id(conn, request.business_id)
        if business is None:
            raise DeepResearchError("company_not_found", "That company is not among the saved businesses.")
    else:
        wanted = " ".join(request.company_name.split()).lower()
        ids = [row[0] for row in conn.execute("SELECT id FROM businesses WHERE lower(trim(name)) = ?", (wanted,))]
        if not ids:
            raise DeepResearchError("company_not_found",
                                    "No saved business has that name. Save it from Explore first, or choose it from the list.")
        if len(ids) > 1:
            rows = [business_by_id(conn, i) for i in ids]
            raise ClarificationNeeded("Several saved businesses have that name. Choose the right one.", [
                {"business_id": r.business_id, "name": r.name, "industry": r.industry, "location": r.location,
                 "website_url": r.website_url} for r in rows if r])
        business = business_by_id(conn, ids[0])
    if business is None or business.is_demo or not business.business_id:
        raise DeepResearchError("company_not_found", "Only saved, real businesses can be researched.")
    websites.apply_confirmed([business], websites_dir)
    site_discovery.apply_discovered([business], discovery_dir)
    return business


def _company(business: BusinessRow) -> dict[str, Any]:
    return {"business_id": business.business_id, "name": business.name, "industry": business.industry,
            "location": business.location, "website_url": business.website_url,
            "website_source": business.website_source, "website_verification": business.website_verification}


# ------------------------------------------------------------------ the agent


class _Run:
    def __init__(self, client: Any, fetcher_factory: Callable[[str], SiteFetcher], limits: Limits,
                 clock: Callable[[], float], sleep: Callable[[float], None], meter: Any = None):
        self.client, self.fetcher_factory, self.limits = client, fetcher_factory, limits
        self.clock, self.sleep = clock, sleep
        self.meter = meter  # records each provider request in the AI ledger (None: not metered)
        self.budget_message = ""
        self.started = clock()
        self.usage = Usage()
        self.log: list[dict[str, Any]] = []
        self.privacy: dict[str, int] = {"personal_names_redacted": 0, "testimonial_lines_dropped": 0, "handles_redacted": 0}

    def screen(self, text: str, company_name: str) -> str:
        """Privacy-screen text before it can be sent to the model; counts what was removed."""
        text, found = src.screen_privacy(text, company_name)
        for key, value in found.items():
            self.privacy[key] += value
        return text

    def check_time(self) -> None:
        if self.clock() - self.started >= self.limits.deadline_seconds:
            raise _Stop("deadline")

    def groq(self, kind: str, call: Callable[[], Any], prompt_chars: int = 0) -> Any:
        """One logical Groq request with the transient-retry rule; every attempt is budgeted first,
        including a pre-flight size check so an oversized or unaffordable request is never sent.
        Permanent errors (HTTP 400/401/403 and other non-transient codes) are never retried."""
        estimate = prompt_chars // 4 + 1
        allowance = (self.limits.search_output_allowance if kind == "search"
                     else self.limits.analysis_output_allowance)
        for attempt in range(self.limits.max_transient_retries + 1):
            self.check_time()
            if estimate > self.limits.max_prompt_tokens:
                raise _Stop("request_too_large")
            if self.usage.total_tokens + estimate + allowance > self.limits.max_total_tokens:
                raise _Stop("token_budget")
            if self.usage.groq_requests >= self.limits.max_groq_requests:
                raise _Stop("groq_budget")
            reservation = None
            if self.meter is not None:  # the account's usage limits, checked before anything is sent
                try:
                    reservation = self.meter.reserve(kind, prompt_chars, allowance)
                except UsageLimitReached as limit:
                    self.budget_message = limit.message
                    self.log.append({"step": kind, "outcome": f"ai_budget:{limit.scope}", "attempt": attempt + 1})
                    raise _Stop(f"ai_budget:{limit.scope}") from None
            self.usage.groq_requests += 1
            if kind == "search":
                self.usage.search_queries += 1 if attempt == 0 else 0
            else:
                self.usage.analysis_requests += 1 if attempt == 0 else 0
            try:
                result = call()
            except groq.GroqError as error:
                provider_usage = getattr(self.client, "usage", None)
                self.usage.add_tokens(provider_usage)
                if reservation is not None:
                    self.meter.fail(reservation, error.code, provider_usage)
                self.log.append({
                    "step": kind, "outcome": f"error:{error.code}", "attempt": attempt + 1,
                    "message": error.message[:200], "http_status": getattr(error, "status", None),
                    "provider_code": getattr(error, "provider_code", None),
                    "request_id": getattr(error, "request_id", None),
                    "diagnostic": getattr(error, "diagnostic", None),
                    "retry_after": getattr(error, "retry_after", None),
                    "estimated_prompt_tokens": estimate, "tokens_used_so_far": self.usage.total_tokens})
                if error.code not in TRANSIENT or attempt == self.limits.max_transient_retries:
                    raise _Stop(f"groq_error:{error.code}") from None
                # A rate limit says how long to wait; a fixed short pause would only fail again.
                wait = self.limits.retry_wait_seconds
                if getattr(error, "retry_after", None):
                    wait = min(max(error.retry_after, wait), self.limits.max_retry_wait_seconds)
                if self.clock() - self.started + wait >= self.limits.deadline_seconds:
                    raise _Stop(f"groq_error:{error.code}") from None  # waiting would pass the deadline
                self.usage.retries += 1
                self.sleep(wait)
            except BaseException:  # not a provider error: close the reservation so it is never left open, then re-raise
                if reservation is not None:
                    self.meter.fail(reservation, "interrupted", None)
                raise
            else:
                provider_usage = getattr(self.client, "usage", None)
                self.usage.add_tokens(provider_usage)
                if reservation is not None:
                    self.meter.settle(reservation, provider_usage)
                self.log.append({"step": kind, "outcome": "ok", "attempt": attempt + 1})
                return result
        raise _Stop("groq_budget")  # pragma: no cover - the loop always returns or raises


def run_deep_research(
    request: ResearchRequest,
    *,
    conn: sqlite3.Connection,
    store_dir: str | Path,
    websites_dir: str | Path,
    discovery_dir: str | Path,
    client_factory: Callable[[str], Any] | None = None,
    fetcher_factory: Callable[[str], SiteFetcher] = SiteFetcher,
    environ: Mapping[str, str] | None = None,
    limits: Limits | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    meter_factory: Callable[[str], Any] | None = None,
) -> ResearchResult:
    """Run one bounded investigation. Raises DeepResearchError (or ClarificationNeeded) before any
    network use when the request, permission, company or configuration is not acceptable; otherwise
    always stores and returns a report whose ``status`` says how far research got."""
    question = validate_request(request)
    mode = request.mode
    if mode == EXPANDED and (environ or {}).get(EXPANDED_FLAG) != "1":
        raise DeepResearchError(
            "mode_disabled", "Expanded research is disabled. Source-first research (the company's own website) is available.")
    # Source-first limits are a ceiling a caller can tighten but never loosen.
    limits = (clamp_to(limits, SOURCE_FIRST_LIMITS) if limits else SOURCE_FIRST_LIMITS) if mode == SOURCE_FIRST         else (limits or Limits())
    business = resolve_company(conn, request, websites_dir, discovery_dir)
    company = _company(business)
    key = question_key(f"{mode}::{question}")

    cached = store.find_recent(request.owner_id, business.business_id, key, store_dir, limits.cache_hours, now())
    if cached is not None:
        return ResearchResult(cached, True)

    api_key = groq.api_key_from(environ)
    if not api_key:
        raise DeepResearchError("missing_key", groq.MISSING_KEY_MESSAGE)
    client = client_factory(api_key) if client_factory else groq.GroqClient(api_key)

    report_id = uuid.uuid4().hex  # known up front so each provider request can be recorded against its report
    run = _Run(client, fetcher_factory, limits, clock, sleep, meter=meter_factory(report_id) if meter_factory else None)
    collected: list[src.Source] = []
    rejected_sources: list[dict[str, str]] = []
    skipped_sources: list[dict[str, str]] = []
    seen: set[str] = set()
    own_hosts: set[str] = set()
    result: dict[str, Any] | None = None
    gaps: list[str] = []
    focus: str | None = None
    rounds = 0
    stop_reason = "answered"

    def next_id() -> str:
        return f"s{len(collected) + 1}"

    try:
        if mode == SOURCE_FIRST and not business.website_url:
            raise _Stop("no_website")
        # The company's own website: the same page reader website research uses (up to 3 pages).
        if business.website_url:
            try:
                fetcher = fetcher_factory(business.website_url)
                own_hosts = {h.removeprefix("www.") for h in fetcher.hosts}
                pages = collect_pages(business.website_url, fetcher)
                for page in pages.pages:
                    seen.add(src.canonical(page.url))
                    collected.append(src.make_source(next_id(), page.url, "company_website",
                                                     run.screen(page.text, company["name"]), page.text_truncated, 1))
                run.usage.company_pages_fetched = len(pages.pages)
                skipped_sources += [{"url": s["url"], "reason": s["message"]} for s in pages.skipped]
            except FetchBlocked as error:
                skipped_sources.append({"url": business.website_url, "reason": error.message})

        if mode == SOURCE_FIRST:
            if not collected:
                raise _Stop("website_inaccessible")
            if sum(len(c.text) for c in collected) < MIN_TOTAL_CHARS:
                raise _Stop("not_enough_text")
            collected = _fit_sources(company, question, collected, limits)
            prompt_text = analysis.build_prompt(company, question, collected, [], compact=True)
            raw = run.groq("analysis", lambda: client.generate_json(
                analysis.SYSTEM_INSTRUCTION, prompt_text, schema=analysis.RESPONSE_SCHEMA,
                schema_name=analysis.SCHEMA_NAME, max_completion_tokens=limits.analysis_output_allowance),
                len(analysis.SYSTEM_INSTRUCTION) + len(prompt_text) + len(json.dumps(analysis.RESPONSE_SCHEMA)))
            rounds = 1
            try:
                result = analysis.validate(analysis.parse(raw), collected, company["name"])
            except analysis.InvalidModelOutput:
                raise _Stop("invalid_model_output") from None
            gaps = result["gaps"]
            stop_reason = "answered" if result["answered"] and not gaps else "max_rounds"

        while mode != SOURCE_FIRST:
            if rounds >= limits.max_rounds:
                stop_reason = "max_rounds"
                break
            if run.usage.search_queries >= limits.max_search_queries:
                stop_reason = "max_search_queries"
                break
            rounds += 1
            prompt = src.build_search_prompt(company, question, focus)
            reply = run.groq("search", lambda: client.search_websites(src.SEARCH_SYSTEM_INSTRUCTION, prompt),
                        len(src.SEARCH_SYSTEM_INSTRUCTION) + len(prompt))
            urls, rejected = src.screen(src.candidate_urls(reply.text, list(reply.source_urls or [])),
                                        seen=seen, own_hosts=own_hosts)
            rejected_sources += rejected
            new_sources = 0
            for url in urls:
                if run.usage.external_fetch_attempts >= limits.max_external_sources:
                    rejected_sources.append({"url": url[:200], "reason": "external source limit reached"})
                    continue
                run.check_time()
                run.usage.external_fetch_attempts += 1
                try:
                    page = fetcher_factory(url).fetch_page(url)
                except FetchBlocked as error:
                    skipped_sources.append({"url": url[:200], "reason": error.message})
                    continue
                seen.add(src.canonical(page.url))
                text, truncated = src.page_text(page.html, limits.max_source_chars, company["name"], run.privacy)
                if len(text) < src.MIN_SOURCE_CHARS:
                    skipped_sources.append({"url": page.url[:200], "reason": "too little readable text"})
                    continue
                collected.append(src.make_source(next_id(), page.url, "groq_discovery", text, truncated, rounds))
                run.usage.external_sources_fetched += 1
                new_sources += 1
            run.log.append({"step": "round", "round": rounds, "new_external_sources": new_sources})
            if rounds > 1 and new_sources == 0:
                stop_reason = "no_new_sources"
                break
            if not collected:
                stop_reason = "no_sources"
                break
            analysis_prompt = analysis.build_prompt(company, question, collected, gaps)
            raw = run.groq("analysis", lambda: client.generate_json(
                analysis.SYSTEM_INSTRUCTION, analysis_prompt, schema=analysis.RESPONSE_SCHEMA,
                schema_name=analysis.SCHEMA_NAME), len(analysis.SYSTEM_INSTRUCTION) + len(analysis_prompt)
                + len(json.dumps(analysis.RESPONSE_SCHEMA)))
            try:
                result = analysis.validate(analysis.parse(raw), collected, company["name"])
            except analysis.InvalidModelOutput:
                raise _Stop("invalid_model_output") from None
            gaps = result["gaps"]
            if result["answered"] and not gaps:
                stop_reason = "answered"
                break
            focus = result["follow_up_query"] or (gaps[0] if gaps else None)
    except _Stop as stop:
        stop_reason = stop.reason

    run.usage.elapsed_seconds = round(run.clock() - run.started, 2)
    report = _report(request, company, question, key, collected, result, gaps, stop_reason, rounds,
                     rejected_sources, skipped_sources, run, now(), mode, report_id)
    store.save_report(report, store_dir)
    return ResearchResult(report, False)


def _fit_sources(company: dict[str, Any], question: str, collected: list[src.Source], limits: Limits) -> list[src.Source]:
    """Reduce the company pages so the whole analysis request stays within ``max_prompt_tokens``
    (4 characters per token). Only whole lines are dropped, so exact quotes stay checkable."""
    wrappers = sum(len(f'<source id="{c.id}" url="{c.url}" origin="{c.origin}">') + len("</source>") + 2 for c in collected)
    fixed = (len(analysis.SYSTEM_INSTRUCTION) + len(json.dumps(analysis.RESPONSE_SCHEMA))
             + len(analysis.build_prompt(company, question, [], [], compact=True)) + wrappers + 8)
    return src.fit_to_budget(collected, question, max(0, limits.max_prompt_tokens * 4 - fixed))


PRIVACY_SENT = [
    "the business's name, industry, location and website address (public details of a saved business)",
    "the research question",
    "the screened text of the fetched pages (emails, phone numbers, personal names written next to a role, "
    "testimonial and review lines, and social media handles are removed first)",
]
PRIVACY_NOT_SENT = [
    "the signed-in owner id or any account detail",
    "internal business and report ids",
    "uploaded or private documents (none are used by Deep Research)",
    "the Groq API key (it travels only in the request header)",
]
MODE_NOTES = {
    SOURCE_FIRST: ("Source-first research: only the company's own website was read (up to 3 pages) and one AI analysis "
                   "was made. This is not independent research about the business: other sources, news, reviews and "
                   "records were not consulted."),
    EXPANDED: "Expanded research: public pages found by an AI web search were read in addition to the company's website.",
}


def _report(request: ResearchRequest, company: dict[str, Any], question: str, key: str,
            collected: list[src.Source], result: dict[str, Any] | None, gaps: list[str], stop_reason: str,
            rounds: int, rejected_sources: list, skipped_sources: list, run: _Run, created: datetime,
            mode: str = EXPANDED, report_id: str | None = None) -> dict[str, Any]:
    qf = analysis.quote_first(result, collected) if result else {
        "observations": [], "hypotheses": [], "unverified_interpretations": [], "source_statements": [],
        "answer_basis": "none"}
    observations, hypotheses = qf["observations"], qf["hypotheses"]  # only what the quotes clearly support
    if result is None and (stop_reason.startswith("groq_error") or stop_reason.startswith("ai_budget")
                           or stop_reason in ("invalid_model_output", "request_too_large", "token_budget")):
        status = "failed"
    elif result is None or not (observations or hypotheses):
        status = "insufficient_evidence"  # nothing was verified or supported (unverified interpretations do not count)
    elif stop_reason == "answered":
        status = "completed"
    else:
        status = "stopped_at_limit"
    limits_note = {
        "max_rounds": "Research stopped after the maximum number of rounds.",
        "max_search_queries": "Research stopped at the search-query limit.",
        "groq_budget": "Research stopped at the AI request limit.",
        "deadline": "Research stopped at the time limit.",
        "no_new_sources": "A further search found no new usable sources.",
        "no_sources": "No usable source could be read.",
        "no_website": "No website is known for this company, so there was nothing to read.",
        "website_inaccessible": "The company's website could not be read (see the pages not used).",
        "not_enough_text": "The company's website has too little readable text to analyse.",
        "invalid_model_output": "The AI's answer was not in the expected format, so nothing from it was used.",
        "request_too_large": "The request was too large to send safely, so no AI request was made for it.",
        "token_budget": "Research stopped at the token budget before a request that would have exceeded it.",
    }
    unresolved = list(gaps)
    if status == "insufficient_evidence" and qf["unverified_interpretations"]:
        unresolved.append("None of the AI's statements was fully supported by its quotes, so nothing is reported as "
                          "verified or supported.")
    if stop_reason in limits_note:
        unresolved.append(limits_note[stop_reason])
    elif stop_reason.startswith("ai_budget"):
        unresolved.append(run.budget_message or "The AI usage limit was reached, so no AI request was made.")
    elif stop_reason.startswith("groq_error"):
        unresolved.append(f"An AI request failed ({stop_reason.split(':', 1)[1]}); research did not complete.")
    return {
        "schema": store.SCHEMA, "report_id": report_id or uuid.uuid4().hex, "owner_id": request.owner_id,
        "mode": mode, "mode_note": MODE_NOTES[mode],
        "created_at": created.isoformat(timespec="seconds"), "company": company, "question": question,
        "question_key": key, "status": status, "stop_reason": stop_reason, "rounds_completed": rounds,
        "sources": [s.public() for s in collected], "observations": observations, "hypotheses": hypotheses,
        "source_statements": qf["source_statements"], "unverified_interpretations": qf["unverified_interpretations"],
        "answer_basis": qf["answer_basis"],
        "competing_explanations": analysis.competing(hypotheses), "gaps": unresolved,
        "rejected_items": result["rejected_items"] if result else [], "rejected_sources": rejected_sources,
        "skipped_sources": skipped_sources, "usage": vars(run.usage), "steps": run.log,
        "limits": vars(run.limits),
        "privacy": {**run.privacy, "sent_to_model": PRIVACY_SENT, "not_sent_to_model": PRIVACY_NOT_SENT},
        "model": {"id": groq.MODEL_ID, "search_prompt": src.SEARCH_PROMPT_VERSION, "analysis_prompt": analysis.PROMPT_VERSION},
        "provenance": {"verified_by_gambit": False, "preliminary": True, "fetched_by_gambit": True,
                       "quotes_checked_against_fetched_text": True,
                       "ai_generated": ["observation and hypothesis wording", "gaps", "source suggestions"]},
    }
