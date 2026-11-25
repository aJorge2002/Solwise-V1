"""Cost metering of paid Groq requests through the existing AI ledger (``insights.ledger``).

``RunMeter`` is handed to code that makes provider requests (today: Deep Research) and turns each
request into one ledger row for the signed-in owner: reserve the worst case before the request, then
settle it with the provider's reported usage, or fail it. It adds no tables and no second ledger.

How cost is recorded, in the ledger's own terms:

* Reported usage: the request's actual prompt and completion tokens, priced with the configured prices.
* Usage not reported: the reserved worst-case amount, with ``tokens_reported = 0`` so it reads as an
  estimate. An unknown cost is never recorded as zero.
* A request that failed AFTER it may have been processed (timeout, network, unreadable reply) keeps its
  reserved amount, because the provider may still have billed it. One the provider rejected costs nothing.
  An unexpected local error also keeps the reserved amount ("interrupted").
* Browser search is billed by the provider per search on top of tokens, and that fee is not in the token
  counts. Each search request is therefore recorded with a configurable fee ESTIMATE (a lower bound: one
  search, page visits not counted) and a purpose that says so. Groq's own pages did not state the fee
  when this was written, so the default is unverified: set ``GAMBIT_AI_SEARCH_TOOL_USD`` from your invoice.
* Credits (the person's allowance) are charged once per investigation, on its first successful request,
  and returned if that request fails. Provider cost is tracked separately from credits.

Only ids, token counts and amounts are stored: never the question, page text, prompts, replies or keys.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from gambit.insights.ledger import AiLedger, BudgetExceeded, Limits, Pricing, _env, usd_to_micro
from gambit.research.deep_research.contracts import UsageLimitReached

SEARCH_TOOL_ENV_VAR = "GAMBIT_AI_SEARCH_TOOL_USD"
DEFAULT_SEARCH_TOOL_USD = "0.005"  # $5 per 1,000 searches as reported by a summary of Groq's pricing; UNVERIFIED
ANALYSIS_PURPOSE = "deep_research_analysis"
SEARCH_PURPOSE = "deep_research_search+tool_fee_estimated"
# These errors can arrive after the provider did the work, so their cost is unknown, not nil.
UNKNOWN_COST_CODES = frozenset({"timeout", "network", "malformed"})
# Shown on a research report when a limit stops it. Research wording: the financial messages talk about
# calculations and explanations, which would be wrong here. No amounts, ids or other accounts' figures.
LIMIT_MESSAGES = {
    "user_daily": "You have reached today's AI usage limit, so no research request was made. Try again tomorrow.",
    "user_total": "You have reached your beta AI usage limit, so no research request was made.",
    "user_credits": "You have reached your beta AI usage limit, so no research request was made.",
    "app_daily": "Solwise's AI usage limit for today has been reached, so no research request was made. Try again tomorrow.",
    "app_monthly": "Solwise's AI usage limit for this month has been reached, so no research request was made.",
    "plan_replies": "You have used this billing period's AI replies on your plan. They renew on your next billing date (shown in Billing), and nothing was charged. No research request was made.",
    "plan_required": "AI answers need an active plan or test access. Choose one in Billing; nothing was charged.",
}


def tool_fee_micro_from_env(environ: Mapping[str, str] | None = None) -> int:
    """The estimated browser-search fee per search request, in micro-dollars (validated, never a float)."""
    return usd_to_micro(_env(environ, SEARCH_TOOL_ENV_VAR) or DEFAULT_SEARCH_TOOL_USD, SEARCH_TOOL_ENV_VAR)


@dataclass
class Reservation:
    ledger_id: int
    kind: str  # "search" | "analysis"
    max_micro: int
    estimated_input_tokens: int
    output_allowance: int
    done: bool = False


def _reported(usage: object) -> tuple[int, int] | None:
    if isinstance(usage, dict) and isinstance(usage.get("prompt_tokens"), int) and isinstance(usage.get("completion_tokens"), int):
        return usage["prompt_tokens"], usage["completion_tokens"]
    return None


class RunMeter:
    """Meters one investigation's provider requests for one owner. Not shared between accounts or runs."""

    def __init__(
        self, ledger: AiLedger, owner_id: str, *, pricing: Pricing, limits: Limits, model: str, report_id: str | None,
        search_fee_micro: int, provider: str = "groq",
    ) -> None:
        self._ledger, self._owner, self._pricing, self._limits = ledger, owner_id, pricing, limits
        self._model, self._report_id, self._fee, self._provider = model, report_id, search_fee_micro, provider
        self._credited = False  # the investigation's one credit has been taken by a successful request

    def _search_fee(self, kind: str) -> int:
        return self._fee if kind == "search" else 0

    def reserve(self, kind: str, prompt_chars: int, output_allowance: int) -> Reservation:
        """Check every limit and record the worst case. Raises UsageLimitReached when a limit would be crossed."""
        estimated_input = prompt_chars // 3 + 300  # conservative: about 3 characters a token
        worst_case = self._pricing.cost_micro(estimated_input, output_allowance) + self._search_fee(kind)
        try:
            ledger_id = self._ledger.reserve(
                self._owner, provider=self._provider, model=self._model,
                purpose=SEARCH_PURPOSE if kind == "search" else ANALYSIS_PURPOSE,
                max_cost_micro=worst_case, limits=self._limits, credits=0 if self._credited else 1, report_id=self._report_id,
            )
        except BudgetExceeded as exceeded:
            raise UsageLimitReached(exceeded.scope, LIMIT_MESSAGES.get(exceeded.scope, "The AI usage limit was reached, so no research request was made.")) from None
        return Reservation(ledger_id, kind, worst_case, estimated_input, output_allowance)

    def settle(self, reservation: Reservation, usage: object) -> None:
        """Replace the reservation with the request's cost. Safe to call again: a finished request is ignored."""
        if reservation.done:
            return
        reported = _reported(usage)
        if reported is not None:
            tokens_in, tokens_out = reported
            cost = self._pricing.cost_micro(tokens_in, tokens_out) + self._search_fee(reservation.kind)
        else:  # nothing reported: the conservative estimate, marked as such, never zero
            tokens_in, tokens_out, cost = reservation.estimated_input_tokens, reservation.output_allowance, reservation.max_micro
        self._ledger.settle(reservation.ledger_id, input_tokens=tokens_in, output_tokens=tokens_out,
                            tokens_reported=reported is not None, cost_micro=cost)
        reservation.done = True
        self._credited = True

    def fail(self, reservation: Reservation, error_code: str, usage: object = None) -> None:
        """Close the reservation after a failed request. Safe to call again."""
        if reservation.done:
            return
        reported = _reported(usage)
        if reported is not None:
            charge = self._pricing.cost_micro(*reported) + self._search_fee(reservation.kind)
        elif error_code in UNKNOWN_COST_CODES or error_code == "interrupted":
            charge = reservation.max_micro  # may still have been billed: unknown, so not free
        else:
            charge = 0  # the provider refused the request
        self._ledger.fail(reservation.ledger_id, error_code=error_code, charge_micro=charge)
        reservation.done = True
