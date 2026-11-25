"""What each analysis area can honestly say with the files the owner has (2026-10-18). Pure.

A file kind being present is not enough: a profit and loss does not show whether marketing worked, a few months of sales are
not a forecast, observed price changes are not proof that price caused a sales change, and repeat purchases need a stated
window. Each area gets one status from the actual data, a one-line reason and the next step that would improve it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

AVAILABLE, LIMITED, NEEDS_SALES, NEEDS_PL, NEEDS_ATTRIBUTION, SHORT_HISTORY, NEEDS_REVIEW = (
    "Available", "Limited data", "Needs sales data", "Needs a profit and loss", "Needs marketing attribution",
    "Insufficient history", "Needs review")
MARKETING_WORDS = ("marketing", "advertis", "promotion", "ads")
MIN_RETENTION_MONTHS = 3
MIN_SEASON_MONTHS = 12


@dataclass(frozen=True, slots=True)
class Availability:
    key: str
    title: str
    status: str
    tone: str          # "good" | "limited" | "missing"
    reason: str
    next_step: str


def _tone(status: str) -> str:
    return "good" if status == AVAILABLE else "limited" if status in (LIMITED, NEEDS_ATTRIBUTION, SHORT_HISTORY, NEEDS_REVIEW) else "missing"


def _months(lines: Sequence[Any]) -> int:
    return len({(l.sale_date.year, l.sale_date.month) for l in lines if getattr(l, "sale_date", None)})


def areas_availability(*, report: dict[str, Any] | None, lines: Sequence[Any], upload: Any | None) -> list[Availability]:
    pl_ok = bool(report and report.get("metrics") and report.get("result_status") != "blocked")
    periods = [p for p in (report or {}).get("reporting_periods") or [] if p.get("status") == "analyzed"] if pl_ok else []
    sales = list(lines) if upload is not None else []
    months = _months(sales)
    named = [l for l in sales if getattr(l, "customer_name", None) or getattr(l, "customer_code", None)]
    has_qty = bool(sales) and all(getattr(l, "quantity", None) is not None for l in sales if not getattr(l, "refund", False))
    marketing_line = pl_ok and any(any(w in str(m.get("subject") or "").lower() for w in MARKETING_WORDS)
                                   for m in report.get("metrics") or [] if str(m.get("id", "")).startswith("expense_category_total"))
    out: list[Availability] = []

    def add(key: str, title: str, status: str, reason: str, next_step: str) -> None:
        out.append(Availability(key, title, status, _tone(status), reason, next_step))

    # Revenue
    if pl_ok and len(periods) >= 2:
        add("revenue", "Revenue", AVAILABLE, "Net revenue for each period in your profit and loss, and how it changed.", "")
    elif pl_ok or sales:
        add("revenue", "Revenue", LIMITED, "One period only, so changes over time cannot be shown." if pl_ok and not sales
            else "Sales totals from your sales file; profit needs a profit and loss.",
            "Upload a profit and loss with two or more periods." if pl_ok else "Upload a profit and loss.")
    else:
        add("revenue", "Revenue", NEEDS_PL, "Revenue comes from a profit and loss or a sales export.", "Upload a profit and loss.")
    # Marketing: spend can be shown, results cannot without attribution
    if not pl_ok:
        add("marketing", "Marketing", NEEDS_PL, "Marketing spend comes from your profit and loss.", "Upload a profit and loss.")
    elif not marketing_line:
        add("marketing", "Marketing", LIMITED, "Your profit and loss has no line named as marketing or advertising.",
            "Check how your account names were grouped.")
    else:
        add("marketing", "Marketing", NEEDS_ATTRIBUTION, "Shows what you spent and its share of revenue. Whether it brought sales "
            "needs data that links sales to campaigns.", "Add campaign or channel data when Solwise can read it.")
    # Operational efficiency
    if pl_ok:
        add("efficiency", "Operational efficiency", AVAILABLE, "Margins and where costs went, from your profit and loss.", "")
    else:
        add("efficiency", "Operational efficiency", NEEDS_PL, "Costs and margins come from a profit and loss.", "Upload a profit and loss.")
    # Customer retention: needs named customers and a window
    if not sales:
        add("retention", "Customer retention", NEEDS_SALES, "Repeat buyers come from a sales export with customer names or codes.",
            "Upload a sales export.")
    elif not named:
        add("retention", "Customer retention", LIMITED, "Your sales file has no customer names or codes.",
            "Export your sales with a customer column.")
    elif months < MIN_RETENTION_MONTHS:
        add("retention", "Customer retention", SHORT_HISTORY, f"{months} month{'s' if months != 1 else ''} of sales; at least "
            f"{MIN_RETENTION_MONTHS} are needed to see who comes back.", "Upload a longer sales export.")
    else:
        add("retention", "Customer retention", AVAILABLE, f"A repeat buyer is a customer who bought on two or more different days "
            f"between {upload.date_from} and {upload.date_to}, matched on the name or code in the file.", "")
    # Busy times: history, not a forecast
    if not sales:
        add("demand", "Busy times", NEEDS_SALES, "Busy and quiet times come from dated sales.", "Upload a sales export.")
    elif months < MIN_RETENTION_MONTHS:
        add("demand", "Busy times", SHORT_HISTORY, f"{months} month{'s' if months != 1 else ''} of sales is too short to see a pattern.",
            "Upload a longer sales export.")
    elif months < MIN_SEASON_MONTHS:
        add("demand", "Busy times", LIMITED, f"Past patterns over {months} months. This is history, not a forecast, and a full year "
            "is needed to see seasons.", "Upload twelve months or more of sales.")
    else:
        add("demand", "Busy times", AVAILABLE, "Past busy and quiet times across a year or more. This is history, not a forecast.", "")
    # Pricing: observed, never causal
    if not sales:
        add("pricing", "Pricing", NEEDS_SALES if not pl_ok else LIMITED,
            "Prices come from sales with quantities." if not pl_ok else "Your profit and loss shows margins, not prices.",
            "Upload a sales export with quantities.")
    elif not has_qty:
        add("pricing", "Pricing", LIMITED, "Some sale lines have no quantity, so a price per item cannot be worked out.",
            "Export your sales with a quantity column.")
    else:
        add("pricing", "Pricing", LIMITED, "Shows prices and sales before and after a change. It cannot prove the price caused the "
            "change: season, stock and promotions also move sales.", "")
    order = ("revenue", "marketing", "retention", "efficiency", "demand", "pricing")
    return sorted(out, key=lambda a: order.index(a.key))
