"""The ONLY builder of anything sent to AI about an uploaded file (spec D6, section 5.2).

It sends row shapes, one heading row, samples from columns whose every non-blank value is a date or a number, and
statistics for every other column. It never sends any other text cell, the filename, the business or the owner."""

from __future__ import annotations

from gambit.books_import.grid import Grid
from gambit.sales_import.contacts import contact_columns
from gambit.sales_import.values import read_date, read_money

MAX_AI_COLUMNS = 40
SHAPE_HEAD = 40
SHAPE_TAIL = 10
MAX_SAMPLES = 5


def _type(text: str) -> str:
    t = text.strip()
    if not t:
        return "empty"
    if read_money(t).kind == "number":
        return "number"
    if read_date(t, "MDY", True).kind == "date" or read_date(t, "DMY", True).kind == "date":
        return "date"
    return "text"


def _heading_row(grid: Grid) -> int | None:
    widest = max((sum(1 for c in row if c.strip()) for row in grid.rows[:30]), default=0)
    for index, row in enumerate(grid.rows[:30]):
        filled = [c for c in row if c.strip()]
        # A lone first cell is a title (often the business name), a group row (a customer name) or a footer.
        lone_first = len(filled) == 1 and bool(row[0].strip())
        if filled and not lone_first and len(filled) * 2 >= widest and all(_type(c) == "text" for c in filled):
            return index
    return None


def profile(grid: Grid) -> dict | None:
    if grid.width > MAX_AI_COLUMNS:
        return None
    heading_index = _heading_row(grid)
    rows = grid.rows
    shown = list(range(min(SHAPE_HEAD, len(rows)))) + list(range(max(SHAPE_HEAD, len(rows) - SHAPE_TAIL), len(rows)))
    shapes = [{"row": i + 1, "cells": [_type(c) for c in rows[i]]} for i in shown]
    body = rows[heading_index + 1:] if heading_index is not None else rows
    # Contact columns (card digits, phone numbers written as plain digits) never give samples, even when numeric.
    contacts = set(contact_columns(rows[heading_index] if heading_index is not None else ("",) * grid.width, body))
    stats = []
    for col in range(grid.width):
        values = [row[col].strip() for row in body if col < len(row)]
        filled = [v for v in values if v]
        types = {_type(v) for v in filled}
        kind = "empty" if not filled else (types.pop() if len(types) == 1 and types <= {"date", "number"} else
                                           ("text" if "text" in types else "number"))
        samples = filled[:MAX_SAMPLES] if (kind in ("date", "number") and col not in contacts
                                           and all(_type(v) == kind for v in filled)) else []
        stats.append({
            "index": col, "type": kind, "samples": samples, "distinct": len(set(filled)),
            "blank": len(values) - len(filled),
            "mean_length": round(sum(len(v) for v in filled) / len(filled), 1) if filled else 0.0,
        })
    return {
        "columns": grid.width, "records": len(rows),
        "headings_row": heading_index + 1 if heading_index is not None else None,
        "headings": list(rows[heading_index]) if heading_index is not None else [],
        "row_shapes": shapes, "column_stats": stats,
    }
