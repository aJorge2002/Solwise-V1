"""The second layer for CRM pipeline and targets files: what the AI may see, and Python's independent cross-check.

Privacy (owner decision 2026-10-13): staff names become [Rep n] / [Owner n]; in a pipeline the deal name and company are [deal] and
[company]; contact email, notes, start date and every column that was not read are [not sent]. Nothing here makes a call."""

from __future__ import annotations

import random
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from gambit.pdf_import.mask import mask_line
from gambit.review.facts import Facts, _finish
from gambit.review.model import Concern

SAMPLE_DEALS = 120


def _cells(grid_rows: Sequence[Sequence[str]], number: int, sent: set[int], replace: dict[int, str]) -> list[str]:
    if not 1 <= number <= len(grid_rows):
        return []
    out = []
    for index, cell in enumerate(grid_rows[number - 1]):
        out.append(replace[index] if index in replace else mask_line(cell.strip())[:80] if index in sent else "[not sent]")
    return out


def pipeline_facts(result: Any, analysis: dict[str, Any], grid_rows: Sequence[Sequence[str]], seed: str, columns: dict[str, int]) -> Facts:
    hidden = {columns[f]: tag for f, tag in (("name", "[deal]"), ("company", "[company]"), ("owner", "[owner]")) if f in columns}
    sent = {i for f, i in columns.items() if f not in ("name", "company", "owner")}
    deals = list(result.deals)
    chosen = deals if len(deals) <= SAMPLE_DEALS else sorted(random.Random(seed).sample(deals, SAMPLE_DEALS), key=lambda d: d.row)
    figures: list[dict[str, Any]] = []
    rows: dict[str, list[str]] = {}
    group_totals = {group: {"count": g["count"], "stated_amount": g["known_amount"]} for group, g in analysis["groups"].items()}
    for d in chosen:
        figures.append({"id": f"S{d.row}", "label": "deal", "category": d.group, "period": d.close.value.isoformat() if d.close.value else d.close.kind,
                        "value": str(d.amount.value) if d.amount.kind == "number" else "unknown", "rows": [d.row]})
        rows[str(d.row)] = _cells(grid_rows, d.row, sent, hidden)
    checks = [{"name": q["code"], "passed": False, "detail": f"{q['label']}: {q['count']}"} for q in analysis["quality"][:12]]
    counts = {"deals": len(deals), "ambiguous_dates_left_unknown": result.ambiguous_dates,
              "group_totals_python_computed_over_all_deals": group_totals}
    sampled = f"all {len(deals)} deals" if len(chosen) == len(deals) else f"a sample of {len(chosen)} of {len(deals)} deals (Python checks every deal)"
    return _finish("sales_pipeline", figures, rows, checks, counts, sampled)


def targets_facts(result: Any, analysis: dict[str, Any], grid_rows: Sequence[Sequence[str]], columns: dict[str, int]) -> Facts:
    figures: list[dict[str, Any]] = []
    rows: dict[str, list[str]] = {}
    sent = {i for f, i in columns.items() if f != "rep"}
    for n, (rep, out) in enumerate(zip(result.reps, analysis["reps"]), 1):
        tag = f"[Rep {n}]"
        for key, label in (("annual_target", "annual target"), ("actual_ytd", "year-to-date actuals"), ("attainment", "attainment"),
                           ("commission_calculated", "commission, rate x actuals"), ("commission_stated", "commission stated")):
            if out[key] is not None:
                figures.append({"id": f"R{n}_{key}", "label": f"{tag} {label}", "category": "rep", "period": "", "value": out[key], "rows": [rep.row]})
        rows[str(rep.row)] = _cells(grid_rows, rep.row, sent, {columns["rep"]: tag})
    team_totals = {key: (value or "unknown") for key, value in analysis["team"]["calculated"].items()}
    checks = [{"name": f["code"], "passed": False, "detail": f["text"][:160]} for f in analysis["flags"][:12]]
    counts = {"reps": len(result.reps), "quarters": len(result.quarters), "team_total_differences": len(analysis["team"]["mismatches"]),
              "team_totals_python_adds_the_reps": team_totals}
    return _finish("sales_targets_and_commission", figures, rows, checks, counts, f"all {len(result.reps)} reps")


# ---------------------------------------------------------------- Python's independent cross-check

def _concern(ref: str, text: str, value: str = "") -> Concern:
    return Concern(ref, "python_crosscheck", text[:200], "python", value)


def pipeline_crosscheck(result: Any, analysis: dict[str, Any]) -> tuple[Concern, ...]:
    from gambit.crm_import.pipeline import stage_group
    found: list[Concern] = []
    again: dict[str, int] = {}
    totals: dict[str, Decimal] = {}
    for d in result.deals:
        group = stage_group(d.stage)
        again[group] = again.get(group, 0) + 1
        if d.amount.kind == "number" and d.amount.value is not None:
            totals[group] = totals.get(group, Decimal(0)) + d.amount.value
    for group, g in analysis["groups"].items():
        if again.get(group, 0) != g["count"]:
            found.append(_concern(f"G_{group}_count", f"{group} deals: {again.get(group, 0)} by one count and {g['count']} by the other.", str(g["count"])))
        if totals.get(group, Decimal(0)) != Decimal(g["known_amount"]):
            found.append(_concern(f"G_{group}_amount", f"{group} amounts add up to {totals.get(group, Decimal(0)):.2f} by one sum and {g['known_amount']} by the other.", g["known_amount"]))
    if sum(g["count"] for g in analysis["groups"].values()) != analysis["deal_count"]:
        found.append(_concern("G_open_count", "The deals in each group do not add up to the number of deals read."))
    return tuple(found)


def targets_crosscheck(result: Any, analysis: dict[str, Any]) -> tuple[Concern, ...]:
    found: list[Concern] = []
    for n, (rep, out) in enumerate(zip(result.reps, analysis["reps"]), 1):
        known = [a.value for a in rep.actuals.values() if a.kind == "number" and a.value is not None]
        total = sum(known, Decimal(0)) if known else None
        if (total is None) != (out["actual_ytd"] is None) or (total is not None and total != Decimal(out["actual_ytd"])):
            found.append(_concern(f"R{n}_actual_ytd", f"Rep {n}: the quarters add up to {total} by one sum and {out['actual_ytd']} by the other.", str(out["actual_ytd"])))
        if rep.rate is not None and total is not None and out["commission_calculated"] is not None:
            again = (rep.rate * total).quantize(Decimal("0.01"))
            if again != Decimal(out["commission_calculated"]):
                found.append(_concern(f"R{n}_commission_calculated", f"Rep {n}: rate x actuals is {again} by one calculation and {out['commission_calculated']} by the other."))
    return tuple(found)


# ---------------------------------------------------------------- cash flow statements

def cashflow_facts(result: Any, analysis: dict[str, Any], grid_rows: Sequence[Sequence[str]], columns: dict[str, int]) -> Facts:
    sent = {i for f, i in columns.items() if f != "company"}
    replace = {columns["company"]: "[company]"} if "company" in columns else {}
    figures: list[dict[str, Any]] = []
    rows: dict[str, list[str]] = {}
    for m in analysis["months"]:
        for key in ("opening", "operating", "investing", "financing", "fx", "other", "closing", "calc_closing", "difference"):
            if m.get(key) is not None:
                refs = m["rows"] if key in ("calc_closing", "difference") else [r.row for r in result.rows if r.period == m["period"] and r.role == key]
                figures.append({"id": f"M{m['period']}_{key}", "label": key.replace("_", " "), "category": "cash", "period": m["period"],
                                "value": m[key], "rows": refs})
        for n in m["rows"]:
            rows.setdefault(str(n), _cells(grid_rows, n, sent, replace))
    checks = [{"name": f["code"], "passed": False, "detail": f["text"][:160]} for f in analysis["flags"][:12]]
    counts = {"months": len(analysis["months"]), "rows_read": len(result.rows), "notes": list(analysis["notes"])[:6]}
    return _finish("cash_flow_statement", figures, rows, checks, counts, f"all {len(result.rows)} rows")


def cashflow_crosscheck(result: Any, analysis: dict[str, Any]) -> tuple[Concern, ...]:
    """Python again, by a different route: add each month's usable rows straight from the read rows and compare with the report."""
    found: list[Concern] = []
    for m in analysis["months"]:
        if m["status"] not in ("balanced", "difference"):
            continue
        rows = {}
        for r in result.rows:
            if r.period == m["period"] and r.amount.kind == "number" and r.amount.value is not None:
                rows.setdefault((r.role, " ".join(r.account.casefold().split())), r.amount.value * (r.scale or 1))
        pick = lambda role: sum((v for (ro, _), v in rows.items() if ro == role), Decimal(0))
        again = pick("closing") - pick("opening") - sum((pick(role) for role in ("operating", "investing", "financing", "fx", "other")), Decimal(0))
        if again != Decimal(m["difference"]):
            found.append(_concern(f"M{m['period']}_difference", f"{m['period']}: closing less opening less movements is {again} by one sum and {m['difference']} by the other.", m["difference"]))
    return tuple(found)


# ---------------------------------------------------------------- stock reports

SAMPLE_STOCK_LINES = 120


def stock_facts(result: Any, analysis: dict[str, Any], grid_rows: Sequence[Sequence[str]], seed: str, columns: dict[str, int]) -> Facts:
    """What the AI may see of a stock report: SKUs, descriptions, bins, quantities, costs, reorder points and count dates of the recognised
    columns. Notes, title rows and every column that was not read are never sent ([not sent])."""
    sent = set(columns.values())
    lines = list(result.lines)
    chosen = lines if len(lines) <= SAMPLE_STOCK_LINES else sorted(random.Random(seed).sample(lines, SAMPLE_STOCK_LINES), key=lambda l: l.row)
    figures: list[dict[str, Any]] = []
    rows: dict[str, list[str]] = {}
    counted = {x["row"] for x in analysis["value"]["left_out"]}
    for line in chosen:
        if line.row not in counted and line.on_hand.value is not None and line.cost.value is not None:
            figures.append({"id": f"S{line.row}_value", "label": "line value, quantity on hand times unit cost", "category": "stock", "period": "",
                            "value": str(line.on_hand.value * line.cost.value), "rows": [line.row]})
        rows[str(line.row)] = _cells(grid_rows, line.row, sent, {})
    checks = [{"name": f["code"], "passed": False, "detail": f["text"][:160]} for f in analysis["flags"][:12]]
    counts = {"lines_read": analysis["lines_read"], "stock_value_python_computed_over_all_lines": analysis["value"]["total"],
              "lines_in_the_stock_value": analysis["value"]["lines_counted"], "lines_left_out_of_the_stock_value": len(analysis["value"]["left_out"]),
              "at_or_below_reorder": len(analysis["below_reorder"]), "allocated_more_than_on_hand": len(analysis["over_allocated"]),
              "negative_quantities": len(analysis["negative"]), "unknown_figures": analysis["unknown"]}
    sampled = f"all {len(lines)} lines" if len(chosen) == len(lines) else f"a sample of {len(chosen)} of {len(lines)} lines (Python checks every line)"
    return _finish("stock_report", figures, rows, checks, counts, sampled)


def stock_crosscheck(result: Any, analysis: dict[str, Any]) -> tuple[Concern, ...]:
    """Python again, by a different route: value every line that was not listed as left out, straight from the read lines, and test each
    exclusion against its own reason."""
    found: list[Concern] = []
    left = {x["row"]: x["reason"] for x in analysis["value"]["left_out"]}
    total, counted = Decimal(0), 0
    for line in result.lines:
        qty, cost = line.on_hand.value, line.cost.value
        reason = left.get(line.row)
        if reason is None:
            if qty is None or cost is None or qty < 0:
                found.append(_concern(f"L{line.row}_counted", f"Row {line.row} is in the stock value but has no usable non-negative quantity and cost."))
            else:
                total += qty * cost
                counted += 1
        elif reason == "negative" and not (qty is not None and qty < 0):
            found.append(_concern(f"L{line.row}_negative", f"Row {line.row} is called negative but its quantity is {qty}."))
        elif reason == "no_quantity" and qty is not None:
            found.append(_concern(f"L{line.row}_no_quantity", f"Row {line.row} is called quantity-less but states {qty}."))
        elif reason == "no_cost" and cost is not None:
            found.append(_concern(f"L{line.row}_no_cost", f"Row {line.row} is called cost-less but states {cost}."))
    if f"{total:.2f}" != analysis["value"]["total"]:
        found.append(_concern("T_stock_value", f"The lines add up to {total:.2f} by one sum and {analysis['value']['total']} by the other.", analysis["value"]["total"]))
    if counted != analysis["value"]["lines_counted"]:
        found.append(_concern("T_lines_counted", f"{counted} lines are valued by one count and {analysis['value']['lines_counted']} by the other."))
    return tuple(found)


# ---------------------------------------------------------------- receivables and payables aging (2026-10-19)

SAMPLE_AGING_ROWS = 120


def aging_facts(result: Any, analysis: dict[str, Any], grid_rows: Sequence[Sequence[str]], seed: str) -> Facts:
    """What the AI may see of an aging report: each sampled row's recognised cells with the customer or supplier name replaced by
    [Customer n] / [Supplier n]; columns that were not read are [not sent]; the report's title rows are never sent."""
    from gambit.crm_import.aging import _layout   # the same header the reader used
    layout = _layout([list(r) for r in grid_rows])
    columns = dict(layout.columns) if layout else {}
    sent = set(columns.values()) | {b.column for b in (layout.buckets if layout else [])}
    if layout and layout.row_total is not None:
        sent.add(layout.row_total)
    party_col = columns.get("party")
    tag = "Customer" if analysis["direction"] == "receivables" else "Supplier"
    tags: dict[str, str] = {}
    items = list(result.items)
    chosen = items if len(items) <= SAMPLE_AGING_ROWS else sorted(random.Random(seed).sample(items, SAMPLE_AGING_ROWS), key=lambda i: i.row)
    figures: list[dict[str, Any]] = []
    rows: dict[str, list[str]] = {}
    excluded = {x["row"] for x in analysis["excluded"]}
    for item in chosen:
        name = tags.setdefault(" ".join(item.party.casefold().split()), f"[{tag} {len(tags) + 1}]")
        if item.row not in excluded and item.balance.kind == "number":
            figures.append({"id": f"A{item.row}_balance", "label": f"{name} open balance", "category": tag.casefold(), "period": analysis["as_of"] or "",
                            "value": str(item.balance.value), "rows": [item.row]})
        rows[str(item.row)] = _cells(grid_rows, item.row, sent, {party_col: name} if party_col is not None else {})
    checks = [{"name": f["code"], "passed": False, "detail": f["text"][:160]} for f in analysis["flags"][:12]]
    counts = {"rows_read": analysis["items_read"], "rows_counted": analysis["items_counted"],
              "owed_python_computed_over_all_rows": analysis["outstanding"], "credits": analysis["credits"],
              "past_due": analysis["overdue"]["amount"] or "not shown by the file", "past_due_basis": analysis["overdue"]["basis"] or "none",
              "report_date": analysis["as_of"] or "not stated", "total_row": analysis["total_row"]["status"]}
    sampled = f"all {len(items)} rows" if len(chosen) == len(items) else f"a sample of {len(chosen)} of {len(items)} rows (Python checks every row)"
    return _finish("receivables_aging" if analysis["direction"] == "receivables" else "payables_aging", figures, rows, checks, counts, sampled)


def aging_crosscheck(result: Any, analysis: dict[str, Any]) -> tuple[Concern, ...]:
    """Python again, by a different route: every row not listed as left out, added straight from the read rows; credits apart."""
    found: list[Concern] = []
    left = {x["row"] for x in analysis["excluded"]}
    if analysis["excluded_count"] > len(analysis["excluded"]):
        return ()   # the list is capped for display; a partial list cannot be re-added fairly
    owed, credits = Decimal(0), Decimal(0)
    for item in result.items:
        if item.row in left:
            continue
        if item.balance.kind != "number":
            found.append(_concern(f"A{item.row}_balance", f"Row {item.row} is counted but has no usable balance."))
            continue
        if item.balance.value > 0:
            owed += item.balance.value
        else:
            credits += item.balance.value
    if f"{owed:.2f}" != analysis["outstanding"]:
        found.append(_concern("T_outstanding", f"The open balances add up to {owed:.2f} by one sum and {analysis['outstanding']} by the other.", analysis["outstanding"]))
    if f"{credits:.2f}" != analysis["credits"]:
        found.append(_concern("T_credits", f"The credits add up to {credits:.2f} by one sum and {analysis['credits']} by the other.", analysis["credits"]))
    return tuple(found)
