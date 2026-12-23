"""A stock report read back exactly as stated, then summarised from stated figures only (owner decisions 2026-10-16).

Stock is not sales, profit, cash or a balance sheet's inventory line: nothing here is ever added to any of them. A blank, "TBC" or "n/a" is
UNKNOWN (never zero). Nothing is merged or dropped without being said: a line that repeats an earlier one exactly is counted once (or each,
as the owner chooses) and named; a SKU on two lines with different numbers is flagged and both lines stay; a negative quantity is shown but
not counted as stock held; a date that reads two ways stays unknown until the owner picks an order. The Notes column, the title rows and
anything outside the table are never read or kept. Offline and deterministic."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from gambit.crm_import.headers import find_header, norm, read_rows
from gambit.crm_import.values import Amount, Day, read_amount, read_day

UNIT_COST_CAP = 5000
SYNONYMS = {
    "sku": ("sku", "item code", "product code", "part number", "part no", "stock code", "item no"),
    "description": ("description", "product", "product name", "item name", "item description"),
    "bin": ("bin loc", "bin", "bin location", "location", "shelf"),
    "on_hand": ("qty on hand", "on hand", "quantity on hand", "stock on hand", "qoh", "in stock", "units on hand", "current stock", "stock level",
                "book on hand", "book quantity", "book qty", "system on hand", "system quantity"),
    "allocated": ("qty allocated", "allocated", "quantity allocated", "qty committed", "committed", "qty reserved", "reserved"),
    "cost": ("unit cost", "cost", "cost price", "average cost", "avg cost", "standard cost", "std cost"),
    "reorder": ("reorder pt", "reorder point", "reorder level", "re order level", "min stock", "minimum stock", "par level"),
    "counted": ("last count", "last counted", "count date", "date counted", "last stocktake", "last stock take", "last count date"),
    # 2026-10-19 (owner's HarborPine stock report): a physical count beside the book quantity, and the stated value of each line
    "physical": ("physical count", "physical qty", "physical quantity", "counted qty", "counted quantity", "count qty", "counted units"),
    "value": ("stock value", "book stock value", "inventory value", "extended value", "extended cost", "line value", "total value", "value"),
    "notes": ("notes", "note", "comments", "comment", "remarks"),
}
REQUIRED = ("sku", "on_hand")
_STOCK_HINTS = ("cost", "reorder", "allocated", "bin", "counted")
FIGURES = ("on_hand", "allocated", "cost", "reorder", "counted", "physical", "value")
STALE_AFTER_DAYS = 90
MAX_LINES = 5000
LIST_CAP = 25
_COUNT_WORDS = re.compile(r"^(-?\d[\d,]*(?:\.\d+)?)\s*(?:units?|pcs?|pieces?|each|ea|items?)\.?$", re.IGNORECASE)
_YEAR = re.compile(r"^(?:19|20)\d\d$")
_TOTAL = re.compile(r"^(?:grand\s+)?total\b", re.IGNORECASE)
_HEADING_DATE = re.compile(r"\s+(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{1,2}(?:\s+\d{4})?|as of .*|as at .*)$")
_AS_OF = re.compile(r"\b(?:as of|as at|as on|stock at|inventory at)\s+([A-Za-z0-9 ,/.-]+?\d{4})", re.IGNORECASE)


def heading_key(heading: str) -> str:
    """A stock heading without what describes its unit or date: "Unit Cost ($)" -> "unit cost", "Reorder Point (Units)" ->
    "reorder point", "Book On Hand Jun 30" -> "book on hand", "Physical Count Units" -> "physical count" (2026-10-19)."""
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", heading or "")
    key = norm(text)
    key = _HEADING_DATE.sub("", key).strip()
    key = re.sub(r"\s+(?:units?|qty|pcs)$", "", key).strip() if key not in ("units on hand",) else key
    return key


@dataclass(frozen=True, slots=True)
class StockOptions:
    date_order: str | None = None   # "DMY" | "MDY": only used for dates that can be read both ways
    duplicates: str = "once"        # "once" | "each": an exact repeat of an earlier line


@dataclass(frozen=True, slots=True)
class StockLine:
    row: int
    sku: str
    description: str
    bin: str
    on_hand: Amount
    allocated: Amount
    cost: Amount
    reorder: Amount
    counted: Day
    counted_year: int | None
    counted_raw: str
    physical: Amount = Amount("unknown")     # 2026-10-19: a physical count beside the book quantity, when the file has one
    value: Amount = Amount("unknown")        # the line's stated value, when the file states one (checked, never used in place of qty x cost)


@dataclass(slots=True)
class StockResult:
    status: str = "ready"                       # "ready" | "rejected"
    reject: str = ""
    lines: list[StockLine] = field(default_factory=list)
    columns: dict[str, str] = field(default_factory=dict)     # field -> heading as written
    unread: list[str] = field(default_factory=list)           # headings not read on purpose (Notes) or not recognised
    notes: list[str] = field(default_factory=list)            # every interpretation made, in words
    skipped: list[dict[str, Any]] = field(default_factory=list)   # rows that are not stock lines, with why
    total_row: dict[str, Any] | None = None
    header_row: int = 0                         # 1-based file row of the headings
    report_date: date | None = None             # 2026-10-19: the date the report states it is as of ("Inventory as of Jun 30, 2026")
    options: StockOptions = StockOptions()


def read_quantity(text: str) -> Amount:
    """A quantity: a number, or a number followed by a plain count word ("16 units"), which is read and said."""
    plain = read_amount(text)
    if plain.kind != "invalid":
        return plain
    raw = (text or "").strip()
    if m := _COUNT_WORDS.match(raw):
        value = Decimal(m.group(1).replace(",", ""))
        return Amount("number", value, f"\"{raw}\" read as {_qty(value)}")
    return plain


def _count_date(text: str, order: str | None) -> tuple[Day, int | None]:
    raw = (text or "").strip()
    if _YEAR.match(raw):
        return Day("unknown"), int(raw)
    day = read_day(raw)
    if day.kind == "ambiguous" and order in ("DMY", "MDY"):
        day = Day("date", day.both[0] if order == "DMY" else day.both[1])
    return day, None


def _qty(value: Decimal) -> str:
    return str(int(value)) if value == value.to_integral_value() else str(value.normalize())


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def _cost(value: Decimal) -> str:
    """A unit cost with every digit the file states (at least two): 0.005 a screw is not 0.00 (2026-12-22)."""
    return f"{value:.2f}" if value == value.quantize(Decimal("0.01")) else format(value, "f")


def _cents_apart(stated: Decimal, computed: Decimal) -> bool:
    """A stated value is printed to the cent, so it differs only when it is not the calculated one rounded either way."""
    return abs(stated - computed) > Decimal("0.005")


def _table(data: bytes):
    grid = read_rows(data)
    if grid is None:
        return None
    found = find_header(grid, SYNONYMS, REQUIRED, heading_key)
    if found is None:
        return None
    header, cols = found
    if not any(f in cols for f in _STOCK_HINTS):
        return None
    return grid, header, cols


def stock_kind(data: bytes) -> str | None:
    """"stock" when the headings name a SKU, a quantity on hand and at least one other stock word (cost, reorder point, allocated, bin, last count)."""
    table = _table(data)
    if table is None:
        return None
    grid, header, cols = table
    return "stock" if any(len(row) > cols["sku"] and row[cols["sku"]].strip() for row in grid.rows[header + 1:header + 40]) else None


def sent_columns(data: bytes) -> dict[str, int]:
    table = _table(data)
    return {f: i for f, i in table[2].items() if f != "notes"} if table else {}


def redact_cells(data: bytes) -> bytes:
    """The cells worth keeping so the owner can change how the file was read without uploading it again: the headings and the recognised
    columns only. Title rows above the headings, the Notes column and every column Solwise did not read are blank. Row numbers do not move."""
    table = _table(data)
    if table is None:
        return data
    grid, header, cols = table
    keep = {i for f, i in cols.items() if f != "notes"}
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(
        [[""] * len(row) if n < header else [c if i in keep else "" for i, c in enumerate(row)] for n, row in enumerate(grid.rows)])
    return out.getvalue().encode("utf-8")


def read_stock(data: bytes, options: StockOptions = StockOptions()) -> StockResult:
    table = _table(data)
    if table is None:
        return StockResult("rejected", "This does not look like a stock report: it needs a SKU column and a quantity on hand column.", options=options)
    grid, header, cols = table
    headings = grid.rows[header]
    result = StockResult(columns={f: headings[i] for f, i in cols.items() if f != "notes"}, options=options, header_row=header + 1)
    result.unread = [h for i, h in enumerate(headings) if h.strip() and (i not in cols.values() or i == cols.get("notes"))]
    title = ", ".join(c.strip() for r in grid.rows[:header] for c in r if c.strip())
    if (m := _AS_OF.search(title)) is not None:
        stated = read_day(m.group(1).strip())
        if stated.kind == "date":
            result.report_date = stated.value
            result.notes.append(f"The report says it is as of {stated.value.isoformat()}; count ages are measured from that date.")
    body = [(n, row) for n, row in enumerate(grid.rows[header + 1:], header + 2) if any(c.strip() for c in row)]
    if len(body) > MAX_LINES:
        return StockResult("rejected", f"The file has more than {MAX_LINES:,} rows.", options=options)

    def cell(row: list[str], name: str) -> str:
        i = cols.get(name)
        return row[i].strip() if i is not None and i < len(row) else ""

    for n, row in body:
        sku = cell(row, "sku")
        has_figures = any(cell(row, f) for f in FIGURES)
        words = [c.strip() for c in row if c.strip()]
        if (not sku and any(_TOTAL.match(w) for w in words)) or _TOTAL.match(sku):   # 2026-10-19: "TOTAL ..." written in the SKU column
            if result.total_row is None:
                stated = read_quantity(cell(row, "on_hand"))
                stated_value = read_amount(cell(row, "value"))
                result.total_row = {"row": n, "stated": _qty(stated.value) if stated.kind == "number" and stated.value is not None else None,
                                    "error": cell(row, "on_hand") if cell(row, "on_hand") and stated.kind != "number" else None,
                                    "stated_value": _money(stated_value.value) if stated_value.kind == "number" and stated_value.value is not None else None}
            result.skipped.append({"row": n, "why": "the sheet's own total row (Solwise adds the lines itself)"})
            continue
        if not sku:
            result.skipped.append({"row": n, "why": "no SKU, so it cannot be told apart from other lines"})
            continue
        if not has_figures:
            result.skipped.append({"row": n, "why": "only a label with no figures (a heading or a note, not a stock line)"})
            continue
        on_hand = read_quantity(cell(row, "on_hand"))
        if on_hand.note:
            result.notes.append(f"Row {n}: {on_hand.note}.")
        counted, year = _count_date(cell(row, "counted"), options.date_order)
        result.lines.append(StockLine(n, sku, cell(row, "description"), cell(row, "bin"), on_hand, read_quantity(cell(row, "allocated")),
                                      read_amount(cell(row, "cost")), read_quantity(cell(row, "reorder")), counted, year, cell(row, "counted"),
                                      read_quantity(cell(row, "physical")), read_amount(cell(row, "value"))))
    if not result.lines:
        return StockResult("rejected", "This looks like a stock report, but no row under the headings is a stock line (a SKU with a quantity or cost).",
                           options=options)
    return result


# ---------------------------------------------------------------- analysis (stated figures only)

def _key(sku: str) -> str:
    return " ".join(sku.split()).casefold()


def _same(a: StockLine, b: StockLine) -> bool:
    return (_key(a.sku) == _key(b.sku) and norm(a.description) == norm(b.description) and norm(a.bin) == norm(b.bin) and a.on_hand == b.on_hand
            and a.allocated == b.allocated and a.cost == b.cost and a.reorder == b.reorder and norm(a.counted_raw) == norm(b.counted_raw))


def _num(amount: Amount) -> Decimal | None:
    return amount.value if amount.kind == "number" and amount.value is not None else None


def analyze_stock(result: StockResult, today: date) -> dict[str, Any]:
    flags: list[dict[str, Any]] = []

    def flag(code: str, text: str, rows: list[int]) -> None:
        flags.append({"code": code, "text": text, "rows": rows})

    each = result.options.duplicates == "each"
    first: dict[str, list[StockLine]] = {}
    effective: list[StockLine] = []
    identical: list[dict[str, Any]] = []
    repeat_rows: set[int] = set()
    for line in result.lines:
        earlier = first.setdefault(_key(line.sku), [])
        match = next((e for e in earlier if _same(e, line)), None)
        if match is not None:
            entry = next((i for i in identical if i["rows"][0] == match.row), None)
            if entry is None:
                entry = {"sku": match.sku, "rows": [match.row], "counted": 1}
                identical.append(entry)
            entry["rows"].append(line.row)
            if each:
                entry["counted"] += 1
                effective.append(line)
            else:
                repeat_rows.add(line.row)
            continue
        earlier.append(line)
        effective.append(line)
    for entry in identical:
        flag("repeat_identical", f"Rows {', '.join(map(str, entry['rows']))} are the same line (\"{entry['sku']}\", every figure identical). "
                                 f"It was counted {'once' if entry['counted'] == 1 else str(entry['counted']) + ' times'}.", entry["rows"])

    groups: dict[str, list[StockLine]] = {}
    for line in effective:
        groups.setdefault(_key(line.sku), []).append(line)
    same_sku = [{"sku": g[0].sku, "rows": [l.row for l in g]} for g in groups.values() if len(g) > 1]
    in_group = {r for g in same_sku for r in g["rows"]}
    for g in same_sku:
        flag("same_sku", f"\"{g['sku']}\" is on rows {', '.join(map(str, g['rows']))} with different figures. Both lines count as stated and are left out of the reorder and allocation checks.", g["rows"])

    total, units, counted_lines = Decimal(0), Decimal(0), 0
    left_out: list[dict[str, Any]] = [{"row": r, "sku": next(l.sku for l in result.lines if l.row == r), "reason": "repeat"} for r in sorted(repeat_rows)]
    below: list[dict[str, Any]] = []
    over: list[dict[str, Any]] = []
    negative: list[dict[str, Any]] = []
    unknown = {"quantity": 0, "cost": 0, "reorder": 0}
    for line in effective:
        qty, cost, reorder, alloc = _num(line.on_hand), _num(line.cost), _num(line.reorder), _num(line.allocated)
        unknown["quantity"] += line.on_hand.kind == "unknown"
        unknown["cost"] += line.cost.kind == "unknown"
        unknown["reorder"] += line.reorder.kind == "unknown"
        for name, amount in (("quantity", line.on_hand), ("cost", line.cost), ("reorder point", line.reorder), ("allocated", line.allocated)):
            if amount.kind == "invalid":
                flag("unreadable_figure", f"Row {line.row}: the {name} for \"{line.sku}\" could not be read as a number, so it is unknown.", [line.row])
        base = {"row": line.row, "sku": line.sku, "description": line.description}
        if qty is not None and qty < 0:
            negative.append({**base, "on_hand": _qty(qty), "value_at_cost": _money(qty * cost) if cost is not None else None})
            left_out.append({"row": line.row, "sku": line.sku, "reason": "negative"})
        elif qty is None:
            left_out.append({"row": line.row, "sku": line.sku, "reason": "no_quantity"})
        elif cost is None:
            left_out.append({"row": line.row, "sku": line.sku, "reason": "no_cost"})
        else:
            total += qty * cost
            counted_lines += 1
        if qty is not None and qty >= 0:
            units += qty
            if line.row not in in_group:
                if reorder is not None and qty <= reorder:
                    below.append({**base, "on_hand": _qty(qty), "reorder": _qty(reorder), "gap": _qty(reorder - qty)})
                if alloc is not None and alloc > qty:
                    over.append({**base, "on_hand": _qty(qty), "allocated": _qty(alloc), "short": _qty(alloc - qty)})
    left_out.sort(key=lambda x: x["row"])

    counts = _counts(effective, result, result.report_date or today)
    stated_total = _total_check(result, effective, flags)
    # 2026-10-19: a physical count beside the book quantity (stated figures only: the book quantity stays the one valued) and each
    # line's stated value checked against quantity x unit cost; never used in its place.
    variances: list[dict[str, Any]] = []
    not_counted: list[dict[str, Any]] = []
    value_differs: list[dict[str, Any]] = []
    if "physical" in result.columns:
        for line in effective:
            qty, physical = _num(line.on_hand), _num(line.physical)
            if physical is None:
                not_counted.append({"row": line.row, "sku": line.sku, "description": line.description})
            elif qty is not None and physical != qty:
                cost = _num(line.cost)
                variances.append({"row": line.row, "sku": line.sku, "description": line.description, "book": _qty(qty), "counted": _qty(physical),
                                  "difference": _qty(physical - qty), "value_at_cost": _money((physical - qty) * cost) if cost is not None else None})
        for v in variances:
            flag("count_differs", f"Row {v['row']}: \"{v['sku']}\" was counted at {v['counted']} but the book says {v['book']} ({v['difference']}).", [v["row"]])
    stated_values = Decimal(0)
    if "value" in result.columns:
        for line in effective:
            qty, cost, stated = _num(line.on_hand), _num(line.cost), _num(line.value)
            if stated is not None:
                stated_values += stated
            if qty is not None and cost is not None and stated is not None and _cents_apart(stated, qty * cost):
                value_differs.append({"row": line.row, "sku": line.sku, "stated": _money(stated), "calculated": _money(qty * cost)})
        for v in value_differs:
            flag("value_differs", f"Row {v['row']}: \"{v['sku']}\" states a value of {v['stated']} but quantity x unit cost is {v['calculated']}.", [v["row"]])
        if stated_total is not None and stated_total.get("stated_value") is not None:
            stated_total["computed_value"] = _money(total)
            # the lines may each be rounded before the sheet adds them, so its total may also be the sum of the stated values
            if _cents_apart(Decimal(stated_total["stated_value"]), total) and Decimal(stated_total["stated_value"]) != stated_values:
                flag("total_value_differs", f"Row {stated_total['row']}: the sheet's total value is {stated_total['stated_value']} but the lines "
                     f"come to {_money(total)}.", [stated_total["row"]])
    analysis: dict[str, Any] = {
        "lines_read": len(result.lines), "value": {"total": _money(total), "lines_counted": counted_lines, "left_out": left_out},
        "units_on_hand": _qty(units), "below_reorder": below, "over_allocated": over, "negative": negative, "counts": counts,
        "repeats": {"identical": identical, "same_sku": same_sku}, "total_row": stated_total, "skipped_rows": list(result.skipped),
        "unknown": unknown, "unread": list(result.unread), "columns": dict(result.columns), "notes": list(result.notes), "flags": flags,
        "list_cap": LIST_CAP, "count_variances": variances, "not_counted": not_counted, "value_differs": value_differs,
        "report_date": result.report_date.isoformat() if result.report_date else None,
    }
    # Each SKU with one known, non-negative unit cost, for joining to sales (a conflicting SKU or a blank cost is left out, never guessed).
    analysis["unit_costs"] = [
        {"sku": l.sku, "description": l.description, "cost": _cost(_num(l.cost))}
        for l in effective if l.row not in in_group and _num(l.cost) is not None and _num(l.cost) >= 0][:UNIT_COST_CAP]
    analysis["findings"] = _findings(analysis)
    return analysis


def _counts(lines: list[StockLine], result: StockResult, today: date) -> dict[str, Any]:
    out: dict[str, Any] = {"present": "counted" in result.columns, "as_of": today.isoformat(), "stale_after_days": STALE_AFTER_DAYS,
                           "stale": [], "no_date": [], "two_way": [], "unreadable": []}
    if not out["present"]:
        return out
    for line in lines:
        base = {"row": line.row, "sku": line.sku}
        if line.counted_year is not None:
            if (today - date(line.counted_year, 12, 31)).days > STALE_AFTER_DAYS:
                out["stale"].append({**base, "last_count": str(line.counted_year), "days": None})
        elif line.counted.kind == "date" and line.counted.value is not None:
            days = (today - line.counted.value).days
            if days > STALE_AFTER_DAYS:
                out["stale"].append({**base, "last_count": line.counted.value.isoformat(), "days": days})
        elif line.counted.kind == "ambiguous":
            out["two_way"].append({**base, "last_count": line.counted_raw})
        elif line.counted.kind == "invalid":
            out["unreadable"].append({**base, "last_count": line.counted_raw})
        else:
            out["no_date"].append(base)
    return out


def _total_check(result: StockResult, lines: list[StockLine], flags: list[dict[str, Any]]) -> dict[str, Any] | None:
    total = result.total_row
    if total is None:
        return None
    computed = sum((q for q in (_num(l.on_hand) for l in lines) if q is not None), Decimal(0))
    out = {**total, "computed": _qty(computed), "difference": None}
    if total["stated"] is not None:
        out["difference"] = _qty(Decimal(total["stated"]) - computed)
        if Decimal(out["difference"]) != 0:
            flags.append({"code": "total_differs", "rows": [total["row"]], "text":
                          f"Row {total['row']}: the sheet's total quantity is {total['stated']} but its lines add up to {_qty(computed)}."})
    elif total["error"]:
        flags.append({"code": "total_is_error", "rows": [total["row"]], "text":
                      f"Row {total['row']}: the sheet's own total is an error ({total['error']}), so it cannot be checked. Solwise added the lines itself."})
    return out


def _skus(items: list[dict[str, Any]], n: int = 3) -> str:
    names = [i["sku"] for i in items[:n]]
    return ", ".join(names) + (f" and {len(items) - n} more" if len(items) > n else "")


def _findings(a: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    unknown_money = "The money impact is not known from this file. Solwise does not estimate one."

    def add(finding: str, evidence: str, action: str, uncertainty: str, impact: str = unknown_money) -> None:
        out.append({"finding": finding, "evidence": evidence, "impact": impact, "next_action": action, "uncertainty": uncertainty})

    if a["negative"]:
        n = a["negative"]
        add(f"{len(n)} line{'s show' if len(n) != 1 else ' shows'} less than zero stock.", f"{_skus(n)} (row {n[0]['row']}: {n[0]['on_hand']} on hand).",
            "Check the stock record for these SKUs and correct the quantity.", "Solwise cannot tell which figure is wrong.",
            "Negative quantities are shown but not counted as stock held, so the stock value above leaves them out.")
    if a["below_reorder"]:
        n = a["below_reorder"]
        add(f"{len(n)} line{'s are' if len(n) != 1 else ' is'} at or below the reorder point in the file.",
            f"{_skus(n)} (row {n[0]['row']}: {n[0]['on_hand']} on hand, reorder point {n[0]['reorder']}).",
            "Check whether these have already been reordered.", "Solwise does not know your lead times or what is on order.")
    if a["over_allocated"]:
        n = a["over_allocated"]
        add(f"{len(n)} line{'s have' if len(n) != 1 else ' has'} more allocated than on hand.",
            f"{_skus(n)} (row {n[0]['row']}: {n[0]['allocated']} allocated, {n[0]['on_hand']} on hand).",
            "Check these orders against the stock actually available.", "Solwise does not know when stock is due in.")
    counts = a["counts"]
    if counts["stale"]:
        n = counts["stale"]
        add(f"{len(n)} line{'s were' if len(n) != 1 else ' was'} last counted more than {counts['stale_after_days']} days before {counts['as_of']}.",
            f"{_skus(n)} (row {n[0]['row']}: last counted {n[0]['last_count']}).", "Schedule a count for these lines.",
            "Counted long ago does not mean the quantity is wrong.")
    if a.get("count_variances"):
        n = a["count_variances"]
        add(f"{len(n)} line{'s were' if len(n) != 1 else ' was'} counted at a different quantity from the book.",
            "; ".join(f"{v['sku']}: counted {v['counted']}, book {v['book']} ({v['difference']})" for v in n[:3]) + ".",
            "Find out why (a mistake in receiving, a sale not recorded, loss or damage) and adjust the book quantity.",
            "The stock value above uses the book quantities, as the file does; it is not adjusted by Solwise.",
            impact="At unit cost, the differences come to " + ", ".join(f"{v['sku']} {v['value_at_cost']}" for v in n[:3] if v["value_at_cost"]) + "."
            if any(v["value_at_cost"] for v in n) else unknown_money)
    if a.get("not_counted"):
        n = a["not_counted"]
        add(f"{len(n)} line{'s were' if len(n) != 1 else ' was'} not physically counted.", f"{_skus(n)} (no physical count in the file).",
            "Count these at the next stocktake.", "Not counted means the book quantity is not verified, not that it is wrong.")
    if a.get("value_differs"):
        n = a["value_differs"]
        add(f"{len(n)} line{'s state' if len(n) != 1 else ' states'} a value that is not quantity x unit cost.",
            f"{n[0]['sku']} (row {n[0]['row']}): stated {n[0]['stated']}, calculated {n[0]['calculated']}.",
            "Check the value formula or the unit cost in your stock system.", "Solwise values stock as quantity x unit cost; the stated value is not used.")
    if a["repeats"]["same_sku"]:
        n = a["repeats"]["same_sku"]
        add(f"{len(n)} SKU{'s are' if len(n) != 1 else ' is'} on more than one line with different figures.", f"{_skus(n)} (rows {', '.join(map(str, n[0]['rows']))}).",
            "Decide which line is right and delete the other, or give them different SKUs.", "Solwise cannot tell if they are two locations or a mistake.")
    if a["repeats"]["identical"]:
        n = a["repeats"]["identical"]
        add(f"{len(n)} line{'s repeat' if len(n) != 1 else ' repeats'} an earlier line exactly.", f"{_skus(n)} (rows {', '.join(map(str, n[0]['rows']))}).",
            "Delete the repeated line in your file if it is a copy.", "Solwise cannot tell a copy from two real lines.")
    missing = sum(a["unknown"].values())
    if missing:
        add(f"{missing} figure{'s are' if missing != 1 else ' is'} missing or unknown.", f"{a['unknown']['quantity']} quantities, {a['unknown']['cost']} costs and "
            f"{a['unknown']['reorder']} reorder points are blank or not a number.", "Fill them in and upload the file again.",
            "A missing figure is not zero, so these lines are left out of the totals and checks that need them.")
    if not out:
        add("Nothing in this stock report needs attention.", f"{a['lines_read']} lines read.", "No action needed.", "Solwise checks only what the file states.")
    return out
