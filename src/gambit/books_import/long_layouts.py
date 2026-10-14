"""Long layouts: one row per statement line.

* ``gambit_long``: the engine's own format. The file is read by the engine's reader and, when no
  owner answer changes anything, passed to the engine byte for byte, so existing uploads behave
  exactly as before. The importer only adds questions for categories the engine would refuse
  (ambiguous or unknown) and for categories with no lines at all.
* ``long_variant``: the same idea with other headings ("Start Date", "Account Type",
  "Amount (USD)"), other date formats, or a single period column ("Q1 2024").
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date

from gambit.books.contracts import Category, LineRole, MappingStatus, StatedMeasure, period_id_for
from gambit.books.csv_reader import KNOWN_HEADERS, REQUIRED_HEADERS, CsvReadError, normalize_header, read_csv
from gambit.books.mapping import map_category, parse_line_role, parse_unit_scale
from gambit.books_import.contracts import (
    CANONICAL_CATEGORY_TEXT,
    CANONICAL_HEADER,
    DISPLAY_NAMES,
    IGNORE,
    OVERRIDE_VALUES,
    CanonicalRecord,
    Clarification,
    ClarificationOption,
    Declaration,
    DetectedColumn,
    DetectedPeriod,
    ExcludedItem,
    ImportIssue,
    ImportOptions,
    ImportResult,
    ImportStatus,
    Layout,
    MappingDecision,
    SourceCell,
    cell_ref,
    make_issue,
    target_from_value,
)
from gambit.books_import.draft import Draft, DraftLine, PeriodRef
from gambit.books_import.grid import Grid
from gambit.books_import.labels import classify_label, clean_text, label_key, long_header_field, split_code
from gambit.books_import.values import (
    basis_signal,
    currency_signal,
    infer_date_order,
    parse_amount_cell,
    parse_date,
    parse_period,
    unit_signal,
)

_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
_MAX_LOCATIONS = 20


def category_options(candidates: tuple[str, ...] = ()) -> tuple[ClarificationOption, ...]:
    ordered = list(dict.fromkeys(list(candidates) + list(OVERRIDE_VALUES)))
    return tuple(ClarificationOption(value, DISPLAY_NAMES[value]) for value in ordered)


def stated_role(target: StatedMeasure) -> LineRole:
    return LineRole.STATED_TOTAL if target is StatedMeasure.NET_PROFIT else LineRole.STATED_SUBTOTAL


def total_row_question(number: int, account: str, category: str, location: str) -> Clarification:
    """Ask whether a "Total ..." row sitting among other lines of its category totals them."""
    return Clarification(
        id=f"row_role:{number}", kind="row_role",
        question=(f"Row {number} (\u201c{account}\u201d) looks like a total, and the same period has other "
                  f"{DISPLAY_NAMES[category].lower()} lines. Is it the total of those lines, or a separate line?"),
        subject=account,
        options=(ClarificationOption("subtotal", "A total of other lines: check it, do not add it"),
                 ClarificationOption("detail", "A separate line: add it")),
        answer_field="row_roles", answer_key=str(number), locations=(location,), blocking=True,
    )


# --------------------------------------------------------------------------- gambit_long


def looks_like_gambit_long(grid: Grid) -> bool:
    headers = {normalize_header(cell) for cell in grid.rows[0] if cell.strip()}
    return set(REQUIRED_HEADERS) <= headers


def _iso(text: str) -> date | None:
    text = text.strip()
    if not _ISO.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _empty(value: str | int | None = None, source: str = "none") -> Declaration:
    return Declaration(value, source)


def _single(values: set[str], source: str = "file") -> Declaration:
    values = {v for v in values if v}
    if len(values) == 1:
        return Declaration(next(iter(values)), source)
    return Declaration(None, "per_row" if values else "none")


def import_gambit_long(data: bytes, grid: Grid, options: ImportOptions, *, sha: str) -> ImportResult:
    try:
        table = read_csv(data)
    except CsvReadError as exc:
        issue = make_issue(exc.code, exc.message, row=exc.record)
        return ImportResult(
            ImportStatus.REJECTED, Layout.GAMBIT_LONG, None, False, (), (), (), (), (), (issue,), (),
            _empty(), _empty(), _empty(), sha, grid.encoding, grid.delimiter,
        )

    headers = table.headers
    category_column = headers.index("category") + 1
    amount_column = headers.index("amount") + 1
    columns = tuple(
        DetectedColumn(i + 1, name, "canonical" if name in KNOWN_HEADERS else "ignored")
        for i, name in enumerate(headers)
    )
    issues: list[ImportIssue] = [
        make_issue("COLUMN_IGNORED", f"Column {c.index} is not used by the engine.", row=1, column=c.index)
        for c in columns if c.role == "ignored"
    ]
    excluded: list[ExcludedItem] = []
    pending: dict[str, list[tuple[str, int, tuple[str, ...]]]] = {}
    decisions: dict[str, dict] = {}
    kept: list[tuple[object, Category | StatedMeasure | None, bool]] = []  # (row, target, overridden)
    period_rows: dict[str, object] = {}
    periods: dict[str, tuple[date, date]] = {}
    present: dict[str, set[Category]] = {}

    for row in table.rows:
        values = row.values
        text, _ = clean_text(values["category"])
        key = label_key(text)
        override = options.category_overrides.get(key) if key else None
        mapping = map_category(text) if text else None
        decision = decisions.setdefault(key, {"label": text, "rows": [], "target": None, "basis": "category_column", "status": "mapped"})
        decision["rows"].append(row.record)
        if override == IGNORE:
            decision.update(status="ignored", basis="override")
            excluded.append(ExcludedItem(f"row {row.record}", text, "left out by the owner"))
            continue
        target: Category | StatedMeasure | None = None
        if override:
            target = target_from_value(override)
            decision.update(target=override, basis="override")
        elif mapping is not None and mapping.status is MappingStatus.MAPPED:
            target = mapping.category
            decision["target"] = str(target)
        elif text:  # empty categories are left to the engine to report
            pending.setdefault(key, []).append(
                (text, row.record, mapping.suggestions if mapping else ())
            )
            decision["status"] = "needs_answer"
        kept.append((row, target, bool(override)))

        start, end = _iso(values["period_start"]), _iso(values["period_end"])
        if start and end and start <= end:
            pid = period_id_for(start, end)
            periods[pid] = (start, end)
            period_rows.setdefault(pid, row)

    clarifications: list[Clarification] = []

    # A "Total ..." row with no line role (or "detail") among other lines of the same category and
    # period would be added to the lines it totals. Ask; never pass it through or guess.
    account_column = headers.index("account") + 1
    infos: list[tuple[object, Category | StatedMeasure | None, str | None, LineRole | None]] = []
    detail_counts: dict[tuple[str, Category], int] = {}
    for row, target, _ in kept:
        start, end = _iso(row.values["period_start"]), _iso(row.values["period_end"])
        pid = period_id_for(start, end) if start and end and start <= end else None
        role = parse_line_role(row.values.get("line_role", ""))
        infos.append((row, target, pid, role))
        if pid and role is LineRole.DETAIL and isinstance(target, Category):
            detail_counts[(pid, target)] = detail_counts.get((pid, target), 0) + 1
    role_answers: dict[int, str] = {}  # CSV record -> explicit canonical line role
    for row, target, pid, role in infos:
        if not (pid and role is LineRole.DETAIL and isinstance(target, Category)):
            continue
        if detail_counts[(pid, target)] < 2:  # no other line it could be totalling
            continue
        account, _ = clean_text(row.values["account"])
        if classify_label(account).kind != "total":
            continue
        answer = options.row_roles.get(row.record)
        if answer == "subtotal":
            role_answers[row.record] = str(LineRole.STATED_SUBTOTAL)
        elif answer == "detail":
            role_answers[row.record] = str(LineRole.DETAIL)
        else:
            clarifications.append(total_row_question(
                row.record, account, str(target), cell_ref(row.record, account_column)))
    for row, target, pid, role in infos:
        effective = LineRole(role_answers[row.record]) if row.record in role_answers else role
        if pid and effective is LineRole.DETAIL and isinstance(target, Category):
            present.setdefault(pid, set()).add(target)
    for key, items in pending.items():
        text = items[0][0]
        candidates = tuple(items[0][2])
        question = f"Which category is \u201c{text}\u201d?"
        if candidates:
            question += " It could be " + " or ".join(DISPLAY_NAMES[c].lower() for c in candidates) + "."
        clarifications.append(Clarification(
            id=f"category:{key}", kind="category", question=question, subject=text,
            options=category_options(candidates), answer_field="category_overrides", answer_key=key,
            locations=tuple(cell_ref(record, category_column) for _, record, _ in items[:_MAX_LOCATIONS]),
            blocking=True,
        ))

    zero_rows: list[list[str]] = []
    if not pending:
        for category in Category:
            absent = sorted(pid for pid in periods if category not in present.get(pid, set()))
            if not absent:
                continue
            value = str(category)
            if value in options.declared_zero_categories:
                for pid in absent:
                    template = period_rows[pid].values
                    start, end = periods[pid]
                    zero_rows.append([
                        start.isoformat(), end.isoformat(), f"{DISPLAY_NAMES[value]} (none, declared by owner)",
                        CANONICAL_CATEGORY_TEXT[category], "", "0", template["currency"],
                        template["unit_scale"], "detail", template.get("accounting_basis", ""),
                        f"declared:{value}:{pid}",
                    ])
                issues.append(make_issue(
                    "DECLARED_ZERO",
                    f"{DISPLAY_NAMES[value]}: the owner declared zero for {len(absent)} period(s) with no lines.",
                ))
            else:
                clarifications.append(missing_question(value, absent))

    blocking = any(c.blocking for c in clarifications)
    status = ImportStatus.NEEDS_CLARIFICATION if blocking else ImportStatus.READY
    changed = bool(excluded or zero_rows or role_answers or any(overridden for _, _, overridden in kept))
    passthrough = status is ImportStatus.READY and not changed
    canonical: bytes | None = None
    records: list[CanonicalRecord] = []
    if status is ImportStatus.READY:
        if passthrough:
            canonical = data
            issues.append(make_issue("PASSED_THROUGH", "The file is already in Solwise's format and is used unchanged."))
        else:
            buffer = io.StringIO(newline="")
            writer = csv.writer(buffer, lineterminator="\n")
            writer.writerow(CANONICAL_HEADER)
            for row, target, overridden in kept:
                v = row.values
                category_text = CANONICAL_CATEGORY_TEXT[target] if overridden and target else v["category"]
                writer.writerow([
                    v["period_start"], v["period_end"], v["account"], category_text, v.get("subcategory", ""),
                    v["amount"], v["currency"], v["unit_scale"], role_answers.get(row.record, v.get("line_role", "")),
                    v.get("accounting_basis", ""), v.get("source_id", "") or f"row {row.record}",
                ])
            writer.writerows(zero_rows)
            canonical = buffer.getvalue().encode("utf-8")
        for index, (row, target, overridden) in enumerate(kept):
            v = row.values
            number = row.record if passthrough else index + 2
            start, end = _iso(v["period_start"]), _iso(v["period_end"])
            cell = parse_amount_cell(v["amount"])
            state = "blank" if cell.kind == "blank" else (
                "explicit_zero" if cell.kind == "number" and cell.value == 0 else "present")
            records.append(CanonicalRecord(
                engine_line_id=f"L{number:05d}", canonical_row=number,
                period_id=period_id_for(start, end) if start and end and start <= end else "",
                account=v["account"], category=str(target) if target else "", subcategory=v.get("subcategory") or None,
                line_role=role_answers.get(row.record) or v.get("line_role", "") or "detail", amount=v["amount"],
                value_state=state, source=SourceCell(row.record, amount_column, v["amount"]),
                original_label=v["category"], section=(),
                mapping_basis="override" if overridden else "category_column",
                notes=("Line role set by the owner's answer.",) if row.record in role_answers else (),
            ))
        for offset, zero in enumerate(zero_rows):
            number = len(kept) + offset + 2
            records.append(CanonicalRecord(
                engine_line_id=f"L{number:05d}", canonical_row=number,
                period_id=zero[10].rsplit(":", 1)[1], account=zero[2], category=zero[10].split(":")[1],
                subcategory=None, line_role="detail", amount="0", value_state="explicit_zero", source=None,
                original_label="", section=(), mapping_basis="declared_zero",
                notes=("Declared zero by the owner; not in the uploaded file.",),
            ))

    mapping = tuple(
        MappingDecision(key, d["label"], d["target"], d["basis"], tuple(sorted(set(d["rows"])))[:50], d["status"])
        for key, d in decisions.items() if key
    )
    detected = tuple(
        DetectedPeriod(pid, start, end, f"{start.isoformat()} to {end.isoformat()}", "dates")
        for pid, (start, end) in sorted(periods.items(), key=lambda kv: kv[1])
    )
    currencies = {r.values["currency"].strip().upper() for r in table.rows}
    units = {str(parse_unit_scale(r.values["unit_scale"]) or "") for r in table.rows}
    bases = {r.values.get("accounting_basis", "").strip().casefold() for r in table.rows}
    unit_decl = _single(units)
    return ImportResult(
        status=status, layout=Layout.GAMBIT_LONG, canonical_csv=canonical, passthrough=passthrough,
        records=tuple(records), periods=detected, columns=columns, mapping=mapping,
        excluded=tuple(excluded), issues=tuple(issues), clarifications=tuple(clarifications),
        currency=_single(currencies),
        unit_scale=Declaration(int(unit_decl.value), unit_decl.source) if unit_decl.value else unit_decl,
        accounting_basis=_single(bases), source_sha256=sha, encoding=grid.encoding, delimiter=grid.delimiter,
    )


def complete_question(categories: list[str]) -> Clarification:
    """One question instead of one per category: does the file list everything? Optional; never assumed."""
    names = ", ".join(DISPLAY_NAMES[c].lower() for c in categories[:6])
    return Clarification(
        id="complete:all", kind="statement_complete",
        question=(f"Does this file list all your income and costs? It has no lines for: {names}. If you answer yes, those "
                  "are counted as zero and the report says so. If you answer no, nothing is assumed and the figures that "
                  "need them stay unavailable."),
        subject=None,
        options=(ClarificationOption("yes", "Yes, it lists everything: count the rest as zero"),
                 ClarificationOption("no", "No, or I do not know: leave them missing")),
        answer_field="statement_complete", answer_key=None, locations=(), blocking=False,
    )


def missing_question(category: str, absent: list[str]) -> Clarification:
    shown = ", ".join(pid[1:].replace("_", " to ") for pid in absent[:6])
    return Clarification(
        id=f"missing:{category}", kind="missing_category",
        question=(f"The file has no {DISPLAY_NAMES[category].lower()} lines for {shown}. Was it zero, or is it "
                  "missing from the file? Solwise never assumes zero; results that need it stay unavailable."),
        subject=DISPLAY_NAMES[category],
        options=(ClarificationOption("zero", "None in this period: use zero"),
                 ClarificationOption("missing", "Not in this file: leave it missing")),
        answer_field="declared_zero_categories", answer_key=category, locations=(), blocking=False,
    )


# --------------------------------------------------------------------------- long_variant


def _header_row(grid: Grid, limit: int) -> tuple[int, dict[str, list[int]]] | None:
    for r in range(min(limit, len(grid.rows))):
        cells = grid.rows[r]
        filled = [c for c, text in enumerate(cells) if text.strip()]
        if not filled:
            continue
        fields: dict[str, list[int]] = {}
        for c in filled:
            name = long_header_field(cells[c])
            if name:
                fields.setdefault(name, []).append(c)
        has_period = ("period_start" in fields and "period_end" in fields) or "period" in fields
        if "amount" in fields and ("account" in fields or "category" in fields) and has_period:
            return r, fields
        if len(filled) > 1:
            return None  # the first multi-cell row is not a long-format header
    return None


def read_long_variant(grid: Grid, options: ImportOptions, limits) -> Draft | None:
    found = _header_row(grid, limits.header_scan_rows)
    if found is None:
        return None
    h, fields = found
    draft = Draft(Layout.LONG_VARIANT, distinct_periods=False)
    header = grid.rows[h]
    col = {name: indexes[0] for name, indexes in fields.items()}
    for name, indexes in fields.items():
        if len(indexes) > 1:
            draft.issues.append(make_issue(
                "DUPLICATE_HEADER", f"More than one column means '{name}'.", row=h + 1, column=indexes[1] + 1))
    roles = {c: name for name, c in col.items()}
    for c, text in enumerate(header):
        if not text.strip():
            continue
        role = roles.get(c, "ignored")
        draft.columns.append(DetectedColumn(c + 1, text.strip(), role))
        if role == "ignored":
            draft.issues.append(make_issue("COLUMN_IGNORED", f"Column {c + 1} is not used.", row=h + 1, column=c + 1))
    amount_header = header[col["amount"]]
    if unit := unit_signal(amount_header):
        draft.signals.units.setdefault(unit, cell_ref(h + 1, col["amount"] + 1))
    if code := currency_signal(amount_header):
        draft.signals.currencies.setdefault(code, cell_ref(h + 1, col["amount"] + 1))
    elif "$" in amount_header:
        draft.signals.currencies.setdefault("$", cell_ref(h + 1, col["amount"] + 1))
    for r in range(h):
        for c, text in enumerate(grid.rows[r]):
            if text.strip():
                text_signals(draft, text, cell_ref(r + 1, c + 1))

    use_dates = "period_start" in col and "period_end" in col
    order = options.date_order
    if use_dates:
        texts = [grid.rows[r][col[k]] for r in range(h + 1, len(grid.rows)) for k in ("period_start", "period_end")]
        inferred, conflict = infer_date_order([t for t in texts if t.strip()])
        if conflict:
            draft.issues.append(make_issue(
                "CONFLICTING_DATE_ORDER", "Some dates can only be day/month and others only month/day."))
        elif inferred and order and inferred != order:
            draft.issues.append(make_issue(
                "CONFLICTING_DATE_ORDER", f"The dates can only be read as {inferred}, not {order}."))
        order = order or inferred

    for r in range(h + 1, len(grid.rows)):
        cells = grid.rows[r]
        number = r + 1
        if grid.is_blank(r):
            continue
        get = lambda name: cells[col[name]] if name in col else ""  # noqa: E731
        account, ok_a = clean_text(get("account"))
        category_text, ok_c = clean_text(get("category"))
        if not (ok_a and ok_c):
            draft.issues.append(make_issue(
                "INVALID_CHARACTERS", f"Row {number} contains control or invisible characters.", row=number))
            continue
        amount_text = get("amount")
        label = account or category_text
        if not label:
            draft.issues.append(make_issue(
                "UNLABELED_VALUES", f"Row {number} has no account or category.", row=number))
            continue
        period_key = _long_period(draft, grid, r, col, order, use_dates)
        if period_key is None:
            continue

        subject = category_text or account
        info = classify_label(subject)
        role_text = get("line_role")
        role = parse_line_role(role_text)
        if role is None:
            draft.issues.append(make_issue(
                "INVALID_DECLARATION", f"Row {number}: the line role is not detail, subtotal or total.",
                row=number, column=col["line_role"] + 1))
            role = LineRole.DETAIL
        target: Category | StatedMeasure | None = None
        candidates: tuple[str, ...] = ()
        basis = "category_column" if category_text else "label"
        if info.kind in ("unsupported", "percent"):
            draft.excluded.append(ExcludedItem(cell_ref(number, col["amount"] + 1), label,
                                               "a result Solwise does not calculate"))
            draft.issues.append(make_issue("ROW_EXCLUDED", f"Row {number} is a result Solwise does not use.", row=number))
            continue
        if info.kind == "category":
            target = info.target
        elif info.kind == "measure":
            target = info.target
            if role is LineRole.DETAIL:
                role = stated_role(target)
        elif info.kind == "total":
            target = info.inner_target
            if role is LineRole.DETAIL:
                role = stated_role(target) if isinstance(target, StatedMeasure) else LineRole.STATED_SUBTOTAL
            basis = "total_label"
        elif info.kind == "ambiguous":
            candidates = info.candidates

        # A "Total ..." account filed as a detail line may total other lines of its category.
        # finish.total_rows decides once categories and periods are settled.
        total_like = bool(category_text and account and role is LineRole.DETAIL
                          and classify_label(account).kind == "total")

        row_basis = None
        basis_text = get("accounting_basis").strip().casefold()
        if basis_text in ("cash", "accrual"):
            row_basis = basis_text
            draft.signals.bases.setdefault(basis_text, cell_ref(number, col["accounting_basis"] + 1))
        elif basis_text not in ("", "unknown"):
            draft.issues.append(make_issue(
                "INVALID_DECLARATION", f"Row {number}: the accounting basis is not cash or accrual.",
                row=number, column=col["accounting_basis"] + 1))
        currency_text = get("currency").strip().upper()
        if currency_text:
            if re.fullmatch(r"[A-Z]{3}", currency_text):
                draft.signals.currencies.setdefault(currency_text, cell_ref(number, col["currency"] + 1))
            else:
                draft.issues.append(make_issue(
                    "INVALID_DECLARATION", f"Row {number}: the currency is not a three-letter code.",
                    row=number, column=col["currency"] + 1))
        unit_text = get("unit_scale").strip()
        if unit_text:
            unit = parse_unit_scale(unit_text)
            if unit is None:
                draft.issues.append(make_issue(
                    "INVALID_DECLARATION", f"Row {number}: the unit scale is not 1, 1000 or 1000000.",
                    row=number, column=col["unit_scale"] + 1))
            else:
                draft.signals.units.setdefault(unit, cell_ref(number, col["unit_scale"] + 1))

        cell = parse_amount_cell(amount_text)
        if cell.marker:
            draft.signals.currencies.setdefault(cell.marker, cell_ref(number, col["amount"] + 1))
        code = get("account_code").strip() or (split_code(account)[0] if account else None)
        subcategory, _ = clean_text(get("subcategory"))
        source_id, _ = clean_text(get("source_id"))
        draft.lines.append(DraftLine(
            order=draft.order(), period_key=period_key, label=label, mapping_key=label_key(subject),
            mapping_label=subject, role=role, target=target, basis=basis, candidates=candidates,
            account_code=code or None, subcategory=subcategory or None, cell=cell,
            source=SourceCell(number, col["amount"] + 1, amount_text), source_id=source_id or None,
            row_basis=row_basis, total_like=total_like, role_explicit=bool(role_text.strip()),
        ))
    if not draft.lines and not draft.issues:
        draft.issues.append(make_issue("NO_DATA_ROWS", "The file has a header but no data rows."))
    return draft


def text_signals(draft: Draft, text: str, ref: str) -> None:
    """Units, currency and accounting basis declared in a title, header or footer text."""
    if unit := unit_signal(text):
        draft.signals.units.setdefault(unit, ref)
    if code := currency_signal(text):
        draft.signals.currencies.setdefault(code, ref)
    if basis := basis_signal(text):
        draft.signals.bases.setdefault(basis, ref)


def _long_period(draft: Draft, grid: Grid, r: int, col: dict[str, int], order: str | None, use_dates: bool) -> str | None:
    cells = grid.rows[r]
    number = r + 1
    if use_dates:
        start_text, end_text = cells[col["period_start"]].strip(), cells[col["period_end"]].strip()
        start, end = parse_date(start_text, order), parse_date(end_text, order)
        if not start_text or not end_text or start is None or end is None:
            draft.issues.append(make_issue(
                "INVALID_DATE", f"Row {number}: the start and end dates must be real dates.", row=number))
            return None
        if start.value is None or end.value is None:
            draft.date_order_pending = True
            key = f"dates:{start_text}|{end_text}"
            ref = draft.periods.setdefault(key, PeriodRef(key, f"{start_text} to {end_text}", "", pending_dates=True))
            ref.refs.append(cell_ref(number, col["period_start"] + 1))
            return key
        if end.value < start.value:
            draft.issues.append(make_issue(
                "INVALID_PERIOD_BOUNDARY", f"Row {number}: the period ends before it starts.", row=number))
            return None
        key = f"{start.value.isoformat()}/{end.value.isoformat()}"
        ref = draft.periods.setdefault(key, PeriodRef(key, f"{start.value} to {end.value}", "", fixed=(start.value, end.value)))
        ref.refs.append(cell_ref(number, col["period_start"] + 1))
        return key
    text = cells[col["period"]].strip()
    if not text:
        draft.issues.append(make_issue("INVALID_DATE", f"Row {number}: the period is empty.", row=number))
        return None
    key = "p:" + label_key(text)
    ref = draft.periods.setdefault(key, PeriodRef(key, text, label_key(text), parse=parse_period(text, order)))
    ref.refs.append(cell_ref(number, col["period"] + 1))
    return key
