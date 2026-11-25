"""AI column suggestion (spec section 5). One metered request per call, no retry. The prompt is built only from
``column_profile.profile`` output, so no text cell of the file is ever sent. The reply is only a suggestion: the
reader's checks run on it and the owner confirms it.

Nothing here logs the profile, the prompt or the reply. The ledger row holds ids, token counts and amounts only."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from gambit.insights.ledger import AiLedger, BudgetExceeded, Limits, Pricing
from gambit.research.groq import MODEL_ID as SMALL_MODEL_ID, GroqError
from gambit.sales_import.contracts import Field

PURPOSE = "sales_column_suggestion"
# 2026-10-17 (owner): the larger Groq model for columns; same key and code. It costs about twice the default model per
# token, so the budget is reserved and charged at twice the configured price (never understated).
MODEL_ID = "openai/gpt-oss-120b"
PRICE_FACTOR = 2
MAX_INPUT_TOKENS = 12_000
MAX_OUTPUT_TOKENS = 3_000
# These errors can arrive after the provider did the work, so their cost is unknown, not nil (as in metering.py).
_UNKNOWN_COST = frozenset({"timeout", "network", "malformed", "truncated"})

FIELD_MEANINGS = {
    "sale_date": "the date of each sale (detail files)",
    "period_start": "first day of the period a summary row covers",
    "period_end": "last day of the period a summary row covers",
    "amount": "what the customer paid for the goods: net sales after discounts, before tax and tips",
    "gross_amount": "sales before discounts",
    "discount": "discount taken off the sale",
    "tax": "sales tax",
    "tip": "tip or gratuity",
    "refund": "a yes/no marker that the row is a refund",
    "refund_amount": "how much of the sale was given back (money, not yes/no)",
    "status": "a status such as paid, void or refunded",
    "quantity": "number of units",
    "unit_price": "price of one unit",
    "item": "the product or service sold",
    "item_category": "the item's category or group",
    "customer_name": "the customer's name (a person or business)",
    "order_id": "order, receipt or transaction number",
    "channel": "how or where it was sold (dine in, online, payment type)",
    "location": "store or branch",
    "shipping": "shipping the buyer paid on the order (a charge to the buyer), never a shipping cost the seller paid",
    "product_cost": "what the goods on this row cost the seller (product or unit cost for the whole row), never a shipping or card fee",
}
SYSTEM = (
    "You help read a business's sales export. You see only its shape: the heading row's text, the type of each cell in "
    "some rows, sample dates and numbers, and statistics for text columns (never the text itself). Say which row holds "
    "the headings (1-based), which rows to skip (titles, blank rows, footers, total rows; 1-based), which column "
    "(0-based index) is which field, and the date order (MDY, DMY, YMD or unknown). Match columns using the headings "
    "first. Use only these field names, each at most once: "
    + "; ".join(f"{name} = {meaning}" for name, meaning in FIELD_MEANINGS.items())
    + ". Leave out columns that fit no field (emails, phones, addresses, card details, running balances, platform or "
    "card fees, commissions, payouts after fees). Headings may be in any language. Every sales file has an amount: if "
    "there is only a gross or total column for the sale, that column is the amount. Set unsure "
    "to true only if you cannot find the date (or period) and the amount. Never invent a column."
)
FIELDS = [f.value for f in Field]


def _schema() -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False,
            "required": ["header_row", "skip_rows", "columns", "date_order", "unsure"],
            "properties": {
                "header_row": {"type": ["integer", "null"]},
                "skip_rows": {"type": "array", "items": {"type": "integer"}},
                "columns": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["index", "field"],
                    "properties": {"index": {"type": "integer"}, "field": {"type": "string"}}}},
                "date_order": {"type": "string", "enum": ["MDY", "DMY", "YMD", "unknown"]},
                "unsure": {"type": "boolean"}}}


@dataclass(frozen=True, slots=True)
class Suggestion:
    header_row: int | None
    skip_rows: frozenset[int]
    columns: Mapping[int, Field]
    date_order: str | None
    unsure: bool


@dataclass(frozen=True, slots=True)
class Outcome:
    state: str
    suggestion: Suggestion | None
    message: str


MESSAGES = {
    "unavailable": "AI suggestions are not available.",
    "too_large": "This file is too wide to describe to AI safely. Match the columns yourself.",
    "limit": "You've reached today's AI limit. Match the columns yourself.",
    "rejected": "The AI service refused the request. Match the columns yourself.",
    "no_reply": "The AI suggestion didn't arrive. Match the columns yourself.",
    "unsure": "AI couldn't work this file out either. Match the columns yourself.",
    "suggested": "AI suggested how to read this file. Check each column below, then confirm.",
    "suggested_unsure": "AI suggested part of how to read this file, but was not sure. Check each column below "
                        "carefully, then confirm.",
}


CORE_FIELDS = frozenset({Field.SALE_DATE, Field.PERIOD_START, Field.PERIOD_END, Field.AMOUNT, Field.QUANTITY,
                         Field.UNIT_PRICE, Field.ITEM, Field.ITEM_CATEGORY, Field.ORDER_ID, Field.STATUS})
# Words an order or payment status column holds. The ones that take a row out of sales (void, canceled, failed...) are
# the reader's own; a column must hold at least one of those, so a column of only "Shipped" changes nothing.
_STOPS = frozenset({"void", "voided", "canceled", "cancelled", "deleted", "failed", "declined", "refunded", "returned"})
_STATUS_WORDS = _STOPS | frozenset({"paid", "shipped", "completed", "complete", "delivered", "fulfilled", "unfulfilled",
                                    "pending", "processing", "open", "closed", "approved", "success", "successful",
                                    "succeeded", "authorized", "captured", "partially refunded", "in transit", "settled"})


def with_status(suggestion: Suggestion, grid: Any) -> Suggestion:
    """2026-10-17: the same file read twice gave two sales totals because one AI answer left out "Order status" and
    41 canceled orders were counted. A column whose filled cells are (90%+) status words, at least one of them a
    canceled/void/failed/refunded one, is matched to status whenever the answer has none. Values decide, not
    headings, so a US "State" column (OR, FL) is never taken for it."""
    if Field.STATUS in suggestion.columns.values():
        return suggestion
    body = grid.rows[suggestion.header_row or 1:]
    for index in range(max((len(r) for r in body), default=0)):
        if index in suggestion.columns:
            continue
        cells = [r[index].strip().casefold() for r in body if index < len(r) and r[index].strip()]
        if len(cells) >= 3 and sum(c in _STATUS_WORDS for c in cells) >= 0.9 * len(cells) and any(c in _STOPS for c in cells):
            columns = {**suggestion.columns, index: Field.STATUS}
            return Suggestion(suggestion.header_row, suggestion.skip_rows, MappingProxyType(columns),
                              suggestion.date_order, suggestion.unsure)
    return suggestion


def core_of(suggestion: Suggestion) -> Suggestion | None:
    """2026-10-17: the AI's answer cut to the columns a sales reading needs, for when the whole answer fails. Extra money
    columns (gross, discount, tax, tip, refunds) are where a wrong guess sinks it, e.g. a platform fee read as gross; a
    lone gross column is read as the amount. None when this changes nothing or leaves no amount."""
    columns = {i: f for i, f in suggestion.columns.items() if f in CORE_FIELDS}
    if Field.AMOUNT not in columns.values():
        gross = [i for i, f in suggestion.columns.items() if f is Field.GROSS_AMOUNT]
        if len(gross) != 1:
            return None
        columns[gross[0]] = Field.AMOUNT
    if columns == dict(suggestion.columns):
        return None
    return Suggestion(suggestion.header_row, suggestion.skip_rows, MappingProxyType(columns), suggestion.date_order,
                      suggestion.unsure)


def request_body(grid_profile: dict) -> str:
    return json.dumps({"fields": FIELDS, "file": grid_profile}, sort_keys=True, separators=(",", ":"))


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _parse(raw: str, width: int, records: int) -> Suggestion | None:
    """The reply as a suggestion, or None when it is not JSON at all. Anything out of range or unknown is dropped."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    columns: dict[int, Field] = {}
    for entry in _list(data.get("columns")):
        if not isinstance(entry, dict):
            continue
        index, name = entry.get("index"), entry.get("field")
        if _whole(index) and 0 <= index < width and isinstance(name, str) and name in FIELDS and index not in columns:
            columns[index] = Field(name)
    header = data.get("header_row")
    order = data.get("date_order")
    return Suggestion(header if _whole(header) and 1 <= header <= records else None,
                      frozenset(r for r in _list(data.get("skip_rows")) if _whole(r) and 1 <= r <= records),
                      MappingProxyType(columns), order if order in ("MDY", "DMY") else None,
                      data.get("unsure") is True)


def suggest(grid_profile: dict | None, *, owner_id: str, client: Any | None, ledger: AiLedger, pricing: Pricing,
            limits: Limits, fallback: Any | None = None) -> Outcome:
    """``fallback`` (2026-10-17): a client for the small model, asked once only when the large one is over Groq's
    per-minute limit. A refused request costs nothing, so this is not a paid retry."""
    return _suggest(grid_profile, owner_id, client, ledger, pricing, limits, MODEL_ID, PRICE_FACTOR, fallback)


def _suggest(grid_profile: dict | None, owner_id: str, client: Any | None, ledger: AiLedger, pricing: Pricing,
             limits: Limits, model: str, factor: int, fallback: Any | None) -> Outcome:
    if client is None:
        return Outcome("unavailable", None, MESSAGES["unavailable"])
    if grid_profile is None:
        return Outcome("too_large", None, MESSAGES["too_large"])
    scaled = Pricing(pricing.input_micro_per_mtok * factor, pricing.output_micro_per_mtok * factor)
    prompt = request_body(grid_profile)
    schema = _schema()
    # About 3 characters a token, as metering.py; the schema is sent too, so it is counted.
    estimated_input = (len(SYSTEM) + len(prompt) + len(json.dumps(schema))) // 3 + 300
    if estimated_input > MAX_INPUT_TOKENS:
        return Outcome("too_large", None, MESSAGES["too_large"])
    worst = scaled.cost_micro(estimated_input, MAX_OUTPUT_TOKENS)
    try:
        reservation = ledger.reserve(owner_id, provider="groq", model=model, purpose=PURPOSE,
                                     max_cost_micro=worst, limits=limits, credits=0)
    except BudgetExceeded:
        return Outcome("limit", None, MESSAGES["limit"])
    try:
        raw = client.generate_json(SYSTEM, prompt, schema=schema, schema_name="sales_columns",
                                   max_completion_tokens=MAX_OUTPUT_TOKENS)
    except GroqError as error:
        charge = worst if error.code in _UNKNOWN_COST else 0
        ledger.fail(reservation, error_code=error.code, charge_micro=charge)
        if error.code == "quota" and fallback is not None:
            return _suggest(grid_profile, owner_id, fallback, ledger, pricing, limits, SMALL_MODEL_ID, 1, None)
        state = "rejected" if charge == 0 else "no_reply"
        return Outcome(state, None, MESSAGES[state])
    except Exception:
        ledger.fail(reservation, error_code="interrupted", charge_micro=worst)
        return Outcome("no_reply", None, MESSAGES["no_reply"])
    usage = getattr(client, "usage", None)
    parsed = _parse(raw, int(grid_profile["columns"]), int(grid_profile["records"]))
    if parsed is None:
        ledger.fail(reservation, error_code="malformed", charge_micro=worst)
        return Outcome("no_reply", None, MESSAGES["no_reply"])
    if isinstance(usage, dict) and _whole(usage.get("prompt_tokens")) and _whole(usage.get("completion_tokens")):
        ledger.settle(reservation, input_tokens=usage["prompt_tokens"], output_tokens=usage["completion_tokens"],
                      tokens_reported=True, cost_micro=scaled.cost_micro(usage["prompt_tokens"], usage["completion_tokens"]))
    else:  # nothing reported: the conservative estimate, marked as such, never zero
        ledger.settle(reservation, input_tokens=estimated_input, output_tokens=MAX_OUTPUT_TOKENS, tokens_reported=False,
                      cost_micro=worst)
    if not parsed.columns:
        return Outcome("unsure", None, MESSAGES["unsure"])
    # A partly-sure suggestion is still offered: the owner confirms every column and the checks run on the full file.
    return Outcome("suggested", parsed, MESSAGES["suggested_unsure" if parsed.unsure else "suggested"])
