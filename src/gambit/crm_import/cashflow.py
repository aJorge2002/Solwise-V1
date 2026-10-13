"""A cash flow statement read back exactly as stated, then checked month by month.

Each month: opening cash + the movements = closing cash, and one month's closing cash is the next month's opening cash. Nothing is
guessed: a blank or "tbc" amount is UNKNOWN (never zero); a row in another currency is left out (never converted); a row that
declares its own units is scaled by that declaration and the owner is told; a period that is not a real month is left out and named;
an identical repeated row is counted once and named. Offline and deterministic. A cash flow is not a profit and loss."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from gambit.books.mapping import parse_unit_scale
from gambit.crm_import.headers import find_header, norm, read_rows
from gambit.crm_import.values import Amount, read_amount

SYNONYMS = {
    "statement": ("statement", "report", "statement type"),
    "period": ("period", "month", "date", "as at", "period end"),
    "currency": ("currency", "ccy"),
    "units": ("units", "unit", "unit scale", "scale"),
    "account": ("account", "line", "line item", "item", "description", "name"),
    "amount": ("amount", "value", "total", "cash"),
    "company": ("company", "entity", "business"),
}
REQUIRED = ("period", "account", "amount")
_PERIOD = re.compile(r"^(\d{4})[-/](\d{1,2})(?:[-/]\d{1,2})?$")
_MONTH_NAME = re.compile(r"^([A-Za-z]{3,9})\.?[ -]+(\d{4})$")
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_ROLE_WORDS = (
    ("opening", ("opening cash", "opening balance", "beginning cash", "beginning balance", "cash at start", "cash at beginning", "starting cash")),
    ("closing", ("closing cash", "closing balance", "ending cash", "ending balance", "cash at end", "cash at close")),
    ("net", ("net change", "net cash flow", "net increase", "net decrease", "net movement")),
    ("operating", ("operations", "operating", "operational")),
    ("investing", ("equipment", "capex", "capital expenditure", "purchase of", "asset purchase", "investment", "investing", "sale of equipment")),
    ("financing", ("loan", "borrowing", "repayment", "owner contribution", "owner draw", "owner distribution", "dividend", "equity",
                   "capital contribution", "drawings", "financing", "interest paid")),
)
MOVEMENTS = ("operating", "investing", "financing", "other")
MAX_ROWS = 5000


def role_of(account: str) -> str:
    key = norm(account)
    for role, words in _ROLE_WORDS:
        if any(w in key for w in words):
            return role
    return "other"


def month_of(text: str) -> str | None:
    """'2026-01' for a real month written 2026-01, 2026/1, 2026-01-31 or Jan 2026; None for anything else (2026-13)."""
    raw = (text or "").strip()
    if m := _PERIOD.match(raw):
        year, month = int(m.group(1)), int(m.group(2))
        return f"{year:04d}-{month:02d}" if 1 <= month <= 12 else None
    if m := _MONTH_NAME.match(raw):
        name = m.group(1)[:3].casefold()
        return f"{int(m.group(2)):04d}-{_MONTHS.index(name) + 1:02d}" if name in _MONTHS else None
    return None


@dataclass(frozen=True, slots=True)
class CashRow:
    row: int
    period: str | None
    raw_period: str
    account: str
    role: str
    amount: Amount
    scale: int | None
    currency: str


@dataclass(slots=True)
class CashFlowResult:
    status: str = "ready"
    reject: str = ""
    rows: list[CashRow] = field(default_factory=list)
    columns: dict[str, str] = field(default_factory=dict)
    unread: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    currency: str | None = None            # the file's majority currency, when it states one
    units_stated: bool = False


def _refuse(reason: str) -> CashFlowResult:
    return CashFlowResult(status="refused", reject=reason)


@dataclass(slots=True)
class _Table:
    columns: dict[str, int]          # field -> column index (long), or account + one entry per month column (wide)
    headings: list[str]
    body: list[tuple[int, list[str], tuple[str, int] | None]]   # (file row number, cells, (month heading, column) for a wide cell)
    wide: bool = False


_PERIODISH = re.compile(r"^\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?$|^[A-Za-z]{3,9}\.?[ -]+\d{4}$")


def _table(data: bytes) -> _Table | None:
    grid = read_rows(data)
    if grid is None:
        return None
    found = find_header(grid, SYNONYMS, REQUIRED)
    if found is not None:
        header, cols = found
        body = [(n, r, None) for n, r in enumerate(grid.rows[header + 1:], header + 2) if any(c.strip() for c in r)][:MAX_ROWS]
        return _Table(cols, list(grid.rows[header]), body)
    for h, row in enumerate(grid.rows[:30]):                      # wide: a label column and one column per month
        month_cols = [i for i, c in enumerate(row) if i > 0 and _PERIODISH.match(c.strip())]
        if len(month_cols) >= 2 and row[0].strip():
            cols = {"account": 0, **{f"p{i}": i for i in month_cols}}
            body = []
            for n, r in enumerate(grid.rows[h + 1:], h + 2):
                if not r or not r[0].strip() or not any(r[i].strip() for i in month_cols if i < len(r)):
                    continue
                body.extend((n, r, (row[i].strip(), i)) for i in month_cols if i < len(r))
            return _Table(cols, list(row), body[:MAX_ROWS], wide=True)
    return None


def _long_rows(data: bytes) -> _Table | None:
    return _table(data)


def sent_columns(data: bytes) -> dict[str, int]:
    table = _table(data)
    return table.columns if table else {}


def cashflow_kind(data: bytes) -> str | None:
    """"cashflow" when the table is a statement of cash lines that names opening and closing cash (or says it is a cash flow)."""
    table = _table(data)
    if table is None:
        return None
    roles, says = Counter(), False
    for number, row, _ in table.body[:400]:
        account = row[table.columns["account"]] if len(row) > table.columns["account"] else ""
        roles[role_of(account)] += 1
        if not table.wide and "statement" in table.columns and len(row) > table.columns["statement"] and "cash flow" in norm(row[table.columns["statement"]]):
            says = True
    if says and roles["opening"] + roles["closing"] + roles["operating"] > 0:
        return "cashflow"
    return "cashflow" if roles["opening"] and roles["closing"] else None


def read_cashflow(data: bytes) -> CashFlowResult:
    table = _table(data)
    if table is None:
        return _refuse("Solwise could not find a table with a period, an account and an amount column, or a column for each month.")
    cols = table.columns
    result = CashFlowResult(columns={f: table.headings[i] for f, i in cols.items() if i < len(table.headings)})
    if table.wide:
        result.columns = {"account": table.headings[0], "months": ", ".join(table.headings[i] for f, i in cols.items() if f != "account")}
    result.unread = [h for i, h in enumerate(table.headings) if i not in cols.values() and h.strip()]
    body = table.body

    def cell(row: list[str], field_: str) -> str:
        i = cols.get(field_)
        return row[i].strip() if i is not None and i < len(row) else ""

    scales = Counter()
    for _, row, _w in body:
        s = parse_unit_scale(cell(row, "units")) if cell(row, "units") else None
        if s:
            scales[s] += 1
    currencies = Counter(cell(r, "currency").upper() for _, r, _w in body if cell(r, "currency"))
    result.currency = currencies.most_common(1)[0][0] if currencies else None
    result.units_stated = bool(scales)
    majority_scale = scales.most_common(1)[0][0] if scales else None
    for number, row, wide_cell in body:
        account = cell(row, "account")
        if not account:
            continue
        scale_text = cell(row, "units")
        scale = parse_unit_scale(scale_text) if scale_text else None
        raw_period, amount_text = (wide_cell[0], row[wide_cell[1]].strip()) if wide_cell else (cell(row, "period"), cell(row, "amount"))
        result.rows.append(CashRow(number, month_of(raw_period), raw_period, account, role_of(account),
                                   read_amount(amount_text), scale, cell(row, "currency").upper()))
    if not any(r.role in ("opening", "closing") or r.role in MOVEMENTS and r.role != "other" for r in result.rows):
        return _refuse("This looks like a table of accounts, but none of them are cash lines (opening cash, closing cash or cash movements).")
    result.notes.append(f"Units: {'declared on each row' if majority_scale else 'not stated, so amounts are read as whole currency units'}.")
    return result


def _fmt(value: Decimal | str | None) -> str:
    return "unknown" if value is None else f"{Decimal(value):,.0f}"


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def analyze_cashflow(result: CashFlowResult) -> dict[str, Any]:
    flags: list[dict[str, Any]] = []
    notes = list(result.notes)

    def flag(code: str, text: str, rows: list[int], period: str | None = None) -> None:
        flags.append({"code": code, "text": text, "rows": rows, "period": period})

    scales = Counter(r.scale for r in result.rows if r.scale)
    majority = scales.most_common(1)[0][0] if scales else 1
    usable: list[CashRow] = []
    for r in result.rows:
        if r.period is None:
            flag("bad_period", f"Row {r.row}: \"{r.raw_period}\" is not a real month, so \"{r.account}\" was left out.", [r.row])
        elif result.currency and r.currency and r.currency != result.currency:
            flag("other_currency", f"Row {r.row}: \"{r.account}\" is in {r.currency} but the file is in {result.currency}. Solwise never converts, so it was left out.", [r.row], r.period)
        else:
            usable.append(r)
    seen: dict[tuple[str, str], CashRow] = {}
    unique: list[CashRow] = []
    conflicts: set[tuple[str, str]] = set()
    for r in usable:
        key = (r.period or "", norm(r.account))
        if key in seen:
            first = seen[key]
            if first.amount == r.amount and first.scale == r.scale:
                flag("duplicate_row", f"Row {r.row} repeats row {first.row} (\"{r.account}\", {r.period}). It was counted once.", [r.row], r.period)
            else:
                conflicts.add(key)
                flag("conflicting_rows", f"Rows {first.row} and {r.row} both state \"{r.account}\" for {r.period} with different amounts, so that figure is unknown.", [first.row, r.row], r.period)
            continue
        seen[key] = r
        unique.append(r)

    by_month: dict[str, list[CashRow]] = defaultdict(list)
    for r in unique:
        by_month[r.period or ""].append(r)
    out_months: list[dict[str, Any]] = []
    for period in sorted(by_month):
        for r in by_month[period]:
            if (period, norm(r.account)) in conflicts:
                continue
            if r.amount.kind != "number" or r.amount.value is None:
                flag("amount_unknown", f"Row {r.row}: \"{r.account}\" for {period} has no usable amount. It is unknown, not zero.", [r.row], period)
            elif r.scale and r.scale != majority:
                notes.append(f"Row {r.row} is declared in {'thousands' if r.scale == 1000 else 'millions' if r.scale == 1_000_000 else 'whole units'}: "
                             f"{_fmt(r.amount.value)} was read as {_fmt(r.amount.value * r.scale)}.")
        month = _month(period, by_month[period], conflicts, majority)
        out_months.append(month)
    # rows left out for another currency make that month's role unknown
    for f in flags:
        if f["code"] == "other_currency" and f["period"]:
            for m in out_months:
                if m["period"] == f["period"]:
                    role = next((r.role for r in result.rows if r.row == f["rows"][0]), "other")
                    if role in MOVEMENTS:
                        m[role] = None
                        m["left_out"] = True
    for m in out_months:
        _settle(m, flags)
    for prev, cur in zip(out_months, out_months[1:]):
        if prev["closing"] is not None and cur["opening"] is not None and Decimal(prev["closing"]) != Decimal(cur["opening"]):
            flag("chain_break", f"{cur['period']} opens with {_fmt(cur['opening'])} but {prev['period']} closed with {_fmt(prev['closing'])}.", [], cur["period"])
    opening = next((m["opening"] for m in out_months if m["opening"] is not None), None)
    closing = next((m["closing"] for m in reversed(out_months) if m["closing"] is not None), None)
    analysis = {"months": out_months, "flags": flags, "notes": notes, "unread": result.unread, "opening_cash": opening, "closing_cash": closing,
                "as_of": out_months[-1]["period"] if out_months else "", "currency_in_file": result.currency}
    analysis["findings"] = _findings(analysis)
    return analysis


def _month(period: str, rows: list[CashRow], conflicts: set[tuple[str, str]], majority: int) -> dict[str, Any]:
    month: dict[str, Any] = {"period": period, "opening": None, "closing": None, "operating": None, "investing": None, "financing": None,
                             "other": None, "net_stated": None, "rows": [r.row for r in rows], "left_out": False}
    for role in ("opening", "closing", "net", "operating", "investing", "financing", "other"):
        members = [r for r in rows if r.role == role]
        if not members:
            continue
        total, known = Decimal(0), True
        for r in members:
            if (period, norm(r.account)) in conflicts or r.amount.kind != "number" or r.amount.value is None:
                known = False
            else:
                total += r.amount.value * (r.scale or majority)
        month["net_stated" if role == "net" else role] = _money(total) if known else None
        month.setdefault("_present", set()).add(role)
    return month


def _settle(m: dict[str, Any], flags: list[dict[str, Any]]) -> None:
    present = m.pop("_present", set())
    movements = [m[r] for r in MOVEMENTS if r in present]
    if m["opening"] is None or m["closing"] is None or any(v is None for v in movements) or m.get("left_out"):
        m.update(status="incomplete", calc_closing=None, difference=None)
        return
    calc = Decimal(m["opening"]) + sum((Decimal(v) for v in movements), Decimal(0))
    diff = Decimal(m["closing"]) - calc
    m.update(calc_closing=_money(calc), difference=_money(diff), status="balanced" if diff == 0 else "difference")
    if diff != 0:
        flags.append({"code": "does_not_add_up", "period": m["period"], "rows": [], "text":
                      f"{m['period']}: opening {_fmt(m['opening'])} plus the movements gives {_fmt(calc)}, but closing cash is stated as "
                      f"{_fmt(m['closing'])} ({_fmt(diff)} apart)."})


def _findings(a: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    flags = a["flags"]
    bad = [m for m in a["months"] if m["status"] == "difference"]
    if bad:
        m = bad[0]
        out.append({"finding": f"{len(bad)} month{'s' if len(bad) != 1 else ''} of cash does not add up.",
                    "evidence": next(f["text"] for f in flags if f["code"] == "does_not_add_up"),
                    "impact": "Either a cash movement is missing or mistyped, or the closing cash is. Until it adds up, the closing cash cannot be trusted.",
                    "next_action": f"Check the bank statement for {m['period']} and add the missing movement or correct the closing cash.",
                    "uncertainty": "Solwise adds only the lines in your file; it cannot see what is missing."})
    chain = [f for f in flags if f["code"] == "chain_break"]
    if chain:
        out.append({"finding": "A month does not open with the cash the month before closed with.", "evidence": chain[0]["text"],
                    "impact": "Cash cannot appear or vanish between months, so one of the two figures is wrong.",
                    "next_action": "Find which of the two is right on the bank statement and correct the other.",
                    "uncertainty": "Solwise does not know which of the two figures is the right one."})
    incomplete = [m for m in a["months"] if m["status"] == "incomplete"]
    if incomplete:
        out.append({"finding": f"{len(incomplete)} month{'s' if len(incomplete) != 1 else ''} could not be checked because a figure is missing or left out.",
                    "evidence": "; ".join(f["text"] for f in flags if f["code"] in ("amount_unknown", "other_currency", "conflicting_rows"))[:400] or "A figure is missing.",
                    "impact": "A missing figure is not zero, so these months neither add up nor fail to.",
                    "next_action": "Fill in the blank amounts and keep one currency, then upload the file again.",
                    "uncertainty": "Unknown amounts could be any size."})
    for code, title, impact, action in (
            ("bad_period", "A row has a month that does not exist.", "That row is left out, so the month it should belong to may be short of a figure.", "Correct the month and upload again."),
            ("duplicate_row", "A row appears twice.", "It was counted once, so totals here are right, but any other tool reading this file may count it twice.",
             "Delete the repeated row in your file.")):
        hit = [f for f in flags if f["code"] == code]
        if hit:
            out.append({"finding": title, "evidence": hit[0]["text"], "impact": impact, "next_action": action,
                        "uncertainty": "Solwise cannot tell which version you meant if they differ."})
    if not out and a["months"]:
        out.append({"finding": "Every month adds up and each month opens where the last one closed.", "evidence": f"{len(a['months'])} months checked from the stated lines.",
                    "impact": "The cash story in this file is internally consistent.", "next_action": "Compare the latest closing cash to your bank balance.",
                    "uncertainty": "Consistent does not prove the figures match your bank."})
    return out
