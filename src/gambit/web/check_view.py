"""What the "Check your data" page shows (M5.2): a pure function from a held upload and the importer's result.

No Flask, no I/O. It never decides anything about the file: it puts the importer's own findings (layout, periods,
how each line was read, issues, questions) into plain words, and lists what still stops the analysis.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from gambit.books.contracts import Severity
from gambit.books_import.contracts import DISPLAY_NAMES, IGNORE, OVERRIDE_VALUES, ImportResult, ImportStatus, cell_ref, column_letter
from gambit.books_import.grid import Grid
from gambit.books_import.values import parse_amount_cell
from gambit.insights.patterns import money_text
from gambit.web.held_uploads import HeldUpload

PREVIEW_ROWS = 12
PREVIEW_CELL_CHARS = 40
UNANSWERABLE_FIELDS = frozenset({"unit_scale", "currency"})  # chosen by the owner / fixed by Solwise: never a question here
UNIT_WORDS = {1: "exact amounts", 1_000: "thousands", 1_000_000: "millions"}
UNIT_LABELS = {1: "Exact amounts", 1_000: "Thousands", 1_000_000: "Millions"}

LAYOUT_WORDS = {
    "gambit_long": "Solwise's own format",
    "long_variant": "one row per line, with a period, an account and an amount",
    "accounts_by_period": "accounts in rows, periods in columns (a typical QuickBooks or Xero export)",
    "periods_by_category": "periods in rows, categories in columns",
}
ROLE_WORDS = {
    "label": "Label", "account_code": "Account code", "total": "Total (left out)", "ignored": "Ignored",
    "category": "Category", "measure": "Stated total", "canonical": "",  # canonical: the header as written
    "period": "",  # period: the period's own label
    # one-row-per-line layouts: what each recognised heading means
    "period_start": "Period start", "period_end": "Period end", "account": "Account", "subcategory": "Subcategory",
    "amount": "Amount", "currency": "Currency", "unit_scale": "Units", "line_role": "Line role",
    "accounting_basis": "Accounting basis", "source_id": "Line id",
}
BASIS_WORDS = {
    "label": "matched by its name", "section": "under its section heading", "column_header": "named by its column heading",
    "category_column": "its category column says so", "override": "you chose", "total_as_line": "a total used as a line",
    "inferred_from_total": "it is listed with these and they add up exactly to the total below them",
    "duplicate_row": "an exact copy of the row above, counted once",
    "payroll_with_cogs": "your file lists cost of goods sold separately",
    "inferred_from_results": "the result above minus these lines gives the result below exactly",
    "zero_from_net_profit": "none in your file; your net profit shows there are none",
    "total_label": "named as a total", "declared_zero": "you said this is zero",
    "stated_total": "a stated total, checked against its lines",
}
GROUP_ORDER = tuple(key for key in DISPLAY_NAMES if key != IGNORE)

MSG_UNITS = "Choose how the amounts are written."
MSG_QUESTIONS = "Answer the questions marked required."
MSG_MUST_FIX = "Fix the problems marked Must fix."
MSG_CANNOT_ASK = ("This file needs information Solwise cannot ask for here. Adjust the file to remove the ambiguity "
                  "and upload it again.")


def askable(result: ImportResult) -> dict[str, Any]:
    return {q.id: q for q in result.clarifications if q.answer_field not in UNANSWERABLE_FIELDS}


def declared_units(result: ImportResult) -> int | None:
    """Units the FILE states (never the owner's option)."""
    value = result.unit_scale.value
    if value is None or result.unit_scale.source in ("option", "none"):
        return None
    return int(value)


def _cut(text: str) -> str:
    text = text or ""
    return text if len(text) <= PREVIEW_CELL_CHARS else text[: PREVIEW_CELL_CHARS - 1] + "…"


def _rows_text(rows: Iterable[int]) -> str:
    rows = list(rows)
    if not rows:
        return ""
    return ("row " if len(rows) == 1 else "rows ") + ", ".join(str(r) for r in rows[:8]) + ("…" if len(rows) > 8 else "")


def _example(result: ImportResult, grid: Grid | None, currency: str = "USD") -> dict[str, Any] | None:
    """A real amount cell from the file, to show what each unit choice would mean."""
    candidates: list[tuple[str, str]] = []
    for record in result.records:
        if record.value_state == "present" and record.source is not None:
            candidates.append((record.source.ref, record.source.text))
            break
    if not candidates and grid is not None:
        period_columns = [c.index for c in result.columns if c.role == "period"]
        for decision in result.mapping:
            if decision.status != "mapped" or not decision.rows:
                continue
            row = decision.rows[0]
            for column in period_columns:
                if 0 < row <= len(grid.rows) and 0 < column <= len(grid.rows[row - 1]):
                    text = grid.rows[row - 1][column - 1]
                    if text and text.strip():
                        candidates.append((cell_ref(row, column), text))
                        break
            if candidates:
                break
    if not candidates:
        return None
    ref, text = candidates[0]
    parsed = parse_amount_cell(text)
    dollars = None
    if parsed.kind == "number" and parsed.value is not None:
        dollars = {scale: money_text(Decimal(parsed.value) * scale, currency) for scale in UNIT_WORDS}
    return {"ref": ref, "text": text.strip(), "dollars": dollars}


def _preview(result: ImportResult, grid: Grid | None) -> dict[str, Any]:
    if grid is None:
        return {"columns": [], "rows": []}
    rows = grid.rows[:PREVIEW_ROWS]
    width = max((len(r) for r in rows), default=0)
    roles: dict[int, str] = {}
    for column in result.columns:
        if column.role == "period":
            label = next((p.label for p in result.periods if p.period_id == column.period_id), column.header)
            roles[column.index] = label
        elif column.role == "canonical":
            roles[column.index] = column.header
        else:
            roles[column.index] = ROLE_WORDS.get(column.role, "")  # never a raw code
    columns = [{"letter": column_letter(i), "role": roles.get(i, "")} for i in range(1, width + 1)]
    return {"columns": columns,
            "rows": [{"number": n, "cells": [_cut(c) for c in r] + [""] * (width - len(r))} for n, r in enumerate(rows, 1)]}


def _lines(result: ImportResult) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {key: [] for key in GROUP_ORDER}
    left_out: list[dict[str, Any]] = []
    open_lines: list[dict[str, Any]] = []
    for decision in result.mapping:
        item = {"key": decision.key, "label": decision.label, "rows": _rows_text(decision.rows),
                "basis": BASIS_WORDS.get(decision.basis, "read by the importer"),
                "target": decision.target if decision.status == "mapped" else (IGNORE if decision.status == "ignored" else "")}
        if decision.status == "ignored":
            left_out.append({**item, "reason": "left out, as you chose" if decision.basis == "override" else "left out"})
        elif decision.status == "mapped" and decision.target in groups:
            groups[decision.target].append(item)
        else:
            open_lines.append(item)
    for excluded in result.excluded:
        left_out.append({"key": None, "label": excluded.label, "rows": excluded.ref or "", "basis": "", "target": None,
                         "reason": excluded.reason})
    return {
        "groups": [{"category": key, "display": DISPLAY_NAMES[key], "items": items} for key, items in groups.items() if items],
        "open": open_lines, "left_out": left_out,
        "choices": [{"value": value, "label": DISPLAY_NAMES[value]} for value in OVERRIDE_VALUES],
    }


_CELL_PREFIX = re.compile(r"^(?:Cell|Cells|Row) [A-Z]*\d+(?:[-:][A-Z]*\d+)?: ")


def _problems(result: ImportResult, engine_issues: Iterable[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Problems in three tiers (Must fix blocks the analysis; Worth knowing and Notes do not), one entry per cause:
    the same message for twelve months or thirteen cells is shown once, with the cells and periods it covers."""
    period_names = {p.period_id: p.label for p in result.periods}
    tiers: dict[str, dict[str, dict[str, Any]]] = {"must_fix": {}, "worth_knowing": {}, "notes": {}}

    def add(tier: str, message: str, ref: str | None, period_id: str | None) -> None:
        message = _CELL_PREFIX.sub("", message)
        message = message[:1].upper() + message[1:]
        entry = tiers[tier].setdefault(message, {"message": message, "ref": ref, "count": 0, "where": [], "periods": []})
        entry["count"] += 1
        if ref and ref not in entry["where"]:
            entry["where"].append(ref)
        name = period_names.get(period_id or "", period_id)
        if name and name not in entry["periods"]:
            entry["periods"].append(name)

    for issue in result.issues:
        tier = "must_fix" if issue.blocking else "worth_knowing" if issue.severity is Severity.WARNING else "notes"
        add(tier, issue.message, issue.to_dict()["ref"], None)
    for issue in engine_issues:
        add("must_fix", issue.get("explanation", ""), issue.get("source_ref"), issue.get("period_id"))
    return {tier: list(entries.values())[:50] for tier, entries in tiers.items()}


def problem_summary(problems: Mapping[str, list[dict[str, Any]]]) -> str:
    """One line over the problem list: how many causes in each tier, never one count per cell."""
    parts = [f"{len(problems[tier])} {word}" for tier, word in
             (("must_fix", "to fix"), ("worth_knowing", "worth a look"), ("notes", "for information"))
             if problems.get(tier)]
    return " · ".join(parts)


CURRENCY_CHOICES = {"USD": "US dollars (USD)", "GBP": "Pounds (GBP)", "EUR": "Euros (EUR)"}  # never converted
_MISMATCH = re.compile(r"The stated (?P<what>.+?) is (?P<stated>\S+) but the detail lines give (?P<lines>\S+?) ")
# A recommended answer only where the file itself supports it; shown as a hint, never applied for the owner.
_RECOMMENDED = {"periods:calendar": ("yes", "Most statements headed 2024 cover January to December.")}


# Why a required question matters and the subject it is grouped under (tester feedback 2026-10-15: owners did not know
# why so many questions were asked). Keyed by the start of the importer's question id; plain business words only.
_WHY: dict[str, tuple[str, str]] = {
    "category": ("lines", "Decides whether this line counts as sales, a cost of sales or an expense, so it changes your profit."),
    "row_role": ("lines", "Decides whether this row is a line to add up or a total that is only checked."),
    "duplicate": ("lines", "Decides whether this line is counted once or twice."),
    "missing": ("lines", "A figure the file leaves blank is never treated as zero, so Solwise needs to know what it is."),
    "netprofit": ("lines", "Decides which line is your bottom line, so profit is not counted twice."),
    "declared": ("lines", "Decides whether a line that says 0 really is zero."),
    "complete": ("lines", "Decides whether costs your file does not list can be treated as zero."),
    "period": ("dates", "Decides which months or year these figures belong to, so periods are compared correctly."),
    "periods": ("dates", "Decides which months or year these figures belong to, so periods are compared correctly."),
    "dates": ("dates", "Dates such as 03/04 can be read two ways; the wrong way puts figures in the wrong month."),
    "currency": ("money", "Decides the currency every figure is shown in. Solwise never converts."),
    "values": ("money", "Decides how the amounts are written, so no figure is off by a factor of 1,000."),
    "signs": ("money", "Decides whether costs written as negative numbers are taken away once, not twice."),
}
GROUP_TITLES = {"lines": "Which line is which", "dates": "Dates and periods", "money": "Amounts and currency",
                "other": "Other details"}
_WHY_DEFAULT = ("other", "Solwise cannot calculate your results correctly until this is settled.")


def why(question_id: str) -> tuple[str, str]:
    """(group, reason) for a question id such as "category:rent" or "periods:calendar"."""
    return _WHY.get(question_id.split(":", 1)[0], _WHY_DEFAULT)


def plain_problems(result: ImportResult, engine_issues: Iterable[Mapping[str, Any]]) -> list[str]:
    """What stops the analysis, in an owner's words, without cell references (those stay in the technical details).
    One line per kind of problem, so ten mismatches do not become ten messages."""
    out: list[str] = []
    mismatches = []
    for issue in engine_issues:
        code = issue.get("error_code", "")
        text = issue.get("explanation", "")
        if code == "RECONCILIATION_MISMATCH" and (m := _MISMATCH.match(text)):
            mismatches.append(m)
        elif code == "AMBIGUOUS_SIGN" and "revenue" in text:
            out.append("A sales line has a negative amount. If it is a refund, return or discount, set that line to "
                       "“Refunds, returns and discounts” under How each line was read.")
        elif text:
            out.append(re.sub(r"\s*\((?:[A-Z]{1,3}\d+|csv:[^)]*)\)", "", text))
    if mismatches:
        first = mismatches[0]
        more = f" ({len(mismatches) - 1} more like this)" if len(mismatches) > 1 else ""
        out.insert(0, f"Your {first['what']} ({first['stated']}) does not match the lines that make it up "
                      f"({first['lines']}){more}. Usually one line is in the wrong category: check How each line was "
                      "read below, or correct the file and upload it again.")
    if any(i.blocking for i in result.issues):
        out.append("Part of the file could not be read safely. The technical details below say where.")
    return list(dict.fromkeys(out))[:5]


def blockers(held: HeldUpload, result: ImportResult, engine_issues: Iterable[Mapping[str, Any]] = ()) -> list[str]:
    """Why "Looks right, analyse" cannot run yet, in the page's words. Empty means it can."""
    reasons: list[str] = []
    declared = declared_units(result)
    if held.unit_scale is None:
        reasons.append(MSG_UNITS)
    elif declared is not None and declared != held.unit_scale:
        reasons.append(f"Your file says the amounts are in {UNIT_WORDS.get(declared, declared)}, but you chose "
                       f"{UNIT_WORDS[held.unit_scale]}. Choose the same units as the file.")
    questions = askable(result)
    if any(q.blocking for q in questions.values()):
        reasons.append(MSG_QUESTIONS)
    if any(i.blocking for i in result.issues) or list(engine_issues):
        reasons.append(MSG_MUST_FIX)
    if (held.unit_scale is not None and result.status is ImportStatus.NEEDS_CLARIFICATION
            and not any(q.blocking for q in questions.values())):
        reasons.append(MSG_CANNOT_ASK)
    return reasons


def build_check_view(*, held: HeldUpload, result: ImportResult, grid: Grid | None, remaining_seconds: int,
                     now_wall: datetime, error: str | None = None,
                     engine_issues: Iterable[Mapping[str, Any]] = (),
                     asked: Mapping[str, Any] | None = None, looks_like_kind: str | None = None) -> dict[str, Any]:
    """``asked``: every question asked while settling the owner's answers (answered ones included), so an answer can
    be seen and changed. Without it, only the questions still open are shown."""
    engine_issues = list(engine_issues)
    open_now = askable(result)
    shown = {**(asked or {}), **open_now}
    questions = sorted(shown.values(), key=lambda q: (q.id not in open_now, not q.blocking))
    declared = declared_units(result)
    reasons = blockers(held, result, engine_issues)
    currency = held.currency
    open_ids = [q.id for q in questions if q.blocking and q.id in open_now]
    current = "units" if held.unit_scale is None else (open_ids[0] if open_ids else None)
    years = sorted({p.start.year for p in result.periods} | {p.end.year for p in result.periods})
    return {
        "upload_id": held.upload_id,
        "error": error,
        "summary": {
            "quarter_totals": any(c.role == "total" and re.search(r'\bQ[1-4]\b', c.header, re.I)
                                  for c in result.columns),
            "contra_revenue": any(m.target == "revenue_adjustment" for m in result.mapping),
            "metrics_excluded": any("percent" in e.reason or "result" in e.reason for e in result.excluded),
            "filename": held.filename or "your file",
            "layout": LAYOUT_WORDS.get(str(result.layout), "not recognised") if result.layout else "not recognised",
            "periods": [{"label": p.label, "start": p.start.isoformat(), "end": p.end.isoformat()} for p in result.periods],
            "held_until": (now_wall + timedelta(seconds=remaining_seconds)).strftime("%H:%M"),
            "business_label": held.business_label,
        },
        "units": {
            "chosen": held.unit_scale,
            "example": _example(result, grid, held.currency),
            "declared": UNIT_WORDS.get(declared) if declared is not None else None,
            "choices": [{"value": scale, "label": UNIT_LABELS[scale]} for scale in UNIT_WORDS],
        },
        "questions": [{"id": q.id, "question": q.question, "options": q.options, "free_text": q.free_text,
                       "blocking": q.blocking, "locations": list(q.locations[:5]), "suggestion": q.suggestion,
                       "chosen": held.answers.get(q.id), "answered": q.id not in open_now,
                       "recommended": _RECOMMENDED.get(q.id), "group": why(q.id)[0], "why": why(q.id)[1]}
                      for q in questions],
        "group_titles": GROUP_TITLES,
        # progress counts only what is required: optional questions never make the owner look further behind
        "required_total": sum(1 for q in questions if q.blocking) + 1,   # + how the amounts are written
        "required_done": sum(1 for q in questions if q.blocking and q.id not in open_now) + (held.unit_scale is not None),
        # a sales file or balance sheet read as a profit and loss turns every column or account into a question
        "looks_like_kind": looks_like_kind,
        "current": current,
        "currency": {"chosen": held.currency, "choices": CURRENCY_CHOICES,
                     "symbol": {"USD": "$", "GBP": "£", "EUR": "€"}.get(held.currency, "$")},
        "span": (f"{years[0]}–{years[-1]}" if len(years) > 1 else str(years[0])) if years else None,
        "plain_problems": plain_problems(result, engine_issues),
        "preview": _preview(result, grid),
        "lines": _lines(result),
        "problems": (problems := _problems(result, engine_issues)),
        "problem_summary": problem_summary(problems),
        "open_required": sum(1 for q in questions if q.blocking and q.id in open_now) + (held.unit_scale is None),
        "blockers": reasons,
        "can_analyse": not reasons,
    }
