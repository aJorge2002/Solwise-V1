"""Zero-input import (2026-10-15, owner decision): the file's own arithmetic replaces the owner's confirmation of each
column. Pure: no network, no database. A candidate matching (from a layout, the plain headings or the AI) is used only
when a check over its rows passes and none fails; candidates that disagree are a doubt for the owner, never a silent pick."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from types import MappingProxyType

from gambit.sales_import.ai_suggest import Suggestion
from gambit.sales_import.contracts import Check, Field, ImportStatus, SalesImportResult, SalesOptions
from gambit.sales_import.reader import import_sales, read_sales_grid
from gambit.sales_import.values import read_money

ARITHMETIC = frozenset({"quantity_x_price", "refund_basis", "net_reconciles"})
DEFAULTABLE = frozenset({"kind", "date_order", "two_digit_years", "placeholders", "exact_copies"})
# Questions about what particular rows mean (a negative line with no refund marker), not which column is which. They
# stay open for the owner, but they do not stop the column matching from being proved on the other rows.
ROW_QUESTIONS = frozenset({"negatives", "positive_refunds", "refund_amounts", "blank_refunds"})
MIN_ROWS = 3
CENT = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class Candidate:
    source: str            # "layout" | "headings" | "ai"
    suggestion: Suggestion


@dataclass(frozen=True, slots=True)
class ProofOutcome:
    status: str                                    # "proved" | "assumed" | "doubt" | "none"
    chosen: Candidate | None
    result: SalesImportResult | None
    rivals: tuple[tuple[Candidate, Decimal], ...] = ()


def net_reconciles(data: bytes, result: SalesImportResult) -> Check | None:
    """From the cells themselves (not the reader's lines, which may already net refunds out): gross - discount - refund
    = amount on every accepted row that has a gross and an amount cell (a blank discount/refund is 0). None when the
    matching has no gross + amount columns, or fewer than MIN_ROWS rows have both: the check does not apply."""
    cols = {f: i for i, f in result.columns.items()}
    if Field.GROSS_AMOUNT not in cols or Field.AMOUNT not in cols or result.header_row is None:
        return None
    grid = read_sales_grid(data)
    accepted = result.accepted_source_rows
    def money(row, f):
        if f not in cols or cols[f] >= len(row) or not row[cols[f]].strip():
            return Decimal(0)
        v = read_money(row[cols[f]])
        return abs(v.value) if v.kind == "number" else None
    # 2026-10-19 (owner's sales exports): a net that includes the shipping the buyer paid ("gross - discounts - refunds +
    # shipping") is checked with the shipping column too; either reading must hold on every row, never row by row.
    shipped = Field.SHIPPING in cols
    checked, bad, bad_shipped = 0, [], []
    for number, row in enumerate(grid.rows[result.header_row:], result.header_row + 1):
        if number not in accepted:
            continue
        gross, disc, refund, net = (money(row, f) for f in (Field.GROSS_AMOUNT, Field.DISCOUNT, Field.REFUND_AMOUNT, Field.AMOUNT))
        g_col = cols[Field.GROSS_AMOUNT]
        if None in (gross, disc, refund, net) or g_col >= len(row) or not row[g_col].strip():
            continue
        checked += 1
        if abs(gross - disc - refund - net) > CENT:
            bad.append(number)
        shipping = money(row, Field.SHIPPING) if shipped else None
        if shipping is None or abs(gross - disc - refund + shipping - net) > CENT:
            bad_shipped.append(number)
    if checked < MIN_ROWS:
        return None
    if bad and shipped and not bad_shipped:
        return Check("net_reconciles", True, "Gross minus discounts and refunds plus shipping equals net on every row", ())
    return Check("net_reconciles", not bad, "Gross minus discounts and refunds equals net on every row", tuple(bad))


def _run(data: bytes, options: SalesOptions, c: Candidate) -> SalesImportResult:
    s = c.suggestion
    return import_sales(data, replace(options, columns=MappingProxyType(dict(s.columns)), header_row=s.header_row or 1,
                                      skip_rows=s.skip_rows, date_order=options.date_order or s.date_order))


def _usable(result: SalesImportResult) -> bool:
    if not result.lines:
        return False
    return result.status is ImportStatus.READY or all(
        q.question_id in DEFAULTABLE or q.question_id in ROW_QUESTIONS for q in result.questions if q.blocking)


def arithmetic_checks(data: bytes, result: SalesImportResult) -> list[Check]:
    """Public (SalesFlow.auto_read names what proved the columns from it). The arithmetic checks that apply, each on at least MIN_ROWS rows of evidence (counted here, not taken from the
    reader, whose checks exist once a single row qualifies). A check below its row count does not apply. The reader's
    quantity_x_price tolerates 5% mismatched rows for the check page; for the proof any mismatched row is a failure."""
    both = sum(1 for l in result.lines if l.quantity is not None and l.unit_price is not None)
    refunds = sum(1 for l in result.lines if l.refund)
    checks: list[Check] = []
    for c in result.checks:
        if c.name == "quantity_x_price" and both >= MIN_ROWS:
            checks.append(replace(c, passed=c.passed and not c.rows))
        elif c.name == "refund_basis" and refunds >= MIN_ROWS:
            checks.append(c)
    extra = net_reconciles(data, result)
    return checks + [extra] if extra is not None else checks


def prove(data: bytes, options: SalesOptions, candidates: Sequence[Candidate],
          prepare: Callable[[bytes, SalesOptions, SalesImportResult], SalesOptions] | None = None) -> ProofOutcome:
    """``prepare`` (optional, pure) is applied to each candidate after its first run: it returns the options to run that
    candidate again with (Task 6 passes a wrapper around ``apply_defaults`` that keeps only the options), so that rows
    held back by an unanswered defaultable question are read. The second result is the one judged and returned."""
    runs = []
    for c in candidates:
        r = _run(data, options, c)
        if prepare is not None:
            r = _run(data, prepare(data, options, r), c)
        runs.append((c, r))
    usable = [(c, r) for c, r in runs if _usable(r)]
    proved, unchecked = [], []
    for c, r in usable:
        checks = arithmetic_checks(data, r)
        if checks and all(k.passed for k in checks) and len(r.lines) >= MIN_ROWS:
            proved.append((c, r))
        elif not checks:
            unchecked.append((c, r))
    if proved:
        first_c, first_r = proved[0]
        others = [(c, r.counts.net_sales) for c, r in proved[1:] + unchecked if r.counts.net_sales != first_r.counts.net_sales]
        disagreeing_proved = [x for x in others if any(x[0] is c for c, _ in proved)]
        if disagreeing_proved:
            return ProofOutcome("doubt", first_c, first_r, tuple([(first_c, first_r.counts.net_sales)] + disagreeing_proved))
        return ProofOutcome("proved", first_c, first_r, tuple(others))
    if len(unchecked) == 1:
        return ProofOutcome("assumed", unchecked[0][0], unchecked[0][1])
    if len(unchecked) > 1:
        totals = {r.counts.net_sales for _, r in unchecked}
        if len(totals) == 1:
            return ProofOutcome("assumed", unchecked[0][0], unchecked[0][1])
        return ProofOutcome("doubt", unchecked[0][0], unchecked[0][1],
                            tuple((c, r.counts.net_sales) for c, r in unchecked))
    return ProofOutcome("none", None, None)
