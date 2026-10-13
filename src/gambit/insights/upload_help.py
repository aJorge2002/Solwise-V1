"""AI help on the upload check pages (G3, design D2/D3 approved 2026-10-13). One metered request per click, no retry, one
credit from the shared allowance. The model sees only a fact sheet built in code: what kind of file this looks like, the
list of steps still to do (fixed text), the column HEADINGS the owner already sees, counts and refusal codes. Never a
cell value, a customer name, an amount or the file. It answers with a short plain explanation and picks its next step
from a closed list; the explanation is dropped if it contains a number that is not in the fact sheet or the question.

Nothing here logs the fact sheet, the question or the reply. The ledger row holds ids, token counts and amounts only."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from gambit.insights.ledger import AiLedger, BudgetExceeded, Limits, Pricing
from gambit.research.groq import MODEL_ID, GroqError

PURPOSE = "upload_help"
MAX_INPUT_TOKENS = 3_000
MAX_OUTPUT_TOKENS = 500
MAX_QUESTION_CHARS = 300
MAX_EXPLANATION_CHARS = 500
MAX_HEADINGS = 40
_UNKNOWN_COST = frozenset({"timeout", "network", "malformed", "truncated"})

NEXT_STEPS = {
    "choose_kind": "Say what kind of sales file this is in the Questions box, then press Save answers.",
    "match_columns": "Use the table “How each column was read” to choose the date column and the amount column, then press Use this matching.",
    "answer_questions": "Answer the open questions on this page, then press Save answers.",
    "check_unreadable_rows": "Look at “Problems and checks”: it lists the rows that could not be read. Usually a date or amount column is matched wrongly.",
    "try_profit_and_loss": "If this is a profit and loss, use “Not a sales file? Read it as a profit and loss”.",
    "upload_another": "Export the report again from your accounting or sales system as CSV UTF-8 or Excel, and upload that file.",
    "download_template": "Download the profit-and-loss template, copy your numbers into it and upload it.",
}
SYSTEM = (
    "You help a small-business owner who is stuck on Solwise's file check page. You get a fact sheet: what Solwise "
    "thinks the file is, the steps still to do, the column headings and counts. You never see the file's contents. "
    "Explain in two or three short plain sentences what is stopping them, using only the fact sheet. Do not invent "
    "columns, numbers, causes or features. Do not give financial advice. Then choose the one next step that fits. "
    "If the question is not about getting this file checked, say you can only help with the file check. "
    "Solwise reads: profit and loss, sales exports, balance sheets, cash flow statements, CRM deal pipelines and sales target sheets, as CSV, Excel or text PDF. "
    "Common causes: amounts written in thousands or millions without saying so; more than one currency in a file (never converted); "
    "a statement of the wrong type (a cash flow is not a profit and loss); a month that does not exist, such as 2026-13; a blank amount "
    "(unknown, never zero); the same row twice; dates that read two ways such as 03/07/2026."
)
FALLBACK = "I can only help with getting this file checked."
MESSAGES = {
    "unavailable": "AI help is switched off on this server. Follow the list at the top of the page instead.",
    "limit": "You have used today's AI allowance (shared with report questions and explanations). Follow the list at the top of the page, or try again later.",
    "no_reply": "AI help did not answer. Nothing was charged beyond the estimate shown in your usage. Follow the list at the top of the page.",
    "rejected": "AI help could not be used right now. Follow the list at the top of the page.",
    "too_large": "This file is too wide to describe to AI help. Follow the list at the top of the page.",
}


@dataclass(frozen=True, slots=True)
class HelpAnswer:
    state: str  # "answered" or a key of MESSAGES
    explanation: str
    next_step: str  # key of NEXT_STEPS, or ""
    message: str  # the fixed text shown when state != "answered"

    @property
    def next_step_text(self) -> str:
        return NEXT_STEPS.get(self.next_step, "")


def fact_sheet(*, file_kind: str, steps: list[tuple[str, bool]], headings: list[str], rows_read: int | None = None,
               rows_left_out: int | None = None, refusal_codes: list[str] | None = None) -> dict[str, Any]:
    """What the model may see. ``steps`` are the page's own fixed step labels with whether each is done."""
    sheet: dict[str, Any] = {
        "file_kind_guess": file_kind,
        "steps": [{"step": label, "done": done} for label, done in steps],
        "column_headings": [re.sub(r"\s+", " ", h).strip()[:60] for h in headings if h.strip()][:MAX_HEADINGS],
    }
    if rows_read is not None:
        sheet["rows_read"] = rows_read
    if rows_left_out is not None:
        sheet["rows_left_out"] = rows_left_out
    if refusal_codes:
        sheet["problem_codes"] = refusal_codes[:10]
    return sheet


def _schema() -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": ["explanation", "next_step"],
            "properties": {"explanation": {"type": "string"}, "next_step": {"type": "string", "enum": list(NEXT_STEPS)}}}


_NUMBER = re.compile(r"\d[\d,.]*")


def _allowed_numbers(sheet: dict[str, Any], question: str) -> set[str]:
    return set(_NUMBER.findall(json.dumps(sheet) + " " + question))


def clean_explanation(text: Any, sheet: dict[str, Any], question: str) -> str:
    """The model's words, or "" when they cannot be trusted: not text, too long, or naming a number nobody gave it."""
    if not isinstance(text, str):
        return ""
    text = re.sub(r"\s+", " ", text).strip()
    if not text or len(text) > MAX_EXPLANATION_CHARS:
        return ""
    allowed = _allowed_numbers(sheet, question)
    if any(n.rstrip(".,") not in {a.rstrip(".,") for a in allowed} for n in _NUMBER.findall(text)):
        return ""
    return text


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def ask(sheet: dict[str, Any], question: str, *, owner_id: str, client: Any | None, ledger: AiLedger, pricing: Pricing,
        limits: Limits) -> HelpAnswer:
    question = re.sub(r"\s+", " ", question or "").strip()[:MAX_QUESTION_CHARS]
    if client is None:
        return HelpAnswer("unavailable", "", "", MESSAGES["unavailable"])
    prompt = json.dumps({"fact_sheet": sheet, "owner_question": question or "What do I do next?"}, ensure_ascii=False)
    schema = _schema()
    estimated_input = (len(SYSTEM) + len(prompt) + len(json.dumps(schema))) // 3 + 300
    if estimated_input > MAX_INPUT_TOKENS:
        return HelpAnswer("too_large", "", "", MESSAGES["too_large"])
    worst = pricing.cost_micro(estimated_input, MAX_OUTPUT_TOKENS)
    try:
        reservation = ledger.reserve(owner_id, provider="groq", model=MODEL_ID, purpose=PURPOSE, max_cost_micro=worst,
                                     limits=limits, credits=1)
    except BudgetExceeded:
        return HelpAnswer("limit", "", "", MESSAGES["limit"])
    try:
        raw = client.generate_json(SYSTEM, prompt, schema=schema, schema_name="upload_help",
                                   max_completion_tokens=MAX_OUTPUT_TOKENS)
    except GroqError as error:
        charge = worst if error.code in _UNKNOWN_COST else 0
        ledger.fail(reservation, error_code=error.code, charge_micro=charge)
        state = "rejected" if charge == 0 else "no_reply"
        return HelpAnswer(state, "", "", MESSAGES[state])
    except Exception:
        ledger.fail(reservation, error_code="interrupted", charge_micro=worst)
        return HelpAnswer("no_reply", "", "", MESSAGES["no_reply"])
    usage = getattr(client, "usage", None)
    if isinstance(usage, dict) and _whole(usage.get("prompt_tokens")) and _whole(usage.get("completion_tokens")):
        ledger.settle(reservation, input_tokens=usage["prompt_tokens"], output_tokens=usage["completion_tokens"],
                      tokens_reported=True, cost_micro=pricing.cost_micro(usage["prompt_tokens"], usage["completion_tokens"]))
    else:
        ledger.settle(reservation, input_tokens=estimated_input, output_tokens=MAX_OUTPUT_TOKENS, tokens_reported=False,
                      cost_micro=worst)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = None
    if not isinstance(raw, dict) or raw.get("next_step") not in NEXT_STEPS:
        return HelpAnswer("no_reply", "", "", MESSAGES["no_reply"])
    explanation = clean_explanation(raw.get("explanation"), sheet, question) or FALLBACK
    return HelpAnswer("answered", explanation, raw["next_step"], "")
