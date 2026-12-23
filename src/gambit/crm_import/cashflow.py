"""A cash flow statement read back exactly as stated, then checked period by period.

Each period: opening cash + the movements = closing cash, and one period's closing cash is the next period's opening cash. Nothing is
guessed: a blank or "tbc" amount is UNKNOWN (never zero); a row in another currency is left out (never converted); a row that
declares its own units is scaled by that declaration and the owner is told; a period that is not a real month, quarter or year is left
out and named; an identical repeated row is counted once and named. Offline and deterministic. A cash flow is not a profit and loss.

Structure (2026-10-19): a standard statement has section headings ("Cash flows from operating activities") and subtotals ("Net cash
provided by operating activities"). A line under a section heading belongs to that section; a subtotal closes the lines above it that no
heading placed. A subtotal is CHECKED against its lines and never added on top of them; when a section has no lines of its own, its one
stated figure is the section. A stated net change is checked against the sections and against opening and closing cash. Columns for a
budget, a forecast, a variance, year to date or a total are not periods and are never added."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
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
_QUARTER = re.compile(r"^(?:Q([1-4])[ -]?(\d{4})|(\d{4})[ -]?Q([1-4]))$", re.IGNORECASE)
_YEAR = re.compile(r"^(FY ?)?((?:19|20)\d\d)$", re.IGNORECASE)
_YEAR_ENDED = re.compile(r"^(?:for the )?(?:year|12 months|twelve months|fiscal year) end(?:ed|ing)\b.*?((?:19|20)\d\d)$", re.IGNORECASE)
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# Column headings that are never a period of actual cash: shown to the owner as not used, never added.
_NOT_A_PERIOD = re.compile(r"\b(budget|forecast|plan|target|variance|var|ytd|year to date|total|cumulative|change|%)\b|%", re.IGNORECASE)
_ROLE_WORDS = (
    ("opening", ("opening cash", "opening balance", "beginning cash", "beginning balance", "cash at start", "cash at beginning", "starting cash")),
    ("closing", ("closing cash", "closing balance", "ending cash", "ending balance", "cash at end", "cash at close")),
    ("net", ("net change", "net cash flow", "net movement")),
    ("operating", ("operations", "operating", "operational")),
    ("investing", ("equipment", "capex", "capital expenditure", "purchase of", "asset purchase", "investment", "investing", "sale of equipment")),
    ("financing", ("loan", "borrowing", "repayment", "owner contribution", "owner draw", "owner distribution", "dividend", "equity",
                   "capital contribution", "drawings", "financing", "interest paid")),
)
_FX = re.compile(r"\b(exchange rate|foreign exchange|fx|currency translation|translation difference)")
_NET_CHANGE = re.compile(r"^net (increase|decrease|change|movement)\b")
_CASH_EDGE_START = re.compile(r"\b(beginning|start|opening)\b")
_CASH_EDGE_END = re.compile(r"\b(end|ending|closing|close)\b")
_SECTION_WORDS = {"operating": ("operating", "operations"), "investing": ("investing",), "financing": ("financing",)}
_SECTION_HEADING = re.compile(r"^(?:cash flows? (?:from|used in|provided by|(?:from|used in) or provided by) )?(operating|investing|financing)"
                              r"(?: activities)?$|^cash flows? from operations$")
_SUBTOTAL = re.compile(r"^(?:net cash|total cash|net cash flows?|cash (?:generated|provided|used|from))\b.*\b(operating|operations|investing|financing)\b"
                       r"|^total\b.*\b(operating|investing|financing) activities\b")   # never "Total operating expenses" (a P&L line)
MOVEMENTS = ("operating", "investing", "financing", "fx", "other")
MAX_ROWS = 5000


def role_of(account: str) -> str:
    key = norm(account)
    if "cash" in key or "balance" in key:
        if _CASH_EDGE_START.search(key) and not _SUBTOTAL.match(key):
            return "opening"
        if _CASH_EDGE_END.search(key) and not _SUBTOTAL.match(key):
            return "closing"
    if _NET_CHANGE.match(key) and ("cash" in key or len(key.split()) <= 3):
        return "net"
    if _FX.search(key):
        return "fx"
    for role, words in _ROLE_WORDS:
        if any(w in key for w in words):
            return role
    return "other"


def section_heading(account: str) -> str | None:
    """'operating' for "Cash flows from operating activities" (a line that names a section and nothing else)."""
    m = _SECTION_HEADING.match(norm(account))
    if m is None:
        return None
    return m.group(1) or "operating"


def subtotal_section(account: str) -> str | None:
    """'operating' for "Net cash provided by operating activities", "Cash generated from operations" and the like."""
    m = _SUBTOTAL.match(norm(account))
    if m is None:
        return None
    word = m.group(1) or m.group(2)
    return "operating" if word == "operations" else word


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


def period_of(text: str) -> str | None:
    """A real month ('2026-01'), quarter ('2026-Q1') or year ('2025', 'FY2025'); None for anything else."""
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if month := month_of(raw):
        return month
    if m := _QUARTER.match(raw):
        quarter, year = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        return f"{year}-Q{quarter}"
    if m := _YEAR.match(raw):
        return f"FY{m.group(2)}" if m.group(1) else m.group(2)
    if m := _YEAR_ENDED.match(raw):
        return m.group(1)
    return None


def period_key(period: str) -> tuple[int, int, int]:
    """Sort key: (year, last month of the period, granularity) so months, quarters and years each sort by time."""
    if m := re.fullmatch(r"(\d{4})-(\d{2})", period):
        return int(m.group(1)), int(m.group(2)), 0
    if m := re.fullmatch(r"(\d{4})-Q([1-4])", period):
        return int(m.group(1)), int(m.group(2)) * 3, 1
    if m := re.fullmatch(r"(?:FY)?(\d{4})", period):
        return int(m.group(1)), 12, 2
    return 0, 0, 3


def _granularity(period: str) -> int:
    return period_key(period)[2]


@dataclass(frozen=True, slots=True)
class CashRow:
    row: int
    period: str | None
    raw_period: str
    account: str
    role: str                 # opening | closing | net | fx | operating | investing | financing | other | subtotal
    amount: Amount
    scale: int | None
    currency: str
    section: str = ""         # for a subtotal: the section it totals
    placed_by: str = ""       # "heading" | "subtotal" | "" (keywords): how the line's section was decided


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
    columns: dict[str, int]          # field -> column index (long), or account + one entry per period column (wide)
    headings: list[str]
    body: list[tuple[int, list[str], tuple[str, int] | None]]   # (file row number, cells, (period heading, column) for a wide cell)
    wide: bool = False
    labels: list[tuple[int, str]] = field(default_factory=list)   # (file row number, label) of rows with a label and no figure
    skipped_columns: list[str] = field(default_factory=list)      # wide headings that are not periods (budget, YTD, total ...)
    title: str = ""                                                # text above the table (title rows), lower case


def _title_text(rows: list[list[str]], upto: int) -> str:
    return " ".join(c.strip() for r in rows[:upto] for c in r if c.strip()).casefold()


def _table(data: bytes) -> _Table | None:
    grid = read_rows(data)
    if grid is None:
        return None
    found = find_header(grid, SYNONYMS, REQUIRED)
    if found is not None:
        header, cols = found
        body, labels = [], []
        for n, r in enumerate(grid.rows[header + 1:], header + 2):
            if not any(c.strip() for c in r):
                continue
            period_cell = r[cols["period"]].strip() if cols["period"] < len(r) else ""
            amount_cell = r[cols["amount"]].strip() if cols["amount"] < len(r) else ""
            account_cell = r[cols["account"]].strip() if cols["account"] < len(r) else ""
            if account_cell and not period_cell and not amount_cell:
                labels.append((n, account_cell))     # a section heading in a long file: no period and no amount
                continue
            body.append((n, r, None))
        return _Table(cols, list(grid.rows[header]), body[:MAX_ROWS], labels=labels, title=_title_text(list(grid.rows), header))
    for h, row in enumerate(grid.rows[:30]):                      # wide: a label column and one column per period
        period_cols = [i for i, c in enumerate(row) if i > 0 and period_of(c) and not _NOT_A_PERIOD.search(c)]
        if not period_cols or (len(period_cols) < 2 and not _looks_like_statement(grid.rows, h)):
            continue
        skipped = [c.strip() for i, c in enumerate(row) if i > 0 and i not in period_cols and c.strip()]
        cols = {"account": 0, **{f"p{i}": i for i in period_cols}}
        body, labels = [], []
        for n, r in enumerate(grid.rows[h + 1:], h + 2):
            if not r or not r[0].strip():
                continue
            if not any(r[i].strip() for i in period_cols if i < len(r)):
                labels.append((n, r[0].strip()))
                continue
            body.extend((n, r, (row[i].strip(), i)) for i in period_cols if i < len(r))
        if not body:
            continue
        return _Table(cols, list(row), body[:MAX_ROWS], wide=True, labels=labels, skipped_columns=skipped,
                      title=_title_text(list(grid.rows), h))
    return None


def _looks_like_statement(rows: Any, header: int) -> bool:
    """A single-period column is enough when the text above says it is a cash flow statement, or a line below is one only a cash
    flow has (a section heading, a cash subtotal, or the net change in cash)."""
    if "cash flow" in _title_text(list(rows), header + 1):
        return True
    for row in list(rows)[header + 1:header + 200]:
        label = row[0] if row else ""
        if section_heading(label) or subtotal_section(label) or role_of(label) == "net":
            return True
    return False


def sent_columns(data: bytes) -> dict[str, int]:
    table = _table(data)
    return table.columns if table else {}


def cashflow_kind(data: bytes) -> str | None:
    """"cashflow" when the table is a statement of cash lines that names opening and closing cash, or says it is a cash flow and
    has cash flow sections or subtotals."""
    table = _table(data)
    if table is None:
        return None
    roles, says, structured = Counter(), "cash flow" in table.title, 0
    for number, row, _ in table.body[:400]:
        account = row[table.columns["account"]] if len(row) > table.columns["account"] else ""
        roles[role_of(account)] += 1
        structured += subtotal_section(account) is not None
        if not table.wide and "statement" in table.columns and len(row) > table.columns["statement"] and "cash flow" in norm(row[table.columns["statement"]]):
            says = True
    structured += sum(1 for _n, label in table.labels if section_heading(label))
    if says and roles["opening"] + roles["closing"] + roles["operating"] + structured > 0:
        return "cashflow"
    if structured:   # a cash subtotal ("Net cash from operating activities") or a cash flow section heading: only a cash flow has one
        return "cashflow"
    return "cashflow" if roles["opening"] and roles["closing"] else None


def _place(rows: list[CashRow], labels: list[tuple[int, str]]) -> list[CashRow]:
    """Decide each line's section from the statement's structure, period by period, in file order. A heading places the lines under
    it; a subtotal places the unplaced lines above it; a subtotal over lines of its section becomes role "subtotal" (checked, never
    added); a subtotal with no lines of its own is the section's figure."""
    out: dict[int, CashRow] = {}
    by_period: dict[str, list[tuple[int, int, Any]]] = defaultdict(list)
    for index, r in enumerate(rows):
        by_period[r.raw_period].append((r.row, 1, index))
    for raw in by_period:
        sequence = sorted(by_period[raw] + [(n, 0, label) for n, label in labels])
        section: str | None = None
        pending: list[int] = []
        members: dict[str, list[int]] = defaultdict(list)
        for _n, is_row, item in sequence:
            if not is_row:
                if (heading := section_heading(item)) is not None:
                    section, pending = heading, []
                continue
            r = rows[item]
            if r.role in ("opening", "closing", "net", "fx"):
                out[item] = r
                continue
            sub = subtotal_section(r.account)
            if sub is not None:
                for p in pending:
                    out[p] = replace(rows[p], role=sub, placed_by="subtotal")
                    members[sub].append(p)
                pending = []
                if members[sub]:
                    out[item] = replace(r, role="subtotal", section=sub)
                else:
                    out[item] = replace(r, role=sub)
                if section == sub:   # the subtotal closes its own section: lines after it are no longer in it
                    section = None
                continue
            if section is not None:
                out[item] = replace(r, role=section, placed_by="heading")
                members[section].append(item)
            else:
                out[item] = r
                pending.append(item)
                if r.role in _SECTION_WORDS:
                    members[r.role].append(item)
    return [out.get(i, r) for i, r in enumerate(rows)]


def read_cashflow(data: bytes) -> CashFlowResult:
    table = _table(data)
    if table is None:
        return _refuse("Solwise could not find a table with a period, an account and an amount column, or a column for each period.")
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
    rows: list[CashRow] = []
    for number, row, wide_cell in body:
        account = cell(row, "account")
        if not account:
            continue
        scale_text = cell(row, "units")
        scale = parse_unit_scale(scale_text) if scale_text else None
        raw_period, amount_text = (wide_cell[0], row[wide_cell[1]].strip()) if wide_cell else (cell(row, "period"), cell(row, "amount"))
        rows.append(CashRow(number, period_of(raw_period), raw_period, account, role_of(account),
                            read_amount(amount_text), scale, cell(row, "currency").upper()))
    result.rows = _place(rows, table.labels)
    if not any(r.role in ("opening", "closing", "subtotal", "net") or r.role in MOVEMENTS and r.role != "other" for r in result.rows):
        return _refuse("This looks like a table of accounts, but none of them are cash lines (opening cash, closing cash or cash movements).")
    result.notes.append(f"Units: {'declared on each row' if majority_scale else 'not stated, so amounts are read as whole currency units'}.")
    for heading in table.skipped_columns:
        if _NOT_A_PERIOD.search(heading):
            result.notes.append(f'The column "{heading}" is a budget, forecast, variance, year-to-date or total column, not a period of '
                                "actual cash, so it was not used.")
    return result


def _fmt(value: Decimal | str | None) -> str:
    """Whole units when that loses nothing, else to the cent: a difference of 0.50 is never said to be 0."""
    if value is None:
        return "unknown"
    amount = Decimal(value)
    return f"{amount:,.0f}" if amount == amount.to_integral_value() else f"{amount:,.2f}"


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def _line(r: CashRow) -> tuple[str, str, str]:
    """What makes two rows the same line: period, section and name. "Other" under operating and under investing are two lines. Only a
    section the statement itself shows (a heading or a subtotal) tells them apart, never a keyword (2026-12-22)."""
    return r.period or "", r.role if r.placed_by else "", norm(r.account)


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
            flag("bad_period", f"Row {r.row}: \"{r.raw_period}\" is not a real month, quarter or year, so \"{r.account}\" was left out.", [r.row])
        elif result.currency and r.currency and r.currency != result.currency:
            flag("other_currency", f"Row {r.row}: \"{r.account}\" is in {r.currency} but the file is in {result.currency}. Solwise never converts, so it was left out.", [r.row], r.period)
        else:
            usable.append(r)
    seen: dict[tuple[str, str, str], CashRow] = {}
    unique: list[CashRow] = []
    conflicts: set[tuple[str, str, str]] = set()
    for r in usable:
        key = _line(r)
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
    for period in sorted(by_month, key=period_key):
        for r in by_month[period]:
            if _line(r) in conflicts:
                continue
            if r.amount.kind != "number" or r.amount.value is None:
                if r.role != "subtotal":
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
        if _granularity(prev["period"]) != _granularity(cur["period"]):
            continue
        if prev["closing"] is not None and cur["opening"] is not None and Decimal(prev["closing"]) != Decimal(cur["opening"]):
            flag("chain_break", f"{cur['period']} opens with {_fmt(cur['opening'])} but {prev['period']} closed with {_fmt(prev['closing'])}.", [], cur["period"])
    opening = next((m["opening"] for m in out_months if m["opening"] is not None), None)
    closing = next((m["closing"] for m in reversed(out_months) if m["closing"] is not None), None)
    analysis = {"months": out_months, "flags": flags, "notes": notes, "unread": result.unread, "opening_cash": opening, "closing_cash": closing,
                "as_of": out_months[-1]["period"] if out_months else "", "currency_in_file": result.currency}
    analysis["findings"] = _findings(analysis)
    return analysis


def _month(period: str, rows: list[CashRow], conflicts: set[tuple[str, str, str]], majority: int) -> dict[str, Any]:
    month: dict[str, Any] = {"period": period, "opening": None, "closing": None, "operating": None, "investing": None, "financing": None,
                             "fx": None, "other": None, "net_stated": None, "rows": [r.row for r in rows], "left_out": False, "subtotals": []}

    def value_of(r: CashRow) -> Decimal | None:
        if _line(r) in conflicts or r.amount.kind != "number" or r.amount.value is None:
            return None
        return r.amount.value * (r.scale or majority)

    for role in ("opening", "closing", "net", *MOVEMENTS):
        members = [r for r in rows if r.role == role]
        if not members:
            continue
        values = [value_of(r) for r in members]
        known = all(v is not None for v in values)
        month["net_stated" if role == "net" else role] = _money(sum(values, Decimal(0))) if known else None
        month.setdefault("_present", set()).add(role)
    for r in rows:
        if r.role != "subtotal":
            continue
        lines = [x for x in rows if x.role == r.section and x.row < r.row]
        stated = value_of(r)
        values = [value_of(x) for x in lines]
        computed = sum(values, Decimal(0)) if all(v is not None for v in values) else None
        month["subtotals"].append({"row": r.row, "label": r.account, "section": r.section, "stated": _money(stated) if stated is not None else None,
                                   "lines": [x.row for x in lines], "computed": _money(computed) if computed is not None else None,
                                   "status": "unverifiable" if stated is None or computed is None else "agrees" if stated == computed else "differs"})
    return month


def _settle(m: dict[str, Any], flags: list[dict[str, Any]]) -> None:
    present = m.pop("_present", set())
    movements = [m[r] for r in MOVEMENTS if r in present]
    mismatch = False
    for s in m["subtotals"]:
        if s["status"] == "differs":
            mismatch = True
            flags.append({"code": "subtotal_mismatch", "period": m["period"], "rows": [s["row"], *s["lines"]], "text":
                          f"{m['period']}: \"{s['label']}\" is stated as {_fmt(s['stated'])} but its lines add up to {_fmt(s['computed'])} "
                          f"({_fmt(Decimal(s['stated']) - Decimal(s['computed']))} apart). Solwise uses neither until the file is corrected."})
            m[s["section"]] = None
    movements_known = bool(movements) and all(v is not None for v in movements) and not mismatch and not m.get("left_out")
    total_moved = sum((Decimal(v) for v in movements), Decimal(0)) if movements_known else None
    m["net_check"] = None
    if m["net_stated"] is not None and total_moved is not None:
        if Decimal(m["net_stated"]) == total_moved:
            m["net_check"] = "agrees"
        else:
            m["net_check"] = "differs"
            flags.append({"code": "net_mismatch", "period": m["period"], "rows": [], "text":
                          f"{m['period']}: the stated net change in cash is {_fmt(m['net_stated'])} but the sections add up to {_fmt(total_moved)}."})
    if m["opening"] is None or m["closing"] is None or total_moved is None:
        m.update(calc_closing=None, difference=None)
        if mismatch or m["net_check"] == "differs":
            m["status"] = "difference"
        elif (m["opening"] is None and m["closing"] is None and total_moved is not None
              and (m["net_check"] == "agrees" or any(s["status"] == "agrees" for s in m["subtotals"]))):
            m["status"] = "partial_check"
        else:
            m["status"] = "incomplete"
        return
    calc = Decimal(m["opening"]) + total_moved
    diff = Decimal(m["closing"]) - calc
    m.update(calc_closing=_money(calc), difference=_money(diff))
    m["status"] = "balanced" if diff == 0 and m["net_check"] != "differs" else "difference"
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
        first = next(f["text"] for f in flags if f["code"] in ("does_not_add_up", "subtotal_mismatch", "net_mismatch"))
        out.append({"finding": f"{len(bad)} period{'s' if len(bad) != 1 else ''} of cash {'do' if len(bad) != 1 else 'does'} not add up.",
                    "evidence": first,
                    "impact": "Either a cash movement is missing or mistyped, or a stated total is. Until it adds up, the closing cash cannot be trusted.",
                    "next_action": f"Check the bank statement for {m['period']} and add the missing movement or correct the stated total.",
                    "uncertainty": "Solwise adds only the lines in your file; it cannot see what is missing."})
    chain = [f for f in flags if f["code"] == "chain_break"]
    if chain:
        out.append({"finding": "A period does not open with the cash the period before closed with.", "evidence": chain[0]["text"],
                    "impact": "Cash cannot appear or vanish between periods, so one of the two figures is wrong.",
                    "next_action": "Find which of the two is right on the bank statement and correct the other.",
                    "uncertainty": "Solwise does not know which of the two figures is the right one."})
    partial = [m for m in a["months"] if m["status"] == "partial_check"]
    if partial:
        out.append({"finding": "The sections add up, but opening and closing cash are not in your file.",
                    "evidence": f"{len(partial)} period{'s' if len(partial) != 1 else ''}: the stated subtotals and net change agree with their lines.",
                    "impact": "Solwise can say the statement is internally consistent, not that it matches your cash balance.",
                    "next_action": "Compare the net change with the movement on your bank statements for the same period.",
                    "uncertainty": "Without opening and closing cash, a missing movement would not be noticed."})
    incomplete = [m for m in a["months"] if m["status"] == "incomplete"]
    if incomplete:
        out.append({"finding": f"{len(incomplete)} period{'s' if len(incomplete) != 1 else ''} could not be checked because a figure is missing or left out.",
                    "evidence": "; ".join(f["text"] for f in flags if f["code"] in ("amount_unknown", "other_currency", "conflicting_rows"))[:400] or "A figure is missing.",
                    "impact": "A missing figure is not zero, so these periods neither add up nor fail to.",
                    "next_action": "Fill in the blank amounts and keep one currency, then upload the file again.",
                    "uncertainty": "Unknown amounts could be any size."})
    for code, title, impact, action in (
            ("bad_period", "A row has a period that does not exist.", "That row is left out, so the period it should belong to may be short of a figure.", "Correct the period and upload again."),
            ("duplicate_row", "A row appears twice.", "It was counted once, so totals here are right, but any other tool reading this file may count it twice.",
             "Delete the repeated row in your file.")):
        hit = [f for f in flags if f["code"] == code]
        if hit:
            out.append({"finding": title, "evidence": hit[0]["text"], "impact": impact, "next_action": action,
                        "uncertainty": "Solwise cannot tell which version you meant if they differ."})
    if not out and a["months"]:
        out.append({"finding": "Every period adds up and each period opens where the last one closed.", "evidence": f"{len(a['months'])} periods checked from the stated lines.",
                    "impact": "The cash story in this file is internally consistent.", "next_action": "Compare the latest closing cash to your bank balance.",
                    "uncertainty": "Consistent does not prove the figures match your bank."})
    return out
