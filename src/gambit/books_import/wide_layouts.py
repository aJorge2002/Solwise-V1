"""Wide layouts.

* ``accounts_by_period``: accounts in rows, one column per period. This also covers exports from
  accounting software: title rows, one "Total" column with the period in the title, section
  headings ("Income", "Expenses"), nested groups, "Total ..." rows, stated results ("Gross
  Profit", "Net Income") and footers.
* ``periods_by_category``: one row per period, one column per category or result.

Readers only read. They never decide a period, a category the file does not state, a currency,
the units or a sign convention; ``finish`` does that with the owner's answers.
"""

from __future__ import annotations

import re
import calendar
from datetime import date
from dataclasses import dataclass, field
from decimal import Decimal

from gambit.books.contracts import SUPPORTED_CURRENCIES, Category, LineRole, StatedMeasure
from gambit.books.mapping import normalize_label
from gambit.books_import.contracts import (
    Clarification,
    ClarificationOption,
    DetectedColumn,
    ExcludedItem,
    ImportOptions,
    Layout,
    SourceCell,
    cell_ref,
    make_issue,
)
from gambit.books_import.draft import CrossCheck, Draft, DraftLine, DraftTotal, PeriodRef
from gambit.books_import.grid import Grid
from gambit.books_import.labels import (
    METRICS_HEADINGS,
    PERIOD_HEADER_KEYS,
    classify_label,
    clean_text,
    header_kind,
    is_account_code,
    label_key,
    long_header_field,
    section_heading,
)
from gambit.books_import.long_layouts import stated_role, text_signals
from gambit.books_import.values import (
    AmountCell,
    PeriodParse,
    currency_signal,
    find_period_in_text,
    looks_numeric,
    parse_amount_cell,
    parse_date,
    parse_period,
    title_year_end,
    unit_signal,
)

_TOTAL_ROW_KEYS = frozenset({"total", "totals", "grand total", "all periods"})


def _amount_header_signals(draft: Draft, text: str, ref: str) -> None:
    if unit := unit_signal(text):
        draft.signals.units.setdefault(unit, ref)
    if code := currency_signal(text):
        draft.signals.currencies.setdefault(code, ref)
    elif "$" in text:
        draft.signals.currencies.setdefault("$", ref)


def _cell(grid: Grid, r: int, c: int) -> tuple[AmountCell, SourceCell]:
    text = grid.rows[r][c]
    cell = parse_amount_cell(text)
    return cell, SourceCell(r + 1, c + 1, text)


def _note_marker(draft: Draft, cell: AmountCell, source: SourceCell) -> None:
    if cell.marker:
        draft.signals.currencies.setdefault(cell.marker, source.ref)


# =========================================================================== accounts by period


@dataclass
class _Group:
    key: str
    label: str
    category: Category | None
    is_section: bool
    children: dict[str, list[DraftLine]] = field(default_factory=dict)
    has_details: bool = False


# A column headed "Unit" whose every row says "dollars" (or "millions") states the scale as plainly as a title would.
_CURRENCY_HEADERS = frozenset({"currency", "currency code", "ccy"})
_BARE_CODE = re.compile(r"[A-Za-z]{3}")
_UNIT_HEADERS = frozenset({"unit", "units", "scale", "unit of measure", "amounts in"})
_UNIT_WORDS = {**dict.fromkeys(("dollars", "us dollars", "usd", "units", "exact", "ones", "actual", "1"), 1),
               **dict.fromkeys(("thousands", "thousand", "000s", "000", "thousands of dollars"), 1_000),
               **dict.fromkeys(("millions", "million", "millions of dollars"), 1_000_000)}


def _months_from_dates(draft: Draft, refs: list[PeriodRef], options: ImportOptions) -> None:
    """Column headings that are single dates (2026-04-01, 2026-05-01, ...) say when, not how long. When every period
    heading is a date, all on the 1st (or all on the last day of their month), and they run month after month with no
    gap or repeat, each column is that calendar month -- the way Excel and accounting exports label monthly columns. The
    reading is stated on the check page and the report (MONTHS_FROM_DATES). Anything else is still asked (2026-10-18)."""
    if len(refs) < 2:
        return
    dates = []
    for ref in refs:
        parsed = parse_date(ref.label, options.date_order) if ref.parse is not None and ref.parse.kind == "ambiguous" else None
        if parsed is None or parsed.value is None:
            return
        dates.append(parsed.value)
    month_ends = [calendar.monthrange(d.year, d.month)[1] for d in dates]
    if not (all(d.day == 1 for d in dates) or all(d.day == end for d, end in zip(dates, month_ends))):
        return
    steps = {(b.year * 12 + b.month) - (a.year * 12 + a.month) for a, b in zip(dates, dates[1:])}
    if steps not in ({1}, {-1}):
        return
    for ref, d, end in zip(refs, dates, month_ends):
        ref.parse = PeriodParse("exact", date(d.year, d.month, 1), date(d.year, d.month, end))
    draft.issues.append(make_issue(
        "MONTHS_FROM_DATES",
        f"The columns are headed with dates ({refs[0].label} to {refs[-1].label}), one month apart; each column is read as "
        "the calendar month of its date."))


def _constant_columns(grid: Grid, columns: list[int], start: int) -> dict[int, tuple[str, int]]:
    """Columns whose text is the same on every filled row from ``start`` (at least two rows): column -> (value, first row)."""
    found = {}
    for c in columns:
        filled = [(grid.rows[r][c].strip(), r) for r in range(start, len(grid.rows)) if grid.rows[r][c].strip()]
        if len(filled) >= 2 and len({v.casefold() for v, _ in filled}) == 1:
            found[c] = filled[0]
    return found


def _row_label(cells: tuple[str, ...], region: list[int]) -> tuple[str, str | None]:
    """The row's label (first text cell in the label region) and an account code if separate."""
    texts = [cells[c].strip() for c in region if cells[c].strip()]
    code = None
    names = []
    for text in texts:
        if code is None and len(texts) > 1 and is_account_code(text):
            code = text
        else:
            names.append(text)
    if names:
        return names[0], code
    return (code or ""), None


def _find_header(grid: Grid, options: ImportOptions, limit: int) -> tuple[int, dict[int, str]] | None:
    # The lowest row with a numeric cell, per column. Each column is scanned at most once, so the
    # search costs at most one pass over the grid however many candidate header rows there are.
    lowest: dict[int, int] = {}

    def lowest_numeric(c: int) -> int:
        if c not in lowest:
            lowest[c] = next(
                (rr for rr in range(len(grid.rows) - 1, -1, -1) if looks_numeric(grid.rows[rr][c])), -1
            )
        return lowest[c]

    for r in range(min(limit, len(grid.rows))):
        cells = grid.rows[r]
        kinds: dict[int, str] = {}
        numeric = False
        for c in range(1, grid.width):
            text = cells[c].strip()
            if not text:
                continue
            kind = header_kind(text)
            if kind == "other" and parse_period(text, options.date_order) is not None:
                kind = "period"
            elif kind == "other" and looks_numeric(text):
                numeric = True
                break
            kinds[c] = kind
        if numeric or not any(k in ("period", "total") for k in kinds.values()):
            continue
        first = cells[0].strip()
        if first and (section_heading(first) is not None or classify_label(first).kind != "unknown"):
            continue  # a data row such as "Revenue, 2023" is not a header
        amount_columns = [c for c, k in kinds.items() if k in ("period", "total")]
        if any(lowest_numeric(c) > r for c in amount_columns):
            return r, kinds
    return None


def _single_amount_column(grid: Grid) -> int | None:
    """Rows like 'Revenue, 100000' with no header: one amount column, labels to its left."""
    counts: dict[int, int] = {}
    for cells in grid.rows:
        numeric = [c for c in range(1, grid.width) if looks_numeric(cells[c])]
        if len(numeric) > 1:
            return None
        if numeric and any(cells[c].strip() for c in range(numeric[0])):
            counts[numeric[0]] = counts.get(numeric[0], 0) + 1
    if len(counts) == 1:
        column, rows = next(iter(counts.items()))
        if rows >= 2:
            return column
    return None


def read_accounts_by_period(grid: Grid, options: ImportOptions, limits) -> Draft | None:
    header = _find_header(grid, options, limits.header_scan_rows)
    rows = len(grid.rows)
    if header is not None:
        h, kinds = header
    else:
        column = _single_amount_column(grid)
        if column is None:
            return None
        h, kinds = -1, {column: "single"}
    draft = Draft(Layout.ACCOUNTS_BY_PERIOD)
    header_cells = grid.rows[h] if h >= 0 else ("",) * grid.width

    # A named calendar-quarter total checks its three explicit month columns;
    # it never becomes a fourth additive period.
    months = {}
    for c, kind in kinds.items():
        parsed = parse_period(header_cells[c], options.date_order) if kind == "period" else None
        if (parsed and parsed.kind == "exact" and parsed.start.day == 1 and parsed.start.year == parsed.end.year
                and parsed.start.month == parsed.end.month
                and parsed.end.day == calendar.monthrange(parsed.end.year, parsed.end.month)[1]):
            months.setdefault((parsed.start.year, parsed.start.month), []).append(c)
    for c, kind in list(kinds.items()):
        text = normalize_label(header_cells[c])
        match = re.fullmatch(r"(?:total )?q([1-4])(?: (20\d{2}))?(?: total)?", text)
        if not match or "total" not in text:
            continue
        quarter, year = int(match[1]), int(match[2]) if match[2] else None
        first = 3 * (quarter - 1) + 1
        candidates = [candidate for candidate in {y for y, _ in months}
                      if (year is None or candidate == year)
                      and all(len(months.get((candidate, month), [])) == 1 for month in range(first, first + 3))]
        fiscal = any("fiscal" in cell.casefold() or re.search(r"\bfy\b", cell.casefold())
                     for row in grid.rows[:max(h, 0) + 1] for cell in row)
        if len(candidates) == 1 and not fiscal:
            kinds[c] = "total"
            draft.aggregate_columns[c] = tuple(months[(candidates[0], month)][0] for month in range(first, first + 3))

    # 2026-10-19 (owner's HarborPine P&L): a column headed with a range of months ("Jan-Jun 2026") beside a column for every one
    # of those months is their total: checked against them, never a seventh period overlapping the six.
    for c, kind in list(kinds.items()):
        parsed = parse_period(header_cells[c], options.date_order) if kind == "period" else None
        if not parsed or parsed.kind != "exact" or parsed.start.day != 1 or (parsed.start.year, parsed.start.month) == (parsed.end.year, parsed.end.month):
            continue
        covered, (y, m) = [], (parsed.start.year, parsed.start.month)
        while (y, m) <= (parsed.end.year, parsed.end.month):
            covered.append((y, m))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        if parsed.end.day == calendar.monthrange(parsed.end.year, parsed.end.month)[1] and all(
                len([col for col in months.get(month, []) if col != c]) == 1 for month in covered):
            kinds[c] = "total"
            draft.aggregate_columns[c] = tuple(months[month][0] for month in covered)

    period_cols = [c for c, k in kinds.items() if k == "period"]
    total_cols = [c for c, k in kinds.items() if k in ("total", "single")]
    first_amount = min(period_cols + total_cols)
    unknown_cols: list[int] = []
    for c, k in kinds.items():
        if k == "other" and c > first_amount:
            if any(looks_numeric(grid.rows[rr][c]) for rr in range(h + 1, rows)):
                unknown_cols.append(c)
            else:
                draft.columns.append(DetectedColumn(c + 1, header_cells[c].strip(), "ignored"))
        elif k == "ignored":
            draft.columns.append(DetectedColumn(c + 1, header_cells[c].strip(), "ignored"))
            draft.issues.append(make_issue(
                "COLUMN_IGNORED", f"Column {c + 1} (a percentage, change or budget column) is not used.",
                row=h + 1, column=c + 1))
    single = not period_cols and not unknown_cols
    if single and len(total_cols) > 1:
        unknown_cols, total_cols, single = sorted(total_cols), [], False
    elif single:
        period_cols, total_cols = list(total_cols), []
    period_cols = sorted(period_cols + unknown_cols)
    total_cols = sorted(total_cols)
    # Several text columns before the amounts: one that says the same thing on every row (company, currency,
    # statement name) describes the file, not the lines, so the line names come from the columns that vary.
    region = list(range(0, first_amount))
    # A Currency-headed column is read by its own stricter rule below (every amount row must carry the same bare code), so it
    # is not a label column and not the looser "same text on every filled row" title-like column.
    currency_cols = [c for c in range(grid.width) if h >= 0 and c not in period_cols and c not in total_cols
                     and normalize_label(header_cells[c]) in _CURRENCY_HEADERS]
    region = [c for c in region if c not in currency_cols]
    constant = {c: v for c, v in _constant_columns(grid, region, h + 1).items() if c not in currency_cols}
    if constant and len(constant) < len(region):
        region = [c for c in region if c not in constant]
    else:
        constant = {}
    for c in range(0, first_amount):
        if c in constant or c in currency_cols:
            draft.columns.append(DetectedColumn(c + 1, header_cells[c].strip(), "ignored"))
        elif h >= 0 and header_cells[c].strip():
            draft.columns.append(DetectedColumn(c + 1, header_cells[c].strip(), "label"))

    # titles above the header (and anything before the first value) are the preamble
    preamble: list[tuple[str, str]] = []
    for r in range(max(h, 0)):
        for c, text in enumerate(grid.rows[r]):
            if text.strip():
                preamble.append((text.strip(), cell_ref(r + 1, c + 1)))
    if h >= 0 and header_cells[0].strip():
        preamble.append((header_cells[0].strip(), cell_ref(h + 1, 1)))
    for c, (value, r) in constant.items():  # e.g. a Currency or Unit column: read like a title
        preamble.append((f"{header_cells[c].strip()}: {value}" if h >= 0 else value, cell_ref(r + 1, c + 1)))
        if h >= 0 and normalize_label(header_cells[c]) in _UNIT_HEADERS and normalize_label(value) in _UNIT_WORDS:
            draft.signals.units.setdefault(_UNIT_WORDS[normalize_label(value)], cell_ref(r + 1, c + 1))
    for c in period_cols + total_cols:
        if h >= 0:
            _amount_header_signals(draft, header_cells[c], cell_ref(h + 1, c + 1))

    body = range(h + 1, rows)
    amount_cols = period_cols + total_cols
    value_rows = [r for r in body if any(parse_amount_cell(grid.rows[r][c]).kind != "blank" for c in amount_cols)]
    if not value_rows:
        return None
    # Step 15: descriptive rows above the first number ("Company, <name>", "Report, Profit and Loss") are the
    # title block, not amounts: one non-blank amount cell holding text with no digit, beside a label Solwise does not know.
    real_rows = [r for r in value_rows if any(parse_amount_cell(grid.rows[r][c]).kind not in ("blank", "invalid") for c in amount_cols)]
    metadata_rows: set[int] = set()
    if real_rows:
        for r in value_rows:
            if r > real_rows[0]:   # only the title block ABOVE the first number: text after it could be a mistyped amount
                continue
            filled = [c for c in amount_cols if parse_amount_cell(grid.rows[r][c]).kind != "blank"]
            label = _row_label(grid.rows[r], region)[0]
            if (len(filled) == 1 and parse_amount_cell(grid.rows[r][filled[0]]).kind == "invalid"
                    and not re.search(r"\d", grid.rows[r][filled[0]]) and label
                    and classify_label(label).kind == "unknown" and section_heading(label) is None):
                metadata_rows.add(r)
        value_rows = [r for r in value_rows if r not in metadata_rows]
    for c in currency_cols:   # step 9: one bare code on every row that has an amount declares the currency
        stated = [grid.rows[r][c].strip() for r in value_rows]
        if all(_BARE_CODE.fullmatch(t) for t in stated):
            codes = {t.upper() for t in stated}
            if len(codes) > 1:   # mixed: every code is recorded, so the importer refuses it
                for code in sorted(codes):
                    draft.signals.currencies.setdefault(code, cell_ref(h + 1, c + 1))
            elif next(iter(codes)) in SUPPORTED_CURRENCIES:
                draft.signals.currencies.setdefault(next(iter(codes)), cell_ref(h + 1, c + 1))
    first_value, last_value = value_rows[0], value_rows[-1]
    for r in body:
        if r < first_value or r > last_value:
            for c, text in enumerate(grid.rows[r]):
                if text.strip():
                    preamble.append((text.strip(), cell_ref(r + 1, c + 1)))
    for text, ref in preamble:
        text_signals(draft, text, ref)

    # a title that states one exact period (hint only: it is never applied to a column that does not carry its own period)
    titles: dict[tuple, str] = {}
    for text, _ref in preamble:
        stated = find_period_in_text(text, options.date_order)
        if stated is not None and stated.kind == "exact":
            titles.setdefault((stated.start, stated.end), text)
    if len(titles) == 1:
        (t_start, t_end), t_text = next(iter(titles.items()))
        draft.title_period = (t_start, t_end, t_text)
    # "For the years ended 31 December" names the month every "FY 2024" column ends in (live-test samples 02/07, 2026-10-19)
    year_ends = {m for m in (title_year_end(t) for t, _ref in preamble) if m}
    if len(year_ends) == 1:
        draft.title_year_end = year_ends.pop()

    # one period reference per amount column
    for c in period_cols:
        label = header_cells[c].strip()
        ref = PeriodRef(f"c{c + 1}", label, normalize_label(label) or "amount", refs=[cell_ref(max(h, 0) + 1, c + 1)])
        ref.parse = parse_period(label, options.date_order) if label else None
        if len(period_cols) == 1:  # one period: the title may state it, and must agree with the heading
            found = [p for p in (find_period_in_text(t, options.date_order) for t, _ in preamble) if p]
            exact = {(p.start, p.end) for p in found if p.kind == "exact"}
            if single and (ref.parse is None or header_kind(label) == "total"):
                if len(exact) == 1:
                    ref.parse = next(p for p in found if p.kind == "exact")
                    ref.from_preamble = True
                elif len(exact) > 1:
                    ref.parse = None
                elif found:
                    ref.parse = found[0]
                    ref.from_preamble = True
                if not label:
                    ref.label = "the amount column"
            elif ref.parse is not None and ref.parse.kind == "exact" and exact and (ref.parse.start, ref.parse.end) not in exact:
                draft.issues.append(make_issue(
                    "CONFLICTING_PERIOD",
                    "The period in the title does not match the period in the column heading.",
                    row=max(h, 0) + 1, column=c + 1))
        draft.periods[ref.key] = ref
        draft.columns.append(DetectedColumn(c + 1, label, "period", period_id=ref.key))
    _months_from_dates(draft, [draft.periods[f"c{c + 1}"] for c in period_cols], options)
    for c in total_cols:
        draft.columns.append(DetectedColumn(c + 1, header_cells[c].strip(), "total"))
    draft.columns.sort(key=lambda col: col.index)

    closable = set()
    for r in body:
        label, _ = _row_label(grid.rows[r], region)
        if label:
            info = classify_label(label)
            if info.kind == "total" and info.inner_key:
                closable.add(info.inner_key)

    stack: list[_Group] = []
    # the detail rows directly above (row number, its period cells, its line per period): what a subtotal could add up
    run: list[tuple[int, dict, dict[str, DraftLine]]] = []
    kpi_block = False
    for r in body:
        cells = grid.rows[r]
        number = r + 1
        raw_label, code = _row_label(cells, region)
        label, ok = clean_text(raw_label)
        if not ok:
            draft.issues.append(make_issue(
                "INVALID_CHARACTERS", f"Row {number} contains control or invisible characters.", row=number))
            continue
        if r in metadata_rows:
            continue
        period_cells = {c: _cell(grid, r, c) for c in period_cols}
        total_cells = {c: _cell(grid, r, c) for c in total_cols}
        has_value = any(cell.kind != "blank" for cell, _ in list(period_cells.values()) + list(total_cells.values()))
        if not label and not has_value:
            continue
        if not label:
            draft.issues.append(make_issue("UNLABELED_VALUES", f"Row {number} has amounts but no label.", row=number))
            continue
        key = label_key(label)
        if not has_value:
            section = section_heading(label)
            run.clear()
            if section == "container":
                stack.clear()
                kpi_block = False
                continue
            if isinstance(section, Category) and r <= last_value:
                stack.clear()
                stack.append(_Group(key, label, section, True))
                kpi_block = False
                continue
            if key in closable and r <= last_value:
                parent = next((g.category for g in reversed(stack) if g.category), None)
                stack.append(_Group(key, label, parent, False))
                continue
            if key in METRICS_HEADINGS:   # "Key metrics", "KPIs": the rows under it count things, not money
                stack.clear()
                kpi_block = True
                draft.excluded.append(ExcludedItem(f"row {number}", label, "a heading for nonfinancial figures"))
                continue
            if not stack and (r < first_value or r > last_value):
                continue  # title or footer text outside any section, already read for signals
            if classify_label(label).kind in ("measure", "unsupported", "total", "percent"):
                stack.clear()
                draft.excluded.append(ExcludedItem(f"row {number}", label, "a result row with no values"))
                continue
            # an account with no value in any period: kept, so the gap is disclosed, not dropped
        for cell, source in list(period_cells.values()) + list(total_cells.values()):
            _note_marker(draft, cell, source)

        info = classify_label(label)
        if info.kind == "percent" or (
            has_value and all(c.kind in ("percent", "blank") for c, _ in period_cells.values())
            and any(c.kind == "percent" for c, _ in period_cells.values())
        ):
            if key in ("gross margin", "gross margin percentage", "operating margin",
                       "operating margin percentage", "net margin", "net profit margin"):
                for c, (_, source) in {**period_cells, **total_cells}.items():
                    if source.text.strip():
                        components = draft.aggregate_columns.get(c, tuple(period_cells)) if c in total_cells else (c,)
                        draft.ratios.append((key, source.text, source, tuple(f"c{part + 1}" for part in components)))
            draft.excluded.append(ExcludedItem(f"row {number}", label, "percentages are not amounts"))
            run.clear()
            draft.issues.append(make_issue("ROW_EXCLUDED", f"Row {number} holds percentages and is not used.", row=number))
            continue

        section_group = next((g for g in reversed(stack) if g.is_section), None)
        if (info.kind not in ("total", "measure", "unsupported") and has_value and not kpi_block
                and options.row_roles.get(number) != "detail"):
            parts = _subtotal_parts(run, period_cells, many_periods=len(period_cols) > 1, label=key)
            if parts is not None:
                for c, (cell, source) in period_cells.items():
                    pk = f"c{c + 1}"
                    draft.totals.append(DraftTotal(
                        kind="group", order=draft.order(), period_key=pk, label=label, mapping_key=key,
                        target=section_group.category if section_group else None, is_section=False,
                        children=[lines[pk] for _, _, lines in parts], cell=cell, source=source,
                        section=tuple(g.label for g in stack),
                    ))
                draft.issues.append(make_issue(
                    "SUBTOTAL_FROM_ARITHMETIC",
                    f"Row {number} (\u201c{label}\u201d) equals rows {parts[0][0]} to {parts[-1][0]} exactly in every "
                    "period; it is read as their subtotal, checked, and not added again.", row=number))
                run.clear()
                self_check(draft, total_cells, period_cells)
                continue
        if kpi_block and info.kind in ("unknown", "ambiguous") and section_heading(label) is None:
            draft.excluded.append(ExcludedItem(f"row {number}", label, "a nonfinancial figure under a metrics heading"))
            draft.issues.append(make_issue(
                "ROW_EXCLUDED", f"Row {number} is a nonfinancial figure (under a metrics heading) and is not used.",
                row=number))
            continue
        as_total = False
        if (
            info.kind == "category" and section_group is not None and key == section_group.key
            and section_group.has_details
        ):
            answer = options.row_roles.get(number)
            if answer == "subtotal":
                as_total = True
            elif answer is None:
                draft.clarifications.append(Clarification(
                    id=f"row_role:{number}", kind="row_role",
                    question=(f"Row {number} (\u201c{label}\u201d) comes after the lines of its own section. "
                              "Is it another line, or the total of the lines above it?"),
                    subject=label,
                    options=(ClarificationOption("detail", "Another line: add it"),
                             ClarificationOption("subtotal", "The total of the lines above: check it, do not add it")),
                    answer_field="row_roles", answer_key=str(number), locations=(f"row {number}",), blocking=True,
                ))

        if info.kind == "total" or as_total:
            run.clear()
            inner = "" if as_total else info.inner_key
            inner_target = section_group.category if as_total else info.inner_target
            match = None
            for i in range(len(stack) - 1, -1, -1):
                group = stack[i]
                if (as_total and group is section_group) or (not as_total and (
                    inner == "" or group.key == inner
                    or (inner_target is not None and group.is_section and group.category == inner_target)
                )):
                    match = i
                    break
            if match is not None:
                group = stack[match]
                path = tuple(g.label for g in stack[: match + 1])
                parent_sub = next((g.label for g in reversed(stack[:match]) if not g.is_section), None)
                del stack[match:]
                for c, (cell, source) in period_cells.items():
                    pk = f"c{c + 1}"
                    draft.totals.append(DraftTotal(
                        kind="group", order=draft.order(), period_key=pk, label=label,
                        mapping_key=group.key, target=group.category, is_section=group.is_section,
                        children=list(group.children.get(pk, [])), cell=cell, source=source, section=path,
                        subcategory=group.label if not group.is_section else parent_sub,
                    ))
            elif inner_target is not None:
                for c, (cell, source) in period_cells.items():
                    draft.totals.append(DraftTotal(
                        kind="category", order=draft.order(), period_key=f"c{c + 1}", label=label,
                        mapping_key=key, target=inner_target, is_section=False, children=[], cell=cell,
                        source=source, section=tuple(g.label for g in stack),
                    ))
            else:
                draft.excluded.append(ExcludedItem(f"row {number}", label, "a total that matches no section"))
                draft.issues.append(make_issue(
                    "UNMATCHED_TOTAL", f"Row {number} is a total that matches no section; it is not used.", row=number))
            self_check(draft, total_cells, period_cells)
            continue

        if info.kind == "measure":
            run.clear()
            stack.clear()
            for c, (cell, source) in period_cells.items():
                draft.lines.append(DraftLine(
                    order=draft.order(), period_key=f"c{c + 1}", label=label, mapping_key=key, mapping_label=label,
                    role=stated_role(info.target), target=info.target, basis="label", cell=cell, source=source,
                ))
            self_check(draft, total_cells, period_cells)
            continue
        if info.kind == "unsupported":
            run.clear()
            draft.result_rows.append((number, key, {f"c{c + 1}": cell for c, (cell, _) in period_cells.items()}))
            stack.clear()
            draft.excluded.append(ExcludedItem(f"row {number}", label, "a result Solwise does not calculate"))
            draft.issues.append(make_issue("ROW_EXCLUDED", f"Row {number} is a result Solwise does not use.", row=number))
            continue

        section_category = next((g.category for g in reversed(stack) if g.category), None)
        subgroup = next((g.label for g in reversed(stack) if not g.is_section), None)
        target: Category | StatedMeasure | None = None
        candidates: tuple[str, ...] = ()
        conflict = False
        basis = "label"
        if info.kind == "category":
            if section_category is None or info.target == section_category:
                target = info.target
            elif section_category is Category.REVENUE and info.target is Category.REVENUE_ADJUSTMENT:
                target = info.target
            elif info.soft:  # an everyday name ("Bank fees") under the file's own heading: the heading decides
                target, basis = section_category, "section"
            else:
                conflict = True
                candidates = (str(info.target), str(section_category))
        elif section_category is not None:
            target, basis = section_category, "section"
        elif info.kind == "ambiguous":
            candidates = info.candidates
        row_lines: dict[str, DraftLine] = {}
        run.append((number, {c: cell for c, (cell, _) in period_cells.items()}, row_lines))
        for c, (cell, source) in period_cells.items():
            pk = f"c{c + 1}"
            line = DraftLine(
                order=draft.order(), period_key=pk, label=label, mapping_key=key, mapping_label=label,
                role=LineRole.DETAIL, target=target, basis=basis, candidates=candidates, conflict=conflict,
                account_code=code, section=tuple(g.label for g in stack), subcategory=subgroup,
                cell=cell, source=source,
            )
            if conflict:
                line.notes.append(f"Listed under \u201c{stack[-1].label if stack else ''}\u201d.")
            draft.lines.append(line)
            row_lines[pk] = line
            for group in stack:
                group.children.setdefault(pk, []).append(line)
                group.has_details = True
        self_check(draft, total_cells, period_cells)
    if not draft.lines and not draft.totals and not draft.issues:
        draft.issues.append(make_issue("NO_DATA_ROWS", "No statement lines were found."))
    return draft


_SUBTOTAL_WORDS = re.compile(r"^(?:net|gross|sub ?total|total)\b|\b(?:subtotal|total)$")


def _subtotal_parts(run: list, period_cells: dict, *, many_periods: bool, label: str) -> list | None:
    """The detail rows directly above that this row adds up exactly, in every period (2026-10-18).

    A statement often prints a subtotal without the word "Total" ("Net product sales" under gross sales, discounts and
    refunds). Added as one more line it would count those lines twice. It is read as their subtotal only when every
    period has a number in it and in each of at least two rows directly above, the sum matches to the cent in every
    period, and at least one period is not zero. With a single period a coincidence is likelier, so the label must
    also read like a subtotal ("Net ...", "Gross ...", "... subtotal"). Otherwise the row stays a line."""
    if len(run) < 2 or not period_cells:
        return None
    if not many_periods and not _SUBTOTAL_WORDS.search(label):
        return None
    stated = {c: cell.value for c, (cell, _) in period_cells.items() if cell.kind == "number"}
    if len(stated) != len(period_cells) or not any(stated.values()):
        return None
    for k in range(len(run), 1, -1):
        parts = run[-k:]
        if any(set(cells) != set(stated) or any(cells[c].kind != "number" for c in stated) for _, cells, _ in parts):
            continue
        if all(sum((cells[c].value for _, cells, _ in parts), Decimal(0)) == stated[c] for c in stated):
            if any(len(lines) != len(stated) for _, _, lines in parts):
                return None
            return parts
    return None


def self_check(draft: Draft, total_cells: dict, period_cells: dict) -> None:
    """A Total column cell must equal the sum of the row's period cells."""
    if not period_cells:
        return
    for column, (cell, source) in total_cells.items():
        if cell.kind == "blank":
            continue
        draft.checks.append(CrossCheck(
            what="row total", source=source, total=cell,
            parts=[period_cells[c][0] for c in draft.aggregate_columns.get(column, tuple(period_cells))],
            period_keys=[f"c{c + 1}" for c in draft.aggregate_columns.get(column, tuple(period_cells))],
        ))


# =========================================================================== periods by category


def read_periods_by_category(grid: Grid, options: ImportOptions, limits) -> Draft | None:
    rows = len(grid.rows)
    found = None
    for r in range(min(limits.header_scan_rows, rows)):
        cells = grid.rows[r]
        filled = [c for c, text in enumerate(cells) if text.strip()]
        if not filled:
            continue
        found = r
        break
    if found is None:
        return None
    h = found
    cells = grid.rows[h]
    starts = [c for c in range(grid.width) if long_header_field(cells[c]) == "period_start"]
    ends = [c for c in range(grid.width) if long_header_field(cells[c]) == "period_end"]
    if starts and ends:
        return None  # start/end columns with category columns are read as a long variant only with amounts
    data_rows = [r for r in range(h + 1, rows) if not grid.is_blank(r)]
    # The period column: the one headed "Period", "Month"... anywhere, else column A (owner's monthly table, 2026-10-12:
    # a "Business Name" column came first). Text columns that say the same on every row describe the file: set aside.
    headed = [c for c in range(grid.width) if normalize_label(cells[c]) in PERIOD_HEADER_KEYS]
    period_col = headed[0] if headed else 0
    first = cells[period_col].strip()
    if not headed and first:
        return None
    constant = _constant_columns(grid, [c for c in range(period_col)], h + 1) if period_col else {}
    if len(constant) != period_col:
        return None  # something other than file labels before the periods: not this layout
    period_like = [r for r in data_rows if parse_period(grid.rows[r][period_col], options.date_order) is not None]
    if not period_like:
        return None
    columns: dict[int, object] = {}
    known = 0
    for c in range(period_col + 1, grid.width):
        text = cells[c].strip()
        if not text:
            continue
        info = classify_label(text)
        columns[c] = info
        if info.kind in ("category", "measure") or (info.kind == "total" and info.inner_target is not None):
            known += 1
    if not known:
        return None

    draft = Draft(Layout.PERIODS_BY_CATEGORY)
    for c, (value, r) in constant.items():
        draft.columns.append(DetectedColumn(c + 1, cells[c].strip(), "ignored"))
        text_signals(draft, f"{cells[c].strip()}: {value}", cell_ref(r + 1, c + 1))
    draft.columns.append(DetectedColumn(period_col + 1, first, "period"))
    for r in range(h):
        for c, text in enumerate(grid.rows[r]):
            if text.strip():
                text_signals(draft, text, cell_ref(r + 1, c + 1))
    for c, info in columns.items():
        text = cells[c].strip()
        _amount_header_signals(draft, text, cell_ref(h + 1, c + 1))
        if info.kind in ("percent", "unsupported"):
            draft.columns.append(DetectedColumn(c + 1, text, "ignored"))
            draft.issues.append(make_issue("COLUMN_IGNORED", f"Column {c + 1} is not used.", row=h + 1, column=c + 1))
        else:
            role = {"category": "category", "measure": "measure", "total": "total"}.get(info.kind, "category")
            draft.columns.append(DetectedColumn(c + 1, text, role))
    used = {c: info for c, info in columns.items() if info.kind not in ("percent", "unsupported")}

    period_rows: list[int] = []
    for r in data_rows:
        row = grid.rows[r]
        number = r + 1
        period_text, ok = clean_text(row[period_col])
        if not ok:
            draft.issues.append(make_issue(
                "INVALID_CHARACTERS", f"Row {number} contains control or invisible characters.", row=number))
            continue
        if normalize_label(period_text) in _TOTAL_ROW_KEYS:
            for c in used:
                cell, source = _cell(grid, r, c)
                if cell.kind != "blank":
                    draft.checks.append(CrossCheck(
                        what="column total", source=source, total=cell,
                        parts=[_cell(grid, pr, c)[0] for pr in period_rows],
                        period_keys=[f"r{pr + 1}" for pr in period_rows],
                    ))
            continue
        if not period_text:
            if any(row[c].strip() for c in used):
                draft.issues.append(make_issue("UNLABELED_VALUES", f"Row {number} has amounts but no period.", row=number))
            continue
        key = f"r{number}"
        ref = PeriodRef(key, period_text, normalize_label(period_text), refs=[cell_ref(number, period_col + 1)],
                        parse=parse_period(period_text, options.date_order))
        draft.periods[key] = ref
        period_rows.append(r)
        for c, info in used.items():
            header_text = cells[c].strip()
            cell, source = _cell(grid, r, c)
            _note_marker(draft, cell, source)
            hkey = label_key(header_text)
            if info.kind == "total":
                if info.inner_target is None:
                    if cell.kind != "blank":
                        draft.excluded.append(ExcludedItem(source.ref, header_text, "a total that matches no category"))
                    continue
                draft.totals.append(DraftTotal(
                    kind="category", order=draft.order(), period_key=key, label=header_text, mapping_key=hkey,
                    target=info.inner_target, is_section=False, children=[], cell=cell, source=source,
                ))
                continue
            role = LineRole.DETAIL
            target = None
            candidates: tuple[str, ...] = ()
            if info.kind == "category":
                target = info.target
            elif info.kind == "measure":
                target = info.target
                role = stated_role(info.target)
            elif info.kind == "ambiguous":
                candidates = info.candidates
            draft.lines.append(DraftLine(
                order=draft.order(), period_key=key, label=header_text, mapping_key=hkey, mapping_label=header_text,
                role=role, target=target, basis="column_header", candidates=candidates, cell=cell, source=source,
            ))
    if not draft.lines and not draft.issues:
        draft.issues.append(make_issue("NO_DATA_ROWS", "No statement values were found."))
    return draft
