"""Layer 2: the AI second check. One metered request per file, no retry, 1 credit. The model sees only ``Facts.to_prompt()`` (Python's
figures with their ids, the masked source rows behind them, the checks and counts). It may only raise concerns about figures or
rows it was given; it cannot change anything. Nothing here logs the prompt or the reply."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from gambit.insights.ledger import AiLedger, BudgetExceeded, Limits, Pricing
from gambit.research.groq import MODEL_ID, GroqError
from gambit.review.facts import Facts
from gambit.review.model import CONCERN_KINDS, Concern

PURPOSE = "ai_second_check"
CREDITS = 1
MAX_INPUT_TOKENS = 3_400  # Groq's free plan accepts about 3,500 a request (the real run was refused at far more)
MAX_OUTPUT_TOKENS = 1_500
MAX_CONCERNS = 12
MAX_EXPLANATION_CHARS = 240
_UNKNOWN_COST = frozenset({"timeout", "network", "malformed", "truncated"})
_NUMBER = re.compile(r"\d[\d,.]*")

SYSTEM = (
    "You are the second reviewer of a financial file that Solwise's Python code has already read. You are given Python's figures "
    "(each with an id and the file rows it came from), the masked source rows, the checks that passed or failed and counts. "
    "Decide whether each figure matches its source rows. Raise a concern only when a figure looks wrong against its own source "
    "row or against the other figures: a misread amount, a column matched to the wrong field, a wrong period or date, a wrong "
    "sign, a missing row, a duplicated row. Use only the ids you were given for ref (a figure id such as F3, or a source row "
    "id such as r12). Do not invent numbers, do not recalculate totals yourself, do not give advice. If everything agrees, "
    "return verdict agrees and no concerns. Keep each explanation to one short plain sentence. Python computes every total, count "
    "and group figure over every row of the file, but you are shown only some rows: do not raise a concern because the rows you "
    "see do not add up to a total, or because you cannot see every row. Do not raise a concern about a date that agrees with the "
    "date order the owner chose (see notes), or about a figure that the notes say Python calculates itself instead of copying. In a cash flow statement, a month whose parts "
    "do not add up to its closing cash is something Python has already reported to the owner: do not raise it again unless a figure "
    "differs from its own source row."
)
MESSAGES = {
    "unavailable": "The AI check is switched off on this server.",
    "limit": "You have used today's AI allowance (shared with questions and explanations).",
    "failed": "The AI check did not give a usable answer. Nothing was changed.",
    "too_large": "This file is too large for the AI check to read at once.",
}


def incomplete_message(rejected: int) -> str:
    """Why an AI reply with concerns Solwise could not check is not counted as agreeing with Python."""
    some, left = ("1 concern", "it was") if rejected == 1 else (f"{rejected} concerns", "they were")
    return (f"The AI check raised {some} that Solwise could not check against what it was sent, so {left} left out. "
            "This is not agreement with Python: run the check again, or save with the Python check.")


@dataclass(frozen=True, slots=True)
class ReviewOutcome:
    state: str  # "done", "incomplete" (some concerns could not be checked: never agreement) or a key of MESSAGES
    concerns: tuple[Concern, ...]
    message: str


def _schema() -> dict[str, Any]:
    concern = {"type": "object", "additionalProperties": False, "required": ["ref", "kind", "explanation"],
               "properties": {"ref": {"type": "string"}, "kind": {"type": "string", "enum": list(CONCERN_KINDS)},
                              "explanation": {"type": "string"}}}
    return {"type": "object", "additionalProperties": False, "required": ["verdict", "concerns"],
            "properties": {"verdict": {"type": "string", "enum": ["agrees", "concerns"]},
                           "concerns": {"type": "array", "items": concern}}}


def clean_concerns(raw: Any, facts: Facts, prompt: str) -> tuple[Concern, ...]:
    """Keep a concern only if it names an id that was sent, a known kind and an explanation with no number nobody gave the model."""
    if not isinstance(raw, list):
        return ()
    allowed = {n.rstrip(".,") for n in _NUMBER.findall(prompt)}
    figures = {f["id"]: f for f in facts.figures}
    kept: list[Concern] = []
    for item in raw[:MAX_CONCERNS]:
        if not isinstance(item, dict) or item.get("ref") not in facts.valid_refs or item.get("kind") not in CONCERN_KINDS:
            continue
        text = re.sub(r"\s+", " ", str(item.get("explanation") or "")).strip()
        if not text or len(text) > MAX_EXPLANATION_CHARS:
            continue
        if any(n.rstrip(".,") not in allowed for n in _NUMBER.findall(text)):
            continue
        kept.append(Concern(item["ref"], item["kind"], text, "ai", str(figures.get(item["ref"], {}).get("value", ""))))
    return tuple(kept)


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def review(facts: Facts, *, owner_id: str, client: Any | None, ledger: AiLedger, pricing: Pricing, limits: Limits) -> ReviewOutcome:
    def stop(state: str) -> ReviewOutcome:
        return ReviewOutcome(state, (), MESSAGES[state])

    if client is None:
        return stop("unavailable")
    schema = _schema()
    fixed = len(SYSTEM) + len(json.dumps(schema))
    facts = facts.fitted((MAX_INPUT_TOKENS - 300) * 3 - fixed)
    prompt = facts.to_prompt()
    estimated_input = (len(SYSTEM) + len(prompt) + len(json.dumps(schema))) // 3 + 300
    if estimated_input > MAX_INPUT_TOKENS:
        return stop("too_large")
    worst = pricing.cost_micro(estimated_input, MAX_OUTPUT_TOKENS)
    try:
        reservation = ledger.reserve(owner_id, provider="groq", model=MODEL_ID, purpose=PURPOSE, max_cost_micro=worst,
                                     limits=limits, credits=CREDITS)
    except BudgetExceeded:
        return stop("limit")
    try:
        raw = client.generate_json(SYSTEM, prompt, schema=schema, schema_name="second_check", max_completion_tokens=MAX_OUTPUT_TOKENS)
    except GroqError as error:
        ledger.fail(reservation, error_code=error.code, charge_micro=worst if error.code in _UNKNOWN_COST else 0)
        return stop("failed")
    except Exception:
        ledger.fail(reservation, error_code="interrupted", charge_micro=worst)
        return stop("failed")
    usage = getattr(client, "usage", None)
    if isinstance(usage, dict) and _whole(usage.get("prompt_tokens")) and _whole(usage.get("completion_tokens")):
        ledger.settle(reservation, input_tokens=usage["prompt_tokens"], output_tokens=usage["completion_tokens"], tokens_reported=True,
                      cost_micro=pricing.cost_micro(usage["prompt_tokens"], usage["completion_tokens"]))
    else:
        ledger.settle(reservation, input_tokens=estimated_input, output_tokens=MAX_OUTPUT_TOKENS, tokens_reported=False, cost_micro=worst)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = None
    if not isinstance(raw, dict) or raw.get("verdict") not in ("agrees", "concerns") or not isinstance(raw.get("concerns"), list):
        return stop("failed")
    kept = clean_concerns(raw["concerns"], facts, prompt)
    rejected = len(raw["concerns"]) - len(kept)  # dropped by the checks, or past the reading limit
    if rejected:
        return ReviewOutcome("incomplete", kept, incomplete_message(rejected))
    return ReviewOutcome("done", kept, "")
