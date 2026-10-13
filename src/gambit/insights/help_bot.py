"""Sol's one optional AI question. Sol first answers from the fixed guide for free (``help_content.find``); only when the owner presses
"Ask the AI" does one metered request go to Groq (1 credit, no retry). The model sees the guide entries that fit the question plus the
list of other topics, and the question the owner typed: never a file, a figure, or anything about their business. It answers in a few
friendly words from the guide only; the answer is dropped if it names a number the guide and the question do not contain.

Nothing here logs the question or the reply. The ledger row holds ids, token counts and amounts only."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from gambit.insights.help_content import entries, find
from gambit.insights.ledger import AiLedger, BudgetExceeded, Limits, Pricing
from gambit.research.groq import MODEL_ID, GroqError

PURPOSE = "help_bot"
MAX_INPUT_TOKENS = 3_000
MAX_OUTPUT_TOKENS = 400
MAX_QUESTION_CHARS = 300
MAX_ANSWER_CHARS = 600
_UNKNOWN_COST = frozenset({"timeout", "network", "malformed", "truncated"})
_NUMBER = re.compile(r"\d[\d,.]*")
CORE = ("faq-start", "word-net-revenue", "word-gross-profit", "word-operating-profit", "word-net-profit")

SYSTEM = (
    "You are Sol, a warm, cheerful helper inside Solwise, a tool that reads a small business owner's financial files. "
    "Answer the owner's question in two or three short, plain, friendly sentences, using only the guide you are given. "
    "Do not invent features, numbers or facts. Do not give financial, tax or legal advice, and never say what their own numbers are. "
    "If the guide does not cover the question, say so kindly and point to the Help page. If the question is not about using "
    "Solwise or understanding its words, say you can only help with Solwise."
)
FALLBACK = "I can only answer from my guide, and it does not cover that. Try the Help page, or ask me another way."
MESSAGES = {
    "unavailable": "The AI helper is switched off on this server. The guide on the Help page can still answer most things.",
    "limit": "You have used today's AI allowance. The guide on the Help page can still answer most things.",
    "no_reply": "The AI did not answer this time, and nothing was changed. Try again in a minute, or use the guide.",
    "rejected": "The AI could not be used right now. The guide on the Help page can still answer most things.",
    "too_large": "That question is too long for me. Could you shorten it?",
}


@dataclass(frozen=True, slots=True)
class BotAnswer:
    state: str  # "answered" or a key of MESSAGES
    text: str


def _guide_for(question: str) -> tuple[list[dict[str, str]], list[str]]:
    everything = {e["id"]: e for e in entries()}
    fit = find(question, limit=4) or [everything[i] for i in CORE]
    shown = {e["id"] for e in fit}
    return ([{"question": e["q"], "answer": e["a"]} for e in fit], [e["q"] for e in everything.values() if e["id"] not in shown])


def _clean(text: Any, allowed: set[str]) -> str:
    if not isinstance(text, str):
        return ""
    text = re.sub(r"\s+", " ", text).strip()
    if not text or len(text) > MAX_ANSWER_CHARS:
        return ""
    if any(n.rstrip(".,") not in allowed for n in _NUMBER.findall(text)):
        return FALLBACK
    return text


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def ask(question: str, *, owner_id: str, client: Any | None, ledger: AiLedger, pricing: Pricing, limits: Limits) -> BotAnswer:
    question = re.sub(r"\s+", " ", question or "").strip()[:MAX_QUESTION_CHARS]
    if client is None:
        return BotAnswer("unavailable", MESSAGES["unavailable"])
    guide, other = _guide_for(question)
    prompt = json.dumps({"guide": guide, "other_topics_in_the_help_page": other, "question": question or "What can you help with?"}, ensure_ascii=False)
    schema = {"type": "object", "additionalProperties": False, "required": ["answer"], "properties": {"answer": {"type": "string"}}}
    estimated_input = (len(SYSTEM) + len(prompt) + len(json.dumps(schema))) // 3 + 300
    if estimated_input > MAX_INPUT_TOKENS:
        return BotAnswer("too_large", MESSAGES["too_large"])
    worst = pricing.cost_micro(estimated_input, MAX_OUTPUT_TOKENS)
    try:
        reservation = ledger.reserve(owner_id, provider="groq", model=MODEL_ID, purpose=PURPOSE, max_cost_micro=worst, limits=limits, credits=1)
    except BudgetExceeded:
        return BotAnswer("limit", MESSAGES["limit"])
    try:
        raw = client.generate_json(SYSTEM, prompt, schema=schema, schema_name="help_bot", max_completion_tokens=MAX_OUTPUT_TOKENS)
    except GroqError as error:
        charge = worst if error.code in _UNKNOWN_COST else 0
        ledger.fail(reservation, error_code=error.code, charge_micro=charge)
        state = "rejected" if charge == 0 else "no_reply"
        return BotAnswer(state, MESSAGES[state])
    except Exception:
        ledger.fail(reservation, error_code="interrupted", charge_micro=worst)
        return BotAnswer("no_reply", MESSAGES["no_reply"])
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
    allowed = {n.rstrip(".,") for n in _NUMBER.findall(prompt)}
    text = _clean(raw.get("answer"), allowed) if isinstance(raw, dict) else ""
    return BotAnswer("answered", text) if text else BotAnswer("no_reply", MESSAGES["no_reply"])
