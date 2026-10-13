"""Typed inputs, limits and errors of the Deep Research agent."""

from __future__ import annotations

from dataclasses import dataclass, field, fields, replace
from typing import Any

SOURCE_FIRST = "source_first"  # known website -> up to 3 pages -> one analysis (no web search)
EXPANDED = "expanded"  # Groq-assisted discovery of outside sources; disabled until explicitly enabled
MODES = (SOURCE_FIRST, EXPANDED)
EXPANDED_FLAG = "GAMBIT_DEEP_RESEARCH_EXPANDED"  # set to "1" to allow expanded research


@dataclass(frozen=True)
class ResearchRequest:
    """One research request: who asks, which saved company (by id or exact name), what question and
    which mode (source-first unless the caller asks for the expanded mode)."""

    owner_id: str
    question: str
    business_id: str | None = None
    company_name: str | None = None
    mode: str = SOURCE_FIRST


@dataclass(frozen=True)
class Limits:
    """Per-run budgets, enforced in code before every call. Every retry counts."""

    max_search_queries: int = 3
    max_external_sources: int = 5  # fetch attempts on pages outside the company's own website
    max_rounds: int = 2
    max_transient_retries: int = 2  # per Groq request (timeout, 429, 5xx, network)
    max_groq_requests: int = 6  # searches + analyses + retries
    deadline_seconds: float = 240.0
    retry_wait_seconds: float = 2.0
    max_retry_wait_seconds: float = 60.0  # cap on a rate limit's Retry-After
    max_source_chars: int = 5_000  # per external page
    max_prompt_tokens: int = 20_000  # estimated (4 characters per token); larger requests are never sent
    max_total_tokens: int = 50_000  # reported tokens so far + the next request's estimate + its output allowance
    search_output_allowance: int = 2_048  # groq.SEARCH_MAX_OUTPUT_TOKENS
    analysis_output_allowance: int = 4_096  # groq.MAX_OUTPUT_TOKENS
    cache_hours: float = 24.0


SOURCE_FIRST_LIMITS = Limits(
    max_search_queries=0, max_external_sources=0, max_rounds=1, max_transient_retries=0, max_groq_requests=1,
    deadline_seconds=90.0, max_source_chars=6_000, max_prompt_tokens=4_000, max_total_tokens=6_000,
    analysis_output_allowance=1_024,
)


def clamp_to(limits: Limits, ceiling: Limits) -> Limits:
    """``limits`` with every numeric field held at or below ``ceiling``: a caller can tighten a
    mode's limits but never loosen them."""
    return replace(limits, **{f.name: min(getattr(limits, f.name), getattr(ceiling, f.name)) for f in fields(Limits)})


@dataclass
class ResearchResult:
    report: dict[str, Any]
    from_cache: bool


class DeepResearchError(Exception):
    """Research did not start or could not proceed. ``message`` is safe to show."""

    def __init__(self, code: str, message: str, problems: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.problems = problems or []


class UsageLimitReached(Exception):
    """A usage or spending limit would be crossed, so no provider request was made. Raised by a meter
    (see ``insights.metering``); ``scope`` says which limit and ``message`` is safe to show."""

    def __init__(self, scope: str, message: str):
        super().__init__(message)
        self.scope = scope
        self.message = message


class ClarificationNeeded(DeepResearchError):
    """The company reference matched several saved companies; the person must choose one."""

    def __init__(self, message: str, candidates: list[dict[str, Any]]):
        super().__init__("needs_clarification", message)
        self.candidates = candidates


@dataclass
class Usage:
    groq_requests: int = 0
    search_queries: int = 0
    analysis_requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    company_pages_fetched: int = 0
    external_sources_fetched: int = 0
    external_fetch_attempts: int = 0
    retries: int = 0
    elapsed_seconds: float = 0.0
    tokens_reported: bool = field(default=False)

    def add_tokens(self, usage: dict[str, int] | None) -> None:
        if not usage:
            return
        self.tokens_reported = True
        self.prompt_tokens += int(usage.get("prompt_tokens", 0))
        self.completion_tokens += int(usage.get("completion_tokens", 0))
        self.total_tokens += int(usage.get("total_tokens", 0))
