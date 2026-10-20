"""Layer 1b: a second, independent Python calculation of each headline figure, compared with the first. It reads the result's own
rows by a different route (the engine-input CSV, the sale lines, the section totals), so a bug in one path shows as a
disagreement. A disagreement is a concern exactly like an AI one: it blocks saving until the owner decides."""

from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation
from typing import Any

from gambit.review.model import Concern


def _concern(ref: str, explanation: str, value: str = "") -> Concern:
    return Concern(ref, "python_crosscheck", explanation[:200], "python", value)


def _dec(text: Any) -> Decimal | None:
    try:
        return Decimal(str(text).strip())
    except (InvalidOperation, ValueError):
        return None


def pl_crosscheck(result: Any) -> tuple[Concern, ...]:
    if result.canonical_csv is None:
        return ()
    try:
        by_period = {p.period_id: (p.start.isoformat(), p.end.isoformat()) for p in result.periods}
        first: dict[tuple[str, str, str], Decimal] = {}
        for r in result.records:
            if r.line_role == "detail" and r.amount != "" and (amount := _dec(r.amount)) is not None and r.period_id in by_period:
                key = (*by_period[r.period_id], "all detail lines")
                first[key] = first.get(key, Decimal(0)) + amount
        second: dict[tuple[str, str, str], Decimal] = {}
        for row in csv.DictReader(io.StringIO(result.canonical_csv.decode("utf-8-sig"))):
            if (row.get("line_role") or "detail") == "detail" and (row.get("amount") or "").strip():
                if (amount := _dec(row["amount"])) is not None:
                    key = (row["period_start"], row["period_end"], "all detail lines")
                    second[key] = second.get(key, Decimal(0)) + amount
        return tuple(_concern(f"{key[0]}..{key[1]} {key[2]}", f"The sum of the {key[2]} for {key[0]} to {key[1]} is "
                              f"{first.get(key, Decimal(0))} by one calculation and {second.get(key, Decimal(0))} by the other.",
                              str(first.get(key, Decimal(0))))
                     for key in sorted(set(first) | set(second)) if first.get(key, Decimal(0)) != second.get(key, Decimal(0)))
    except Exception:  # an unreadable cross-check must not pass silently
        return (_concern("python", "The independent check of this file could not be completed."),)


def sales_crosscheck(result: Any) -> tuple[Concern, ...]:
    if not result.lines:
        return ()
    found: list[Concern] = []
    total = sum((line.amount for line in result.lines), Decimal(0))
    if total != result.counts.net_sales:
        found.append(_concern("T1", f"The net sales add up to {total} from the lines but {result.counts.net_sales} in the summary.", str(total)))
    source_count = (len(result.accepted_source_rows) if result.layout == "shopify_orders" and result.evidence.get("orders")
                    else len({line.source_row for line in result.lines}))
    if source_count != result.counts.rows_read:
        found.append(_concern("T2", f"{source_count} rows were kept but the summary says "
                              f"{result.counts.rows_read} rows were read.", str(source_count)))
    dates = [d for line in result.lines for d in (line.sale_date, line.period_start, line.period_end) if d is not None]
    if dates and (min(dates) != result.counts.date_from or max(dates) != result.counts.date_to):
        found.append(_concern("T1", f"The dates in the lines run {min(dates)} to {max(dates)} but the summary says "
                              f"{result.counts.date_from} to {result.counts.date_to}."))
    return tuple(found)


def balance_crosscheck(view: dict[str, Any]) -> tuple[Concern, ...]:
    found: list[Concern] = []
    for index, date in enumerate(view["dates"]):
        sections = {k: _dec(v) for k, v in date["sections"].items()}
        metrics = {k: _dec(m["value"]) if m["status"] == "ok" else None for k, m in date["metrics"].items()}
        assets = [sections.get("current_asset"), sections.get("non_current_asset")]
        if None not in assets and metrics.get("total_assets") is not None and sum(assets) != metrics["total_assets"]:
            found.append(_concern(f"B{index}_total_assets", f"At {date['as_at']} the asset sections add up to {sum(assets)} but total "
                                  f"assets is {metrics['total_assets']}.", str(metrics["total_assets"])))
        parts = [sections.get(k) for k in ("current_liability", "non_current_liability", "equity")]
        tolerance = _dec(view.get("rounding_tolerance")) or 0   # the declared rounding the report says it used
        if None not in parts and None not in assets and date["balance_check"] == "balanced" and abs(sum(assets) - sum(parts)) > tolerance:
            found.append(_concern(f"B{index}_total_assets", f"At {date['as_at']} the sheet is called balanced but assets "
                                  f"{sum(assets)} and liabilities plus equity {sum(parts)} differ."))
    return tuple(found)


def batch_crosscheck(items: list[tuple[str, str, str]]) -> dict[str, tuple[Concern, ...]]:
    """items: (upload_id, file name, sha256). The same file twice in one batch is flagged on the later one."""
    seen: dict[str, str] = {}
    out: dict[str, tuple[Concern, ...]] = {}
    for upload_id, name, sha in items:
        if sha in seen:
            out[upload_id] = (_concern("batch", f"This file has exactly the same contents as {seen[sha]} in this upload, so its figures "
                                       "would be counted twice."),)
        else:
            seen[sha] = name
    return out
