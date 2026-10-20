"""Read a balance sheet file into lines, one value per as-at date. No arithmetic beyond scaling.

Reuses the P&L importer's grid reader and cell parsers (read only). Reads locale, units, currency
and basis only where the file states them; otherwise asks. A blank is unknown, never zero.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import replace
from decimal import Decimal

from gambit.assumptions import Assumption, units_assumption
from gambit.books_import.contracts import ImportLimits
from gambit.books_import.grid import DELIMITERS, Grid, GridError, decode, grid_from_rows, read_grid
from gambit.books_import.labels import is_account_code
from gambit.books_import.values import basis_signal, infer_date_order, parse_amount_cell, parse_date, unit_signal

from .engine import _STATED_SECTION
from .model import (
    ROW_CHOICES,
    SECTION_LABELS,
    SECTIONS,
    BalanceOptions,
    BalanceReject,
    Ignored,
    Issue,
    Line,
    Question,
    Statement,
    Value,
)

_NUMERIC_DATE = re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}\b")
_CURRENCY_CODES = re.compile(r"\b(USD|EUR|GBP|CAD|AUD|NZD|JPY|CHF|CNY|INR|MXN|SGD|HKD)\b")
_THOUSANDS = re.compile(r"\bthousands?\b|\(\s*[a-z]{3}\s*000\s*\)")
_MILLIONS = re.compile(r"\bmillions?\b")
_ACTUAL = re.compile(r"\b(?:whole|actual|full)\s+(?:dollars?|euros?|pounds?|units?|currency)\b|\bin\s+(?:dollars|euros|pounds)\b")
_DECIMAL_COMMA = re.compile(r"decimal comma")
_BALANCE_SHEET_TITLE = re.compile(r"balance sheet|financial position")
_ARTIFACT = re.compile(r"page \d+ of \d+|simulated|fictional|report generated|generated on")
_CHECK_ROW = re.compile(r"\b(?:balance|balancing|control) check\b|\bcheck must\b|\bmust (?:be|equal)? ?0\b|^check\b|^difference\b|^out of balance\b")
_NET_SUBTOTAL = re.compile(r"^net (?!income|profit|loss|earnings)\w")
_PAGE = re.compile(r"page \d+ of \d+")

_LABEL_HEADERS = frozenset({"account", "description", "name", "account name", "line item", "details", "item"})
_CODE_HEADERS = frozenset({"code", "account code", "acct", "no", "account no", "account number"})

# heading key -> (side, section); section None means "a heading that is not itself a section"
_HEADINGS: dict[str, tuple[str, str | None]] = {
    "assets": ("asset", None),
    "current assets": ("asset", "current_asset"),
    "non current assets": ("asset", "non_current_asset"),
    "fixed assets": ("asset", "non_current_asset"),
    "long term assets": ("asset", "non_current_asset"),
    "liabilities": ("liability", None),
    "liabilities and equity": ("liability", None),
    "liabilities and shareholders equity": ("liability", None),
    "liabilities and owners equity": ("liability", None),
    "current liabilities": ("liability", "current_liability"),
    "non current liabilities": ("liability", "non_current_liability"),
    "long term liabilities": ("liability", "non_current_liability"),
    "equity": ("equity", "equity"),
    "shareholders equity": ("equity", "equity"),
    "owners equity": ("equity", "equity"),
    # 2026-10-19 (owner's HarborPine balance sheets): more everyday names for the equity heading
    "owner equity": ("equity", "equity"),
    "members equity": ("equity", "equity"),
    "member equity": ("equity", "equity"),
    "partners equity": ("equity", "equity"),
    "partners capital": ("equity", "equity"),
    "shareholders funds": ("equity", "equity"),
    "net assets": ("equity", "equity"),
    "stockholders equity": ("equity", "equity"),
    "capital and reserves": ("equity", "equity"),
}

_TOTALS = {
    "total current assets": "total_current_assets",
    "total non current assets": "total_non_current_assets",
    "total fixed assets": "total_non_current_assets",
    "total long term assets": "total_non_current_assets",
    "total assets": "total_assets",
    "total current liabilities": "total_current_liabilities",
    "total non current liabilities": "total_non_current_liabilities",
    "total long term liabilities": "total_non_current_liabilities",
    "total liabilities": "total_liabilities",
    "total equity": "total_equity",
    "total shareholders equity": "total_equity",
    "total owners equity": "total_equity",
    "total stockholders equity": "total_equity",
    "total liabilities and equity": "total_liabilities_and_equity",
    "total liabilities and shareholders equity": "total_liabilities_and_equity",
}
_SECTION_TOTALS = frozenset(
    {"total_current_assets", "total_non_current_assets", "total_current_liabilities", "total_non_current_liabilities"}
)


_TYPE_HEADERS = frozenset({"type", "account type", "class", "classification", "category", "nature"})
_TYPE_SIDE = {"asset": "asset", "assets": "asset", "contra asset": "asset", "liability": "liability", "liabilities": "liability",
              "contra liability": "liability", "equity": "equity", "capital": "equity"}
# Plain account names that sit in one part of every balance sheet. Used only when the file gives no heading or subtotal for the line,
# said to the owner, and checked against the sheet's own totals. A name that is not here is asked about, never guessed.
_NAME_RULES = (
    ("equity", ("owner capital", "owners capital", "owner equity", "retained earnings", "common stock", "share capital", "capital stock",
                "drawings", "owner draw", "owners draw", "current year earnings", "paid in capital", "reserves")),
    ("current_liability", ("accounts payable", "trade payable", "trade creditors", "credit card", "sales tax payable", "vat payable", "gst payable",
                          "payroll liabilit", "accrued", "wages payable", "income tax payable", "deferred revenue", "customer deposits")),
    ("current_asset", ("cash", "bank", "accounts receivable", "trade debtors", "inventory", "stock on hand", "prepaid", "undeposited funds",
                       "receivable")),
    ("non_current_asset", ("accumulated depreciation", "accumulated amortization", "equipment", "property", "vehicle", "furniture", "land",
                           "building", "goodwill", "intangible", "leasehold", "machinery", "fixed asset")),
)


def _section_side(section: str) -> str:
    return "equity" if section == "equity" else section.rsplit("_", 1)[1]


def _name_section(label_key: str, side: str | None) -> str | None:
    if side == "liability" and ("non current" in label_key or "long term" in label_key or "mortgage" in label_key):
        return "non_current_liability"
    if side == "asset" and ("non current" in label_key or "long term" in label_key):
        return "non_current_asset"
    for section, words in _NAME_RULES:
        # 2026-10-19: under an ASSETS heading the side is "asset" and the sections are current_asset / non_current_asset; the old
        # test (section.startswith(side)) never matched them, so every asset line under such a heading became a question.
        if side is not None and _section_side(section) != side:
            continue
        if any(w in label_key for w in words):
            return section
    return None


def _structural_sections(rows: tuple[tuple[str, ...], ...], start: int, label_col: int, date_cols: list[int]) -> dict[int, str]:
    """Rows above a 'total current assets' row are current assets; rows between it and 'total assets' are non-current (1-based row numbers)."""
    keys = {i: _key(rows[i][label_col]) for i in range(start, len(rows)) if label_col < len(rows[i])}
    tca = next((i for i, k in keys.items() if k == "total current assets"), None)
    ta = next((i for i, k in keys.items() if k in ("total assets", "total non current assets", "total fixed assets") and (tca is None or i > tca)), None)
    found: dict[int, str] = {}
    if tca is None:
        return found
    for i in range(start, tca):
        if keys.get(i) and not keys[i].startswith("total") and any(rows[i][j].strip() for j in date_cols):
            found[i + 1] = "current_asset"
    if ta is not None:
        for i in range(tca + 1, ta):
            if keys.get(i) and not keys[i].startswith("total") and any(rows[i][j].strip() for j in date_cols):
                found[i + 1] = "non_current_asset"
    return found


def _net_subtotals(lines: list[Line], issues: list[Issue]) -> list[Line]:
    """2026-10-19: "Net property and equipment" printed after its own lines (cost, less accumulated depreciation) is a subtotal of
    them, not one more asset. A detail line whose name starts with "Net" becomes a checked subtotal only when, on every date, it
    equals the sum of the two or more detail lines of its section directly above it; otherwise it stays a line."""
    out = list(lines)
    for index, item in enumerate(out):
        if item.role != "detail" or not _NET_SUBTOTAL.match(_key(item.label)):
            continue
        group: list[Line] = []
        for earlier in reversed(out[:index]):
            if earlier.role != "detail" or earlier.section != item.section:
                break
            group.insert(0, earlier)
        if len(group) < 2 or any(v.kind != "number" for v in item.values):
            continue
        sums = []
        for k in range(len(item.values)):
            values = [g.values[k] for g in group]
            if any(v.kind not in ("number", "not_applicable") for v in values):
                break
            sums.append(sum((v.amount for v in values if v.kind == "number"), Decimal(0)))
        else:
            if all(s == v.amount for s, v in zip(sums, item.values)):
                out[index] = Line(item.row, item.code, item.label, "total", None, item.values, f"group:{_key(item.label)}",
                                  tuple(g.row for g in group), item.notes + ("Read as the subtotal of the lines above it.",), item.source_rows)
                issues.append(Issue("NET_SUBTOTAL", "info", f'Row {item.row} "{item.label}" equals the lines above it on every date, so it is '
                                    "read as their subtotal and not added again.", item.row))
    return out


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace(" ", " ")).strip()


def _key(text: str) -> str:
    t = _clean(text).casefold().replace("&", " and ").replace("'", "").replace("’", "")
    t = re.sub(r"[\-‐-―:]+", " ", t)
    t = t.replace("noncurrent", "non current")
    return re.sub(r"\s+", " ", t).strip()


def _unit(text: str) -> int | None:
    lowered = text.casefold()
    if _MILLIONS.search(lowered):
        return 1_000_000
    if unit_signal(text) == 1_000_000:
        return 1_000_000
    if _THOUSANDS.search(lowered) or unit_signal(text) == 1000:
        return 1000
    if _ACTUAL.search(lowered):
        return 1
    return None


def _currency(text: str) -> str | None:
    codes = set(_CURRENCY_CODES.findall(text))
    if not codes:
        signs = {code for sign, code in (("€", "EUR"), ("£", "GBP")) if sign in text}
        return signs.pop() if len(signs) == 1 else None
    return codes.pop() if len(codes) == 1 else None


def _decomma(text: str) -> str:
    return text.replace(".", "").replace(",", ".")


def _find_header(rows: tuple[tuple[str, ...], ...], scan: int) -> tuple[int, list[int]] | None:
    for index, row in enumerate(rows[:scan]):
        columns = [j for j, cell in enumerate(row) if j >= 1 and cell.strip() and parse_date(cell) is not None]
        if columns:
            return index, columns
    return None


_AS_OF = re.compile(r"(?i)^\s*as\s+(?:of|at)\s+(.+?)\s*$")
_GENERIC_VALUE_HEADINGS = frozenset({"total", "amount", "balance", "value", "amount (usd)"})


def _title_dated(rows: tuple[tuple[str, ...], ...]) -> tuple[tuple[tuple[str, ...], ...], str] | None:
    """Step 7 (2026-10-14): no column is headed with a date, but exactly one line above the table says "As of <date>"
    (one unambiguous date) and the table has exactly one value column headed with a generic word such as "Total". Then
    that column is at that date: its heading is replaced by the title's date text. Anything less certain returns None."""
    found: list[tuple[int, str]] = []
    for index, row in enumerate(rows[:30]):
        for cell in row:
            if (m := _AS_OF.match(cell)) is not None:
                found.append((index, m[1]))
    dates = {parsed.value for _, text in found if (parsed := parse_date(text)) is not None and parsed.value is not None}
    if len(found) != 1 or len(dates) != 1:
        return None
    title_row, title_text = found[0]
    for index in range(title_row + 1, min(len(rows), 30)):
        cells = [(j, c.strip()) for j, c in enumerate(rows[index]) if j >= 1 and c.strip()]
        if not cells:
            continue
        if len(cells) == 1 and cells[0][1].casefold() in _GENERIC_VALUE_HEADINGS:
            j = cells[0][0]
            changed = list(rows[index])
            changed[j] = title_text
            return rows[:index] + (tuple(changed),) + rows[index + 1:], title_text
        return None   # the first row of cells after the title is not a single generic heading: do not guess
    return None


_MONTH_HEADING = re.compile(r"^(\d{4})[-/](\d{1,2})(?:\s+(?:open|opening|close|closing|end|month end))?$|"
                            r"^([A-Za-z]{3,9})\.?[ -](\d{4})(?:\s+(?:open|opening|close|closing|end|month end))?$", re.IGNORECASE)
_MONTH_NAMES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _month_end(cell: str) -> str | None:
    """'2025-10' or 'Oct 2025' (optionally '... open') -> '2025-10-31'; None for anything else."""
    import calendar
    m = _MONTH_HEADING.match(cell.strip())
    if m is None:
        return None
    if m.group(1):
        year, month = int(m.group(1)), int(m.group(2))
    else:
        name = m.group(3)[:3].casefold()
        if name not in _MONTH_NAMES:
            return None
        year, month = int(m.group(4)), _MONTH_NAMES.index(name) + 1
    if not 1 <= month <= 12:
        return None
    return f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"


def _month_dated(rows: tuple[tuple[str, ...], ...]) -> tuple[tuple[tuple[str, ...], ...], list[str]] | None:
    """2026-10-19: no column is headed with a date, but one heading row names months (2025-10, Oct 2025). A balance at a month is
    the balance at the END of that month, so each heading is replaced by that month-end date and the owner is told. Needs two or more
    month headings on one row (a single stray month could be anything)."""
    for index, row in enumerate(rows[:30]):
        ends = {j: e for j, cell in enumerate(row) if j >= 1 and (e := _month_end(cell))}
        if len(ends) >= 2 and len(set(ends.values())) == len(ends):
            changed = tuple(ends.get(j, cell) for j, cell in enumerate(row))
            return rows[:index] + (changed,) + rows[index + 1:], [row[j].strip() for j in ends]
    return None


def _grid(data: bytes) -> Grid:
    """The shared reader's grid; if it finds no as-at header (a decimal comma can fool its delimiter
    guess), try the other delimiters and keep the first that does."""
    primary = read_grid(data)
    if _find_header(primary.rows, 30) is not None:
        return primary
    text, _ = decode(data, ImportLimits())
    for delimiter in DELIMITERS:
        if delimiter == primary.delimiter:
            continue
        try:
            records = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True))
            candidate = grid_from_rows(records)
        except (csv.Error, GridError):
            continue
        if _find_header(candidate.rows, 30) is not None:
            return candidate
    return primary


def read_statement(data: bytes, options: BalanceOptions | None = None) -> Statement:
    options = options or BalanceOptions()
    try:
        grid = _grid(data)
    except GridError as exc:
        raise BalanceReject(exc.code, exc.message) from None
    titled = monthly = None
    if _find_header(grid.rows, 30) is None and (titled := _title_dated(grid.rows)) is not None:
        grid = replace(grid, rows=titled[0])
    elif _find_header(grid.rows, 30) is None and (monthly := _month_dated(grid.rows)) is not None:
        grid = replace(grid, rows=monthly[0])
    statement = _read(grid, options)
    if monthly is not None:
        note = Issue("MONTH_END_FROM_MONTH", "info", f"The columns are headed with months ({', '.join(monthly[1][:3])}"
                     f"{' ...' if len(monthly[1]) > 3 else ''}), so each is read as the balance at the end of that month.")
        statement = replace(statement, issues=statement.issues + (note,))
    if titled is not None:
        note = Issue("DATE_FROM_TITLE", "info", f"No column is headed with a date, so the date was taken from the title "
                     f"“As of {titled[1]}” and applied to the one value column.")
        statement = replace(statement, issues=statement.issues + (note,))
    return statement


def _read(grid: Grid, options: BalanceOptions) -> Statement:
    rows = grid.rows
    found = _find_header(rows, 30)
    if found is None:
        raise BalanceReject(
            "NO_DATES", "We could not find a column headed with an as-at date (for example 30 Sep 2026), "
            "so this does not look like a balance sheet we can read."
        )
    header_index, date_cols = found
    header = rows[header_index]
    preamble_cells = [_clean(c) for row in rows[:header_index] for c in row if c.strip()]
    preamble = " ".join(preamble_cells)
    issues: list[Issue] = []
    questions: list[Question] = []

    # ---- signals the file states ----
    decimal_comma = bool(_DECIMAL_COMMA.search(preamble.casefold()))
    unit_scale = options.unit_scale if options.unit_scale is not None else _unit(preamble)
    currency = options.currency or _currency(preamble)
    basis = basis_signal(preamble) or "not recorded"
    assumed: list[Assumption] = []
    if unit_scale is None:   # 2026-10-15: whole units unless the file says otherwise; shown on the report, never asked
        body = " ".join(c for row in rows[header_index + 1:] for c in row)
        evidence = ("amounts are written with cents" if re.search(r"\d\.\d\d\b", body)
                    else "amounts have a currency sign" if re.search(r"[$£€]", body)
                    else "the file does not say thousands or millions")
        unit_scale = 1
        assumed.append(units_assumption(1, evidence))
    if currency is None:
        questions.append(Question("currency", "Which currency is this balance sheet in?", ("USD", "EUR", "GBP")))

    # ---- as-at dates ----
    numeric = _NUMERIC_DATE.findall(preamble) + [header[j] for j in date_cols]
    order = options.date_order
    if order is None:
        order, conflict = infer_date_order(numeric)
        if conflict:
            issues.append(Issue("DATE_ORDER_CONFLICT", "blocking", "The dates in this file contradict each other about day-first or month-first."))
    dates: list[str] = []
    asked_order = False
    kept_cols: list[int] = []
    for j in date_cols:
        parsed = parse_date(header[j], order)
        if parsed is None:
            continue
        if parsed.value is None:
            asked_order = True
            parsed_value = (parsed.by_order or {}).get("MDY")
        else:
            parsed_value = parsed.value
        if parsed_value is None:
            continue
        iso = parsed_value.isoformat()
        if iso in dates:
            issues.append(Issue("DUPLICATE_DATE", "blocking", f"The date {iso} appears in more than one column.", as_at=iso))
            continue
        dates.append(iso)
        kept_cols.append(j)
    if asked_order:
        questions.append(Question("date_order", "Are dates like 03/04/2026 written day first (3 April) or month first (4 March)?", ("DMY", "MDY")))
    if not dates:
        raise BalanceReject("NO_DATES", "We could not read a valid as-at date from the column headings.")
    date_cols = kept_cols

    # ---- column roles ----
    keys = [_key(c) for c in header]
    code_col = next((j for j, k in enumerate(keys) if j not in date_cols and k in _CODE_HEADERS), None)
    label_col = next((j for j, k in enumerate(keys) if j not in date_cols and k in _LABEL_HEADERS), None)
    if label_col is None:
        label_col = next(j for j in range(grid.width) if j not in date_cols and j != code_col)
    note_cols = [j for j in range(grid.width) if j not in date_cols and j not in (code_col, label_col)]
    header_norm = [c.strip().casefold() for c in header]
    scale = Decimal(unit_scale or 1)
    type_col = next((j for j in note_cols if _key(header[j]) in _TYPE_HEADERS), None)
    structural = _structural_sections(rows, header_index + 1, label_col, date_cols)
    placed_from_names: list[int] = []
    # 2026-10-19: does the file split each side into current and non-current anywhere (a heading or a section total)? When it does
    # not, a line Solwise cannot place by name is counted on its side without a split, and the split figures are withheld.
    keys_in_file = {_key(rows[i][label_col]) for i in range(header_index + 1, len(rows)) if label_col < len(rows[i])}
    split_sides: set[str] = set()
    for k in keys_in_file:
        heading = _HEADINGS.get(k)
        if heading and heading[1] and heading[1] != "equity":
            split_sides.add(_section_side(heading[1]))
        total = _TOTALS.get(k)
        if total in _SECTION_TOTALS:
            split_sides.add(_section_side(_STATED_SECTION[total]))
    unsplit: set[str] = set()

    # ---- body ----
    lines: list[Line] = []
    ignored: list[Ignored] = []
    stack: list[tuple[str, int]] = []
    seen: dict[tuple, tuple[int, int]] = {}
    side: str | None = None
    section: str | None = None
    in_memo = False
    page_breaks = 0
    saw_assets = saw_liabilities = False

    def ignore(row_number: int, text: str, reason: str) -> None:
        ignored.append(Ignored(row_number, _clean(text)[:80], reason))

    printed_fraction = False

    def value_of(text: str, row_number: int) -> Value:
        nonlocal printed_fraction
        raw = text.strip()
        if raw and decimal_comma:
            raw = _decomma(raw)
        cell = parse_amount_cell(raw)
        if cell.kind == "number" and cell.value != cell.value.to_integral_value():
            printed_fraction = True
        if cell.kind == "number":
            if cell.marker and len(cell.marker) == 3 and currency and cell.marker != currency:
                issues.append(Issue("CURRENCY_MISMATCH", "blocking", f"Row {row_number} is in a different currency from the statement.", row_number))
                return Value("invalid")
            return Value("number", cell.value * scale)
        if cell.kind == "blank":
            return Value("unknown")
        if cell.kind in ("dash", "not_available"):
            return Value("not_applicable")
        issues.append(Issue("AMOUNT_NOT_READABLE", "blocking", f"Row {row_number} has an amount that is not a readable number ({cell.reason}).", row_number))
        return Value("invalid")

    for index in range(header_index + 1, len(rows)):
        row = rows[index]
        number = index + 1
        if not any(c.strip() for c in row):
            continue
        label = _clean(row[label_col])
        code = _clean(row[code_col]) if code_col is not None else ""
        if code and not label and not is_account_code(code):
            label, code = code, ""  # a heading written in the code column
        label_key = _key(label)
        if [c.strip().casefold() for c in row] == header_norm:
            ignore(number, label or "header", "repeated header")
            page_breaks += 1
            continue
        has_amount = any(row[j].strip() for j in date_cols)
        if in_memo or code.upper() == "MEMO":
            ignore(number, label or code, "memo")
            continue
        if not has_amount and ("memo" in label_key and ("supporting" in label_key or "excluded" in label_key)):
            in_memo = True
            ignore(number, label, "memo")
            continue
        if not label and not code:
            ignore(number, " ".join(_clean(c) for c in row if c.strip()), "note")
            continue
        if _CHECK_ROW.search(label_key):   # 2026-10-19: the sheet's own check row ("BALANCE CHECK (MUST = 0)") is not an account
            ignore(number, label, "the sheet's own check row, not an account")
            continue
        if not has_amount and _ARTIFACT.search(label_key):
            if _PAGE.search(label_key):
                page_breaks += 1
            ignore(number, label, "page artifact")
            continue

        notes = tuple(_clean(row[j]) for j in note_cols if row[j].strip())
        if label_key.startswith("total"):
            total_key = _TOTALS.get(label_key)
            scope_rows: tuple[int, ...] | None = None
            if total_key is None:
                group = label_key[len("total"):].strip()
                total_key = f"group:{group}"
                for position in range(len(stack) - 1, -1, -1):
                    if stack[position][0] == group:
                        scope_rows = tuple(item.row for item in lines[stack[position][1]:] if item.role == "detail")
                        del stack[position:]
                        break
            else:
                saw_assets = saw_assets or "assets" in total_key
                saw_liabilities = saw_liabilities or "liabilities" in total_key
                if total_key in _SECTION_TOTALS:
                    section = None
            values = tuple(value_of(row[j], number) for j in date_cols)
            lines.append(Line(number, code or None, label, "total", None, values, total_key, scope_rows, notes, (number,)))
            continue

        if not has_amount and not code:
            heading = _HEADINGS.get(label_key)
            if heading is None:
                stack.append((label_key, len(lines)))  # a nested group such as "Bank Accounts"
                # shown to the owner: a name with no amount and no account code reads as a heading, not a line
                ignore(number, label, "heading without amounts")
            else:
                side, new_section = heading
                section = new_section
                saw_assets = saw_assets or side == "asset"
                saw_liabilities = saw_liabilities or side == "liability"
            continue

        values = tuple(value_of(row[j], number) for j in date_cols)
        signature = (code, label_key, tuple((v.kind, v.amount) for v in values))
        if signature in seen and page_breaks > seen[signature][1]:
            first_index = seen[signature][0]
            first = lines[first_index]
            lines[first_index] = Line(
                first.row, first.code, first.label, first.role, first.section, first.values, first.total_key,
                first.scope_rows,
                first.notes + (f"Row {number} repeats this line after a page break (a carry-forward); counted once.",),
                first.source_rows + (number,),
            )
            issues.append(Issue("COLLAPSED_CARRY_FORWARD", "info", f"Row {number} repeats row {first.row} after a page break; it was counted once and both rows are kept as sources.", number))
            continue

        line_section = section
        extra_notes: tuple[str, ...] = ()
        chosen = options.row_sections.get(number)
        if chosen == "total":   # the owner says this row is a total or subtotal: it is listed as left out, never summed
            ignore(number, label, "a total or subtotal you identified")
            continue
        if chosen in SECTIONS:
            line_section = chosen
            extra_notes = ("Section chosen by you.",)
        elif line_section is None and (inferred := structural.get(number)) is not None:
            line_section = inferred
            placed_from_names.append(number)
            extra_notes = ("Placed from the subtotal rows around it; the stated totals confirm or contradict this.",)
        elif line_section is None and not (side == "liability" and ("non current" in label_key or "long term" in label_key)) and (inferred := _name_section(label_key, _TYPE_SIDE.get(_key(row[type_col]), side) if type_col is not None else side)) is not None:
            line_section = inferred
            placed_from_names.append(number)
            extra_notes = ("Placed from its name" + (" and the Type column" if type_col is not None else "") + "; the stated totals confirm or contradict this.",)
        elif line_section is None:
            if side == "liability" and ("non current" in label_key or "long term" in label_key):
                line_section = "non_current_liability"
                extra_notes = ("Classified as non-current from its label; the stated totals confirm or contradict this.",)
                issues.append(Issue("SECTION_INFERRED", "info", f'Row {number} "{label}" was classified as non-current from its label.', number))
            elif side in ("asset", "liability") and side not in split_sides and _section_side(_name_section(label_key, None) or f"x_{side}") == side:
                # (a line whose own name belongs to another part, such as "Retained earnings" under LIABILITIES, is asked about)
                line_section = f"non_current_{side}"
                unsplit.add(side)
                plural = "assets" if side == "asset" else "liabilities"
                extra_notes = (f"The file does not split {plural} into current and non-current, so this line is counted in total "
                               f"{plural} and no current/non-current split is shown.",)
            else:
                questions.append(Question(
                    f"section:{number}", f'Which part of the balance sheet does "{label}" (row {number}) belong to?', ROW_CHOICES, number
                ))
        lines.append(Line(number, code or None, label, "detail", line_section, values, None, None, notes + extra_notes, (number,)))
        seen.setdefault(signature, (len(lines) - 1, page_breaks))

    if placed_from_names:
        issues.append(Issue("SECTIONS_FROM_TYPE_AND_NAMES", "info",
                            f"{len(placed_from_names)} lines were placed in a part of the balance sheet from the subtotal rows, the Type column or plain account "
                            "names because the file has no headings. Solwise checks each against the sheet's own totals."))
    # A side the file lists (it has lines) but never splits: its empty part is an artifact of Solwise's split, not a missing figure.
    listed_sides = {_section_side(item.section) for item in lines if item.role == "detail" and item.section and item.section != "equity"}
    unsplit_lists = tuple(sorted(s for s in listed_sides if s not in split_sides))
    lines = _net_subtotals(lines, issues)
    if unsplit:
        issues.append(Issue("SIDE_NOT_SPLIT", "info", "The file does not split " + " or ".join("assets" if s == "asset" else "liabilities" for s in sorted(unsplit)) +
                            " into current and non-current, so working capital and the current and quick ratios are not worked out."))
    if not any(item.role == "detail" for item in lines):
        raise BalanceReject("NO_LINES", "We found the dates but no account lines under them.")
    if not (_BALANCE_SHEET_TITLE.search(preamble.casefold()) or (saw_assets and saw_liabilities)):
        raise BalanceReject("NOT_BALANCE_SHEET", "This file does not look like a balance sheet (no assets and liabilities sections).")

    # Step 12: parts with no lines and no printed total. Optional question; "yes" adds explicit zeros, never over a part with lines.
    covered = {item.section for item in lines if item.role == "detail" and item.section}
    covered |= {_STATED_SECTION[item.total_key] for item in lines if item.role == "total" and item.total_key in _STATED_SECTION}
    empty = [section for section in SECTIONS if section not in covered]
    optional: list[Question] = []
    if empty and options.sections_complete is True:
        for section in empty:
            lines.append(Line(0, None, f"{SECTION_LABELS[section].capitalize()} (none, declared by you)", "detail", section,
                              tuple(Value("number", Decimal(0)) for _ in dates), None, None,
                              ("Zero because you said this sheet lists everything; it is not in the file.",), ()))
        issues.append(Issue("SECTIONS_DECLARED_ZERO", "info", "You said this sheet lists everything, so " + ", ".join(
            SECTION_LABELS[s] for s in empty) + " (no lines in the file) are counted as zero."))
    elif empty and options.sections_complete is None and not questions:
        optional.append(Question("complete", "Does this balance sheet list everything you own and owe? It has no lines for: "
                                 + ", ".join(SECTION_LABELS[s] for s in empty) + ". If you answer yes, those are counted as zero and the "
                                 "report says so; if you answer no, they stay unknown.", ("yes", "no")))
    # 2026-10-19: a declared rounding tolerance of one printed unit, only where rounding is declared: figures printed in whole thousands
    # or millions, or a file that says its figures are rounded. Whole-dollar and cents statements stay exact (one dollar or one cent out
    # does not balance). The tolerance is said on the report whenever it is used; no figure is changed.
    notes_text = " ".join(_clean(c) for row in rows for c in row if c.strip() and not re.fullmatch(r"[\s$£€(),.\d-]+", c)).casefold()
    rounding_unit = None
    if not printed_fraction and ((unit_scale or 1) >= 1000 or re.search(r"\brounding\b|\brounded\b", notes_text)):
        rounding_unit = Decimal(unit_scale or 1)
    entity = preamble_cells[0] if preamble_cells else ""
    return Statement(
        entity=entity,
        currency=currency,
        unit_scale=unit_scale,
        basis=basis,
        decimal_comma=decimal_comma,
        dates=tuple(dates),
        lines=tuple(lines),
        ignored=tuple(ignored),
        issues=tuple(issues),
        questions=tuple(questions),
        optional_questions=tuple(optional),
        assumptions=tuple(assumed),
        unsplit=tuple(sorted(unsplit)),
        listed_without_split=unsplit_lists,
        rounding_unit=rounding_unit,
    )
