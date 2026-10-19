"""Public entry points of the financial statement importer.

    result = import_statement(csv_bytes, ImportOptions(currency="USD", unit_scale=1))
    if result.ready:
        engine_input = result.canonical_csv          # bytes for gambit.books / BooksService
    elif result.status is ImportStatus.NEEDS_CLARIFICATION:
        ask(result.blocking_clarifications)          # then import again with the answers
    else:
        show(result.issues)                          # the file cannot be imported as it is

Offline and deterministic: no network, no database, no AI, no files written.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence

from gambit.books_import.contracts import (
    OVERRIDE_VALUES,
    Clarification,
    Declaration,
    ImportLimits,
    ImportOptions,
    ImportResult,
    ImportStatus,
    make_issue,
    parse_period_answer,
    parse_yes_no,
)
from gambit.books_import.finish import finish
from gambit.books_import.grid import Grid, GridError, grid_from_rows, read_grid
from gambit.books_import.long_layouts import import_gambit_long, looks_like_gambit_long, read_long_variant
from gambit.books_import.wide_layouts import read_accounts_by_period, read_periods_by_category

_READERS = (read_long_variant, read_periods_by_category, read_accounts_by_period)


def _rejected(code: str, message: str, sha: str, *, row: int | None = None, grid: Grid | None = None,
              findings: Sequence = ()) -> ImportResult:
    none = Declaration(None, "none")
    return ImportResult(
        status=ImportStatus.REJECTED, layout=None, canonical_csv=None, passthrough=False, records=(), periods=(),
        columns=(), mapping=(), excluded=(), issues=(make_issue(code, message, row=row), *findings), clarifications=(),
        currency=none, unit_scale=none, accounting_basis=none, source_sha256=sha,
        encoding=grid.encoding if grid else None, delimiter=grid.delimiter if grid else None,
    )


def import_statement(
    data: bytes, options: ImportOptions | None = None, *, limits: ImportLimits = ImportLimits()
) -> ImportResult:
    """Recognise and normalise an uploaded profit-and-loss CSV. Never raises for bad content."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes.")
    data = bytes(data)
    options = options or ImportOptions()
    sha = hashlib.sha256(data).hexdigest()
    try:
        grid = read_grid(data, limits)
    except GridError as exc:
        return _rejected(exc.code, exc.message, sha, row=exc.row)
    if grid.encoding in ("utf-8", "utf-8-sig") and looks_like_gambit_long(grid):
        return import_gambit_long(data, grid, options, sha=sha)
    return _from_grid(grid, options, limits, sha)


def import_rows(
    rows: Sequence[Sequence[str]], options: ImportOptions | None = None, *, limits: ImportLimits = ImportLimits()
) -> ImportResult:
    """The same, for rows that were already parsed (every cell a string or None)."""
    options = options or ImportOptions()
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        try:  # an iterator would otherwise be used up by the hash below and look empty
            rows = list(rows)
        except TypeError:
            raise TypeError("rows must be a sequence of sequences of strings.") from None
    try:
        canonical = json.dumps([list(row) for row in rows], ensure_ascii=False, separators=(",", ":"))
    except TypeError:
        raise TypeError("rows must be a sequence of sequences of strings.") from None
    sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    try:
        grid = grid_from_rows(rows, limits)
    except GridError as exc:
        return _rejected(exc.code, exc.message, sha, row=exc.row)
    return _from_grid(grid, options, limits, sha)


def _from_grid(grid: Grid, options: ImportOptions, limits: ImportLimits, sha: str) -> ImportResult:
    for reader in _READERS:
        draft = reader(grid, options, limits)
        if draft is None:
            continue
        if grid.encoding == "cp1252":
            draft.issues.append(make_issue(
                "DECODED_AS_WINDOWS_1252", "The file is not UTF-8; it was read as Windows-1252 text."))
        return finish(draft, options, limits, sha=sha, encoding=grid.encoding, delimiter=grid.delimiter)
    return _rejected(
        "UNRECOGNIZED_LAYOUT",
        "The file's layout was not recognised. Supported: Solwise's own format, one row per line with a "
        "period, account and amount, accounts in rows with periods in columns, or periods in rows with "
        "categories in columns. If each column is a year or period, Solwise needs the months it covers: write the "
        "headings as date ranges (2023-06-01 to 2024-05-31) or as 'Year ended 31 May 2024'.",
        sha, grid=grid, findings=layout_findings(grid, options),
    )


def layout_findings(grid: Grid, options: ImportOptions) -> tuple:
    """What Solwise did find in a file it could not read as a statement (2026-10-18), so the owner sees why it stopped
    rather than a list of formats. Cell references only: nothing from the file is quoted."""
    from gambit.books_import.contracts import cell_ref
    from gambit.books_import.labels import header_kind
    from gambit.books_import.values import looks_numeric, parse_period

    numeric_rows = [r for r, row in enumerate(grid.rows) if any(looks_numeric(cell) for cell in row[1:])]
    if not numeric_rows:
        return (make_issue("LAYOUT_FINDING", "No row holds an amount Solwise can read as a number."),)
    found = [make_issue("LAYOUT_FINDING", f"Rows {numeric_rows[0] + 1} to {numeric_rows[-1] + 1} hold numbers "
                                          f"({len(numeric_rows)} rows).")]
    header = next((r for r in range(numeric_rows[0] - 1, -1, -1)
                   if sum(1 for cell in grid.rows[r][1:] if cell.strip()) >= 1), None)
    if header is None:
        found.append(make_issue("LAYOUT_FINDING", "There is no heading row above the numbers, so no column says which "
                                                  "period it covers."))
        return tuple(found)
    cells = [(c, text.strip()) for c, text in enumerate(grid.rows[header]) if c > 0 and text.strip()]
    undated = [c for c, text in cells if header_kind(text) == "other"
               and (parse_period(text, options.date_order) is None
                    or parse_period(text, options.date_order).kind == "ambiguous")]
    span = f"{cell_ref(header + 1, cells[0][0] + 1)} to {cell_ref(header + 1, cells[-1][0] + 1)}" if cells else ""
    if undated:
        found.append(make_issue(
            "LAYOUT_FINDING",
            f"Row {header + 1} looks like the column headings ({span}), but {len(undated)} of {len(cells)} headings "
            "do not say which months they cover (a month, quarter, year or date range)."))
    return tuple(found)


_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")


def parse_month(value: str) -> int:
    """'6', 'June' or 'Jun' -> 6. Raises ValueError for anything else."""
    text = value.strip().lower().rstrip(".")
    if text.isdigit() and 1 <= int(text) <= 12:
        return int(text)
    for number, name in enumerate(_MONTHS, start=1):
        if len(text) >= 3 and name.startswith(text):
            return number
    raise ValueError("periods:fiscal_year_end: answer with a month, for example December or 12.")


def options_with_answers(
    options: ImportOptions | None, clarifications: Iterable[Clarification], answers: Mapping[str, object]
) -> ImportOptions:
    """New options with the owner's answers applied. ``answers`` maps clarification id -> value.

    Values: a category or 'ignore' (category), 'YYYY-MM-DD/YYYY-MM-DD' or 'ignore' (period),
    'yes'/'no' (calendar periods, signs, dashes), 'zero'/'missing' (missing category),
    'detail'/'subtotal' (row role), a code (currency), '1'/'1000'/'1000000' (units), 'cash',
    'accrual' or 'unknown' (basis), 'MDY'/'DMY' (date order). Raises ValueError for a bad answer.
    """
    base = options or ImportOptions()
    data: dict[str, object] = {
        "currency": base.currency, "unit_scale": base.unit_scale, "accounting_basis": base.accounting_basis,
        "date_order": base.date_order, "calendar_periods": base.calendar_periods, "fiscal_year_end": base.fiscal_year_end,
        "costs_are_negative": base.costs_are_negative, "dash_is_zero": base.dash_is_zero,
        "category_overrides": dict(base.category_overrides), "period_overrides": dict(base.period_overrides),
        "row_roles": dict(base.row_roles), "declared_zero_categories": set(base.declared_zero_categories),
        "statement_complete": base.statement_complete, "duplicate_rows": dict(base.duplicate_rows),
    }
    for question in clarifications:
        if question.id not in answers:
            continue
        value = str(answers[question.id]).strip()
        field = question.answer_field
        if field == "category_overrides":
            if value not in OVERRIDE_VALUES:
                raise ValueError(f"{question.id}: not a category.")
            data[field][question.answer_key] = value
        elif field == "period_overrides":
            data[field][question.answer_key] = parse_period_answer(value)
        elif field == "row_roles":
            data[field][int(question.answer_key)] = value
        elif field == "duplicate_rows":
            if value not in ("once", "both"):
                raise ValueError(f"{question.id}: answer once or both.")
            data[field][int(question.answer_key)] = value
        elif field == "declared_zero_categories":
            if value == "zero":
                data[field].add(question.answer_key)
            elif value == "missing":
                data[field].discard(question.answer_key)
            else:
                raise ValueError(f"{question.id}: answer zero or missing.")
        elif field in ("calendar_periods", "costs_are_negative", "dash_is_zero", "statement_complete"):
            data[field] = parse_yes_no(value, field)
        elif field == "unit_scale":
            if not value.isdigit():
                raise ValueError(f"{question.id}: answer 1, 1000 or 1000000.")
            data[field] = int(value)
        elif field == "accounting_basis":
            data[field] = None if value in ("", "unknown") else value
        elif field == "fiscal_year_end":
            data[field] = parse_month(value)
        elif field in ("currency", "date_order"):
            data[field] = value.upper() if field == "currency" else value
        else:  # pragma: no cover - every clarification names one of the fields above
            raise ValueError(f"{question.id}: unknown answer field.")
    data["declared_zero_categories"] = frozenset(data["declared_zero_categories"])
    return ImportOptions(**data)
