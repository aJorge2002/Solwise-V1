"""AI reading of a PDF's extracted, masked text (design D-P2, approved 2026-10-13). One metered request per click, no retry, two
credits. The model only proposes rows; ``verify`` decides which survive. Nothing here logs the text, the prompt or the reply."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from gambit.insights.ledger import AiLedger, BudgetExceeded, Limits, Pricing
from gambit.pdf_import.extract import PdfText
from gambit.research.groq import MODEL_ID, GroqError

PURPOSE = "pdf_read"
CREDITS = 2
MAX_INPUT_TOKENS = 24_000
MAX_OUTPUT_TOKENS = 8_000
KINDS = ("profit_and_loss", "balance_sheet", "other")
_UNKNOWN_COST = frozenset({"timeout", "network", "malformed", "truncated"})

SYSTEM = (
    "You read the text of ONE financial statement that was extracted from a PDF. Each line starts with its place, like "
    "p1:l4 (page 1, line 4). First say what the document is: profit_and_loss, balance_sheet or other. Then list rows. For "
    "every figure give: label (copied exactly as printed on that line), period_or_date (the column heading the figure sits "
    "under, copied exactly as printed, for example FY2024 or 30 Sep 2026), amount_text (copied exactly as printed, with its "
    "commas, brackets, signs and currency symbol), page and line (from the place at the start of that line). For a balance "
    "sheet also list its section headings (such as ASSETS, Current Assets, LIABILITIES, EQUITY) as rows with an empty "
    "amount_text and an empty period_or_date, and include every total line. Never add, compute, convert, round or guess a "
    "number. Leave out notes, addresses and anything that is not a line of the statement. If a figure is unclear, leave it out."
)
MESSAGES = {
    "unavailable": "AI reading is switched off on this server, so this PDF cannot be read. Export a CSV or Excel file instead.",
    "limit": "You have used today's AI allowance (shared with report questions and explanations). Try again later, or upload a CSV or Excel file.",
    "no_reply": "The AI did not return a usable answer. Nothing was saved. You can try once more or upload a CSV or Excel file.",
    "rejected": "The AI could not be used right now. Nothing was saved. Upload a CSV or Excel file instead.",
    "too_large": "This PDF has too much text to read at once. Upload only the pages with the statement.",
    "wrong_kind": "This PDF does not look like a profit and loss or a balance sheet. Solwise reads those two from PDFs.",
}


@dataclass(frozen=True, slots=True)
class ReadOutcome:
    state: str  # "read" or a key of MESSAGES
    kind: str  # "profit_and_loss" | "balance_sheet" | ""
    rows: list[Any]  # raw, unverified
    message: str


def _schema() -> dict[str, Any]:
    row = {"type": "object", "additionalProperties": False,
           "required": ["label", "period_or_date", "amount_text", "page", "line"],
           "properties": {"label": {"type": "string"}, "period_or_date": {"type": "string"}, "amount_text": {"type": "string"},
                          "page": {"type": "integer"}, "line": {"type": "integer"}}}
    return {"type": "object", "additionalProperties": False, "required": ["document_kind", "rows"],
            "properties": {"document_kind": {"type": "string", "enum": list(KINDS)}, "rows": {"type": "array", "items": row}}}


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def read(text: PdfText, *, owner_id: str, client: Any | None, ledger: AiLedger, pricing: Pricing, limits: Limits) -> ReadOutcome:
    def stop(state: str) -> ReadOutcome:
        return ReadOutcome(state, "", [], MESSAGES[state])

    if client is None:
        return stop("unavailable")
    prompt = text.numbered()
    schema = _schema()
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
        raw = client.generate_json(SYSTEM, prompt, schema=schema, schema_name="pdf_rows", max_completion_tokens=MAX_OUTPUT_TOKENS)
    except GroqError as error:
        charge = worst if error.code in _UNKNOWN_COST else 0
        ledger.fail(reservation, error_code=error.code, charge_micro=charge)
        return stop("rejected" if charge == 0 else "no_reply")
    except Exception:
        ledger.fail(reservation, error_code="interrupted", charge_micro=worst)
        return stop("no_reply")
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
    if not isinstance(raw, dict) or raw.get("document_kind") not in KINDS or not isinstance(raw.get("rows"), list):
        return stop("no_reply")
    if raw["document_kind"] == "other":
        return stop("wrong_kind")
    return ReadOutcome("read", raw["document_kind"], raw["rows"], "")
