"""Turn a draft into an ImportResult: apply the owner's answers, check, and emit engine input.

Order of work (each step only uses what the earlier steps settled):

1. periods      overrides > explicit dates > unambiguous labels > owner-approved calendar periods
2. totals       a "Total ..." row with no lines under it becomes the line
3. categories   owner answers > the file's own label > the file's section
4. totals       a section total becomes an engine-checked stated line only when it covers exactly
                one engine measure; any other total is checked here against its lines and left out
5. values       blank stays blank; "n/a" is blank; a dash needs an answer; invalid text is an error
6. cross totals Total columns and Total rows must equal the sum of their cells, exactly
7. currency, units, accounting basis
8. signs        costs written as negatives are reversed only when the owner says so
9. precision    every amount must be exact in the currency's minor units
10. missing     a category with no lines is asked about; zero only if the owner declares it
"""

from __future__ import annotations

import calendar
import csv
import decimal
import io
from datetime import date
from decimal import Decimal

from gambit.books.contracts import (
    CURRENCY_EXPONENTS,
    MAX_PERIODS,
    SUPPORTED_CURRENCIES,
    Category,
    LineRole,
    StatedMeasure,
    period_id_for,
)
from gambit.books.csv_reader import CsvReadError
from gambit.books.csv_reader import Limits as EngineLimits
from gambit.books.csv_reader import read_csv
from gambit.books_import.contracts import (
    CANONICAL_CATEGORY_TEXT,
    CANONICAL_HEADER,
    COST_CATEGORIES,
    DISPLAY_NAMES,
    DOLLAR_CURRENCIES,
    IGNORE,
    YEN_YUAN_CURRENCIES,
    CanonicalRecord,
    Clarification,
    ClarificationOption,
    Declaration,
    DetectedColumn,
    DetectedPeriod,
    ExcludedItem,
    ImportIssue,
    ImportLimits,
    ImportOptions,
    ImportResult,
    ImportStatus,
    MappingDecision,
    make_issue,
    target_from_value,
)
from gambit.books_import.draft import Draft, DraftLine, DraftTotal
from gambit.books_import.labels import classify_label
from gambit.books_import.long_layouts import category_options, complete_question, missing_question, stated_role, total_row_question
from gambit.books_import.values import AmountCell, _add_months, _month_end, decimal_text, fiscal_year, parse_amount_cell, parse_date

ENGINE_MAX_ROWS = EngineLimits().max_rows
_EXACT = decimal.Context(prec=80)
_MAX_ABS_MINOR = 10**15
_MAX_LOCATIONS = 20
_YES_NO = (ClarificationOption("yes", "Yes"), ClarificationOption("no", "No"))
_FISCAL_YEAR_ENDS = (ClarificationOption("12", "December (the same as the calendar year)"),
                     ClarificationOption("6", "June"), ClarificationOption("9", "September"),
                     ClarificationOption("3", "March"))


# A stated result closes a run of lines of one category: what the result below is the result above minus.
_CLOSES = {StatedMeasure.GROSS_PROFIT: Category.COGS, StatedMeasure.OPERATING_PROFIT: Category.OPEX,
           "ebitda": Category.OPEX, "ebit": Category.OPEX}
_SIGN_CODES = {"£": "GBP", "€": "EUR"}
_PAYROLL_KEYS = frozenset({"payroll", "payroll expense", "payroll expenses", "wages", "salaries", "salaries and wages",
                           "wages and salaries", "payroll and benefits", "staff costs", "labor", "labour"})


def _fiscal_dates(year: int, end_month: int) -> tuple[date, date]:
    """FY ``year`` ending in ``end_month``: the 12 months up to the end of that month of that year."""
    start = date(year, 1, 1) if end_month == 12 else date(year - 1, end_month + 1, 1)
    after = date(year + 1, 1, 1) if end_month == 12 else date(year, end_month + 1, 1)
    return start, date.fromordinal(after.toordinal() - 1)


class _Finisher:
    def __init__(self, draft: Draft, options: ImportOptions, limits: ImportLimits) -> None:
        self.d = draft
        self.o = options
        self.limits = limits
        self.issues: list[ImportIssue] = list(draft.issues)
        self.questions: list[Clarification] = list(draft.clarifications)
        self.excluded: list[ExcludedItem] = list(draft.excluded)
        self.lines: list[DraftLine] = list(draft.lines)
        self.totals: list[DraftTotal] = list(draft.totals)
        self.dash_seen = False
        self.dash_zero = options.dash_is_zero   # the owner's answer, or True when a stated total proves it (dashes())
        self.not_available = 0
        self.kept_duplicates: set[int] = set()   # repeated rows a printed total proves are real lines (see evidence)

    # ------------------------------------------------------------------ helpers

    def issue(self, code: str, message: str, source=None) -> None:
        self.issues.append(make_issue(
            code, message, row=source.row if source else None, column=source.column if source else None))

    def set_aside(self, source, reason: str | None, consequence: str) -> None:
        """A cell that is not an amount is kept as unknown, never zero, and said plainly; the rest of the file is read
        (owner, 2026-10-14). It used to reject the whole file."""
        shown = (source.text or "").strip()
        shown = shown if len(shown) <= 30 else shown[:30] + "…"
        # only plain text is echoed back: a formula-like cell (=, +, @, # ...) is never repeated in a message
        quoted = f" (“{shown}”)" if shown and shown[0].isalnum() and shown.isprintable() else ""
        self.issue("CELL_SET_ASIDE",
                   f"Cell {source.ref}{quoted} is not an amount ({reason}). It was set aside and counts as "
                   f"unknown, not zero. {consequence}", source)

    def value(self, cell: AmountCell | None) -> tuple[Decimal | None, str]:
        if cell is None:
            return None, "blank"
        if cell.kind == "number":
            return cell.value, "explicit_zero" if cell.value == 0 else "present"
        if cell.kind == "dash":
            self.dash_seen = True
            if self.dash_zero is True:
                return Decimal(0), "explicit_zero"
            return None, "blank"
        return None, "blank"

    def period_of(self, key: str):
        ref = self.d.periods.get(key)
        if ref is None or ref.ignored or ref.resolved is None:
            return None
        return ref.resolved

    def active(self) -> list[DraftLine]:
        return [line for line in self.lines if not line.excluded and not self._ignored(line.period_key)]

    def _ignored(self, key: str) -> bool:
        ref = self.d.periods.get(key)
        return ref is not None and ref.ignored

    # ------------------------------------------------------------------ 1. periods

    def periods(self) -> None:
        calendar_refs = []
        fiscal_refs = []
        title_dated: list[str] = []
        unresolved: dict[str, list] = {}
        if self.d.date_order_pending and not self.o.date_order:
            self.questions.append(Clarification(
                id="dates:order", kind="date_order",
                question="Are the dates written month/day/year (01/31/2024) or day/month/year (31/01/2024)?",
                subject=None,
                options=(ClarificationOption("MDY", "Month/day/year"), ClarificationOption("DMY", "Day/month/year")),
                answer_field="date_order", answer_key=None, locations=(), blocking=True,
            ))
        for ref in self.d.periods.values():
            override = self.o.period_overrides.get(ref.label_key) if ref.label_key else None
            if override == IGNORE:
                ref.ignored = True
                self.excluded.append(ExcludedItem(ref.refs[0] if ref.refs else None, ref.label, "left out by the owner"))
                continue
            if override:
                ref.resolved, ref.source = override, "override"
                continue
            if ref.fixed:
                ref.resolved, ref.source = ref.fixed, "dates"
                continue
            if ref.pending_dates:
                continue
            parse = ref.parse
            if parse is None:
                unresolved.setdefault(ref.label_key, []).append((ref, "it is not a period Solwise can read"))
            elif parse.kind == "exact":
                ref.resolved, ref.source = (parse.start, parse.end), "preamble" if ref.from_preamble else "label"
            elif parse.kind == "calendar":
                if self.o.calendar_periods is True:
                    ref.resolved, ref.source = (parse.start, parse.end), "calendar"
                elif self.o.calendar_periods is None:
                    calendar_refs.append(ref)
                else:
                    unresolved.setdefault(ref.label_key, []).append((ref, parse.reason))
            elif parse.kind == "invalid":
                self.issues.append(make_issue("INVALID_PERIOD_BOUNDARY", f"The period \u201c{ref.label}\u201d: {parse.reason}."))
            elif (year := fiscal_year(ref.label)) is not None:
                if self.o.fiscal_year_end:  # one answer dates every "FY 2024" column (owner, 2026-10-12)
                    ref.resolved, ref.source = _fiscal_dates(year, self.o.fiscal_year_end), "fiscal_year_end"
                elif self.d.title_year_end:  # the title says so: "For the years ended 31 December" (2026-10-19)
                    ref.resolved, ref.source = _fiscal_dates(year, self.d.title_year_end), "preamble"
                    title_dated.append(ref.label)
                else:
                    fiscal_refs.append(ref)
            else:
                unresolved.setdefault(ref.label_key, []).append((ref, parse.reason))
        if title_dated:
            self.issues.append(make_issue(
                "FISCAL_YEAR_END_FROM_TITLE",
                f"The title says the years end in {calendar.month_name[self.d.title_year_end]}, so "
                + ", ".join(dict.fromkeys(title_dated)) + " each end on the last day of that month."))
        if calendar_refs:
            labels = list(dict.fromkeys(ref.label for ref in calendar_refs))
            self.questions.append(Clarification(
                id="periods:calendar", kind="calendar_periods",
                question=("Are these calendar periods? (2023 would mean 1 January to 31 December 2023, and Q1 2024 "
                          "1 January to 31 March 2024.) If not, give each period's dates."),
                subject=", ".join(labels[:12]), options=_YES_NO, answer_field="calendar_periods",
                answer_key=None, locations=tuple(r for ref in calendar_refs for r in ref.refs)[:_MAX_LOCATIONS],
                blocking=True,
            ))
        if fiscal_refs:
            labels = list(dict.fromkeys(ref.label for ref in fiscal_refs))
            self.questions.append(Clarification(
                id="periods:fiscal_year_end", kind="fiscal_year_end",
                question="Your years are labelled as fiscal years. In which month does your fiscal year end?",
                subject=", ".join(labels[:12]), options=_FISCAL_YEAR_ENDS, answer_field="fiscal_year_end",
                answer_key=None, locations=tuple(r for ref in fiscal_refs for r in ref.refs)[:_MAX_LOCATIONS],
                blocking=True, free_text=True,
            ))
        for key, items in unresolved.items():
            ref, reason = items[0]
            self.questions.append(Clarification(
                id=f"period:{key}", kind="period", suggestion=self._period_hint(ref),
                question=f"Which dates does \u201c{ref.label}\u201d cover? ({reason}.) Answer with a start and end date, "
                         "for example 1 Jan 2025 to 31 Dec 2025, or leave it out.",
                subject=ref.label, options=(ClarificationOption(IGNORE, "Leave this period out"),),
                answer_field="period_overrides", answer_key=key,
                locations=tuple(r for item, _ in items for r in item.refs)[:_MAX_LOCATIONS],
                blocking=True, free_text=True,
            ))
        resolved: dict[tuple[date, date], list] = {}
        for ref in self.d.periods.values():
            if ref.resolved and not ref.ignored:
                resolved.setdefault(ref.resolved, []).append(ref)
        if self.d.distinct_periods:
            for span, refs in resolved.items():
                if len(refs) > 1:
                    self.issues.append(make_issue(
                        "DUPLICATE_PERIOD",
                        f"{len(refs)} columns or rows are the same period ({span[0]} to {span[1]}): "
                        + ", ".join(r.refs[0] for r in refs if r.refs) + ".",
                    ))
        if len(resolved) > MAX_PERIODS:
            self.issues.append(make_issue(
                "TOO_MANY_PERIODS", f"The file has {len(resolved)} periods; at most {MAX_PERIODS} can be analysed at once."))
        if not self.d.periods:
            self.issues.append(make_issue("NO_PERIODS", "No reporting periods were found."))

    # ------------------------------------------------------------------ 2. childless totals

    def childless_totals(self) -> None:
        kept = []
        for total in self.totals:
            if total.kind == "group" and not total.children:
                line = DraftLine(
                    order=total.order, period_key=total.period_key, label=total.label,
                    mapping_key=total.mapping_key, mapping_label=total.label, role=LineRole.DETAIL,
                    target=total.target, basis="total_as_line", section=total.section,
                    subcategory=total.subcategory if not total.is_section else None,
                    cell=total.cell, source=total.source,
                    notes=["A total with no lines under it, used as the line itself."],
                )
                self.lines.append(line)
                self.issue("TOTAL_USED_AS_LINE", f"Cell {total.source.ref}: a total with no lines under it is used as the line.",
                           total.source)
            else:
                kept.append(total)
        self.totals = kept

    # ------------------------------------------------------------------ 3. categories

    def evidence(self) -> None:
        """Settle unknown lines and exact duplicate rows from a stated total, never by guessing (owner, 2026-10-12).

        A "Total X" row closes a block: the detail lines directly above it, back to the previous stated row. When every
        recognised line in the block is X, the unknown lines in it are X, and an exact duplicate row (same name and same
        amounts in every period, directly below its twin) is counted once, but only if, with those choices, the block
        adds up to the total exactly in at least one period and no period with every amount present disagrees.
        Otherwise nothing changes and the owner is asked. An owner's answer always wins."""
        # Payroll is a direct cost in some businesses, so it is asked about, unless the file states its own cost of goods
        # sold: then the business has already separated its direct costs and payroll is an operating expense.
        has_cogs = {l.period_key for l in self.lines if l.target is Category.COGS}
        has_cogs |= {t.period_key for t in self.totals if t.target is Category.COGS}
        noted = set()
        for line in self.lines:
            if (line.target is None and line.mapping_key in _PAYROLL_KEYS and line.period_key in has_cogs
                    and line.mapping_key not in self.o.category_overrides):
                line.target, line.basis = Category.OPEX, "payroll_with_cogs"
                if line.mapping_key not in noted:
                    noted.add(line.mapping_key)
                    self.issue("INFERRED_FROM_TOTAL",
                               f"“{line.label}” was read as operating expenses: your file lists cost of goods "
                               "sold separately.", line.source)
        rows: dict[int, list[DraftLine]] = {}
        for line in self.lines:
            if line.source is not None:
                rows.setdefault(line.source.row, []).append(line)
        for total_row in sorted({t.source.row for t in self.totals if t.kind == "category" and isinstance(t.target, Category)}):
            totals = [t for t in self.totals if t.source.row == total_row]
            target = totals[0].target
            above = []
            for row in range(total_row - 1, 0, -1):
                here = [l for l in rows.get(row, []) if not l.excluded]
                if not here:
                    if any(t.source.row == row for t in self.totals):
                        break
                    continue
                if any(l.role is not LineRole.DETAIL or isinstance(l.target, StatedMeasure) for l in here):
                    break
                if any(l.target is not None and l.target is not target for l in here):
                    break  # the run of X-or-unknown lines directly above the total ends at another category
                above.append(row)
            above.reverse()
            if not above:
                continue
            open_rows = [r for r in above if all(l.target is None and l.mapping_key not in self.o.category_overrides
                                                  for l in rows[r])]
            known = [r for r in above if r not in open_rows]
            if any(l.target is not target for r in known for l in rows[r]):
                continue
            if not known and len(open_rows) < 2:   # step 16: no known anchor needs at least two lines and the exact sum below
                continue
            duplicates = [b for a, b in zip(above, above[1:]) if self._same_row(rows[a], rows[b])]
            if duplicates:
                with_all, against_all = self._block_adds_up(totals, above, rows)
                if with_all and not against_all:   # the printed total includes both copies: two real lines, no question
                    self.kept_duplicates.update(duplicates)
                    duplicates = []
            if not open_rows and not duplicates:
                continue
            counted = [r for r in above if r not in duplicates]
            proved, contradicted = self._block_adds_up(totals, counted, rows)
            if not proved or contradicted:
                continue
            name = DISPLAY_NAMES[target].lower()
            for r in open_rows:
                for l in rows[r]:
                    l.target, l.basis = target, "inferred_from_total"
                if r in duplicates:
                    continue  # one note per line, not per copy
                self.issue("INFERRED_FROM_TOTAL",
                           f"“{rows[r][0].label}” was read as {name}: it is listed with your {name} and they add "
                           f"up exactly to “{totals[0].label}”.", rows[r][0].source)
            for r in duplicates:
                for l in rows[r]:
                    l.excluded = True
                    l.basis = "duplicate_row"
                ref = rows[r][0].source.ref if rows[r][0].source else None
                self.excluded.append(ExcludedItem(ref, rows[r][0].label,
                                                  f"an exact duplicate of the row above; counted once because "
                                                  f"“{totals[0].label}” only adds up that way"))

    def _block_adds_up(self, totals: list[DraftTotal], counted: list[int],
                       rows: dict[int, list[DraftLine]]) -> tuple[bool, bool]:
        """(proved, contradicted): whether the rows in ``counted`` add up exactly to a stated total in at least one period,
        and whether some period with every amount present does not add up."""
        proved = contradicted = False
        for total in totals:
            stated, _ = self.value(total.cell)
            parts = [self.value(l.cell)[0] for r in counted for l in rows[r] if l.period_key == total.period_key]
            if stated is None or any(p is None for p in parts):
                continue
            if sum(parts, Decimal(0)) == stated:
                proved = True
            else:
                contradicted = True
        return proved, contradicted

    def _a_total_includes_both(self, pair: list[DraftLine]) -> bool:
        """True when a printed total (a group subtotal, for example) lists both rows among its lines and adds up exactly
        with both counted in at least one period, with no period that has every amount present disagreeing."""
        proved = contradicted = False
        for total in self.totals:
            mine = {id(l) for l in pair if l.period_key == total.period_key}
            kids = [c for c in total.children if not c.excluded]
            if not mine or not mine <= {id(c) for c in kids}:
                continue
            stated, _ = self.value(total.cell)
            parts = [self.value(c.cell)[0] for c in kids]
            if stated is None or any(p is None for p in parts):
                continue
            if sum(parts, Decimal(0)) == stated:
                proved = True
            else:
                contradicted = True
        return proved and not contradicted

    def duplicates(self) -> None:
        """An exact duplicate row (same label, same amounts in every period, directly below its twin, no total between)
        that no printed total settled is never counted twice in silence: the owner says whether the second is a repeat.
        Real statements do repeat a label, so this asks; it does not guess (owner, 2026-10-14)."""
        live = {id(l) for l in self.active()}
        rows = {r: [l for l in ls if id(l) in live and l.role is LineRole.DETAIL and not isinstance(l.target, StatedMeasure)]
                for r, ls in self._rows().items()}
        rows = {r: ls for r, ls in rows.items() if ls}
        total_rows = {t.source.row for t in self.totals if t.source is not None}
        ordered = sorted(rows)
        for above, row in zip(ordered, ordered[1:]):
            if any(above < t < row for t in total_rows) or row in self.kept_duplicates:
                continue
            if not self._same_row(rows[above], rows[row]) or rows[above][0].label.strip().casefold() != \
                    rows[row][0].label.strip().casefold():
                continue   # the long layout matches on category, so two accounts in one category must also share a name
            if self._a_total_includes_both(rows[above] + rows[row]):
                continue   # a printed group total adds up with both copies: two real lines
            if all(v in (None, 0) for v in (self.value(l.cell)[0] for l in rows[row])):
                continue   # a repeated line that is zero (or unknown) everywhere changes nothing
            first = rows[row][0]
            answer = self.o.duplicate_rows.get(row)
            if answer == "once":
                for l in rows[row]:
                    l.excluded, l.basis = True, "duplicate_row"
                self.excluded.append(ExcludedItem(first.source.ref, first.label,
                                                  "an exact duplicate of the row above; counted once, as you chose"))
            elif answer == "both":
                for l in rows[row]:
                    l.notes.append("Listed twice with the same amounts; counted twice, as the owner chose.")
            else:
                self.questions.append(Clarification(
                    id=f"duplicate:{row}", kind="duplicate_row",
                    question=(f"“{first.label}” is listed twice in a row with the same amount in every "
                              "period. Is the second one a repeat by mistake, or are they two real lines?"),
                    subject=first.label,
                    options=(ClarificationOption("once", "A repeat: count it once"),
                             ClarificationOption("both", "Two real lines: count both")),
                    answer_field="duplicate_rows", answer_key=str(row),
                    locations=(rows[above][0].source.ref, first.source.ref), blocking=True,
                ))

    def _between_results(self, rows: dict[int, list[DraftLine]]) -> None:
        """Lines between two stated results: Total Revenue ... Gross Profit holds cost of goods sold, Gross Profit ...
        Operating Profit / EBITDA holds operating expenses. When every recognised line in that run is that category and
        the earlier result minus the lines equals the later result exactly in at least one period (none disagreeing,
        every amount present), the unknown lines are that category (owner's management accounts, 2026-10-12). EBITDA and
        EBIT are used here as evidence only, never in a calculation."""
        results: dict[int, tuple[object, dict[str, Decimal | None]]] = {}
        for line in self.lines:
            if line.source is not None and isinstance(line.target, StatedMeasure) and not line.excluded:
                results.setdefault(line.source.row, (line.target, {}))[1][line.period_key] = self.value(line.cell)[0]
        for total in self.totals:
            if total.target is not None:
                results.setdefault(total.source.row, (total.target, {}))[1][total.period_key] = self.value(total.cell)[0]
        for row, key, cells in self.d.result_rows:
            results.setdefault(row, (key, {}))[1].update({pk: self.value(c)[0] for pk, c in cells.items()})
        ordered = sorted(results)
        for earlier, later in zip(ordered, ordered[1:]):
            target = _CLOSES.get(results[later][0])
            if target is None:
                continue
            between = [l for r in range(earlier + 1, later) for l in rows.get(r, []) if not l.excluded]
            if not between or any(isinstance(l.target, StatedMeasure) for l in between):
                continue
            known = [l for l in between if l.target is not None]
            unknown = [l for l in between if l.target is None and l.mapping_key not in self.o.category_overrides]
            if not unknown or not known or any(l.target is not target for l in known):
                continue
            proved = contradicted = False
            for pk, start in results[earlier][1].items():
                end = results[later][1].get(pk)
                parts = [self.value(l.cell)[0] for l in between if l.period_key == pk]
                if start is None or end is None or not parts or any(p is None for p in parts):
                    continue
                if start - sum(parts, Decimal(0)) == end:
                    proved = True
                else:
                    contradicted = True
            if not proved or contradicted:
                continue
            name = DISPLAY_NAMES[target].lower()
            noted = set()
            for line in unknown:
                line.target, line.basis, line.conflict = target, "inferred_from_results", False
                if line.mapping_key not in noted:
                    noted.add(line.mapping_key)
                    self.issue("INFERRED_FROM_TOTAL",
                               f"“{line.label}” was read as {name}: the result above it minus these lines gives "
                               "the result below them exactly.", line.source)

    def _rows(self) -> dict[int, list[DraftLine]]:
        rows: dict[int, list[DraftLine]] = {}
        for line in self.lines:
            if line.source is not None:
                rows.setdefault(line.source.row, []).append(line)
        return rows

    _SWAPPABLE = frozenset({Category.OPEX, Category.OTHER_EXPENSE})

    def _place_by_printed_total(self) -> None:
        """Step 13: a line whose name says one expense kind but which the file lists under the other (Interest Expense under
        Operating Expenses) is placed by the file's own grouping, only when in EVERY period the section's printed total equals
        its lines with the line and does not without it. Only operating versus other expense; the owner's answer still wins."""
        groups: dict[str, list[DraftLine]] = {}
        for line in self.lines:
            if line.conflict and len(line.candidates) == 2 and line.mapping_key not in self.o.category_overrides:
                groups.setdefault(line.mapping_key, []).append(line)
        for key, lines in groups.items():
            label_cat, section_cat = (target_from_value(c) for c in lines[0].candidates)
            if label_cat not in self._SWAPPABLE or section_cat not in self._SWAPPABLE or label_cat is section_cat:
                continue
            distinguishing = False
            proven = True
            for line in lines:
                total = next((t for t in self.totals if t.kind == "group" and t.is_section and t.target == section_cat
                              and t.period_key == line.period_key and any(c is line for c in t.children)), None)
                stated = self.value(total.cell)[0] if total is not None else None
                parts = [self.value(c.cell)[0] for c in total.children] if total is not None else []
                if stated is None or any(p is None for p in parts) or sum(parts, Decimal(0)) != stated:
                    proven = False
                    break
                mine = self.value(line.cell)[0]
                distinguishing = distinguishing or bool(mine)
            if not proven or not distinguishing:
                continue
            for line in lines:
                line.target, line.basis, line.conflict = section_cat, "section_total", False
                line.notes.append("Placed by the file's own grouping: its printed total includes this line.")
            self.issues.append(make_issue(
                "PLACED_BY_PRINTED_TOTAL",
                f"“{lines[0].mapping_label}” sounds like {DISPLAY_NAMES[str(label_cat)].lower()} but your file lists it under "
                f"{DISPLAY_NAMES[str(section_cat)].lower()}, and that section's printed total includes it in every period, so it is "
                "counted there. You can change it."))

    def _same_row(self, a: list[DraftLine], b: list[DraftLine]) -> bool:
        if not a or len(a) != len(b) or a[0].mapping_key != b[0].mapping_key:
            return False
        left = {l.period_key: self.value(l.cell)[0] for l in a}
        right = {l.period_key: self.value(l.cell)[0] for l in b}
        return left == right and any(v is not None for v in left.values())

    def categories(self) -> None:
        self.evidence()
        self._between_results(self._rows())
        pending: dict[str, list[DraftLine]] = {}
        self._place_by_printed_total()
        for line in self.lines:
            answer = self.o.category_overrides.get(line.mapping_key)
            if answer == IGNORE:
                line.excluded = True
                line.basis = "override"
                ref = line.source.ref if line.source else None
                self.excluded.append(ExcludedItem(ref, line.label, "left out by the owner"))
                continue
            if answer:
                line.target, line.basis, line.conflict = target_from_value(answer), "override", False
            elif line.target is None or line.conflict:
                pending.setdefault(line.mapping_key, []).append(line)
                continue
            if isinstance(line.target, StatedMeasure) and line.role is LineRole.DETAIL:
                line.role = stated_role(line.target)
        for key, lines in pending.items():
            first = lines[0]
            if first.conflict and len(first.candidates) == 2:
                label_category, section_category = first.candidates
                question = (f"\u201c{first.mapping_label}\u201d sounds like {DISPLAY_NAMES[label_category].lower()} but is "
                            f"listed under {DISPLAY_NAMES[section_category].lower()}. Which is it?")
            elif first.candidates:
                question = (f"Which category is \u201c{first.mapping_label}\u201d? It could be "
                            + " or ".join(DISPLAY_NAMES[c].lower() for c in first.candidates) + ".")
            else:
                question = f"Which category is \u201c{first.mapping_label}\u201d?"
            refs = [line.source.ref for line in lines if line.source]
            self.questions.append(Clarification(
                id=f"category:{key}", kind="category", question=question, subject=first.mapping_label,
                options=category_options(first.candidates), answer_field="category_overrides", answer_key=key,
                locations=tuple(dict.fromkeys(refs))[:_MAX_LOCATIONS], blocking=True,
            ))

    # ------------------------------------------------------------------ 3b. "Total ..." detail rows

    def total_rows(self) -> None:
        """A "Total ..." row filed as a detail line, among other lines of its category and period,
        would be added to the lines it totals. It becomes a stated subtotal only when the file gave
        no role and the label plainly names its own category ("Total revenue" / revenue); otherwise
        the owner answers. A row with no other line it could be totalling stays a line."""
        counts: dict[tuple[str, Category], int] = {}
        for line in self.active():
            if line.role is LineRole.DETAIL and isinstance(line.target, Category):
                counts[(line.period_key, line.target)] = counts.get((line.period_key, line.target), 0) + 1
        for line in self.active():
            if not (line.total_like and line.role is LineRole.DETAIL and isinstance(line.target, Category)):
                continue
            if counts[(line.period_key, line.target)] < 2:
                continue
            answer = self.o.row_roles.get(line.source.row)
            info = classify_label(line.label)
            plain = info.inner_key == "" or info.inner_target == line.target
            if answer == "subtotal" or (answer is None and plain and not line.role_explicit):
                line.role, line.basis = LineRole.STATED_SUBTOTAL, "total_label"
                line.notes.append("Line role set by the owner's answer." if answer else
                                  "Read as the stated total of the other lines in its category.")
            elif answer == "detail":
                line.notes.append("Line role set by the owner's answer.")
            else:
                self.questions.append(total_row_question(
                    line.source.row, line.label, str(line.target), line.source.ref))

    # ------------------------------------------------------------------ 4. totals

    @staticmethod
    def _measure_for(categories: set) -> Category | StatedMeasure | None:
        if categories == {Category.REVENUE}:
            return Category.REVENUE
        if categories == {Category.REVENUE, Category.REVENUE_ADJUSTMENT}:
            return StatedMeasure.NET_REVENUE
        if len(categories) == 1:
            return next(iter(categories))
        return None

    @staticmethod
    def _scope(measure) -> set:
        if measure is StatedMeasure.NET_REVENUE:
            return {Category.REVENUE, Category.REVENUE_ADJUSTMENT}
        return {measure}

    def _net_of_returns(self, total: DraftTotal, active: list[DraftLine]) -> bool:
        """True when a revenue total equals the sales lines minus the returns lines exactly (returns present), with
        every amount present: a net revenue figure, not total sales."""
        stated, _ = self.value(total.cell)
        here = [l for l in active if l.period_key == total.period_key and l.role is LineRole.DETAIL]
        sales = [l for l in here if l.target is Category.REVENUE]
        returns = [l for l in here if l.target is Category.REVENUE_ADJUSTMENT]
        if stated is None or not sales or not returns:
            return False
        values = [self.value(l.cell)[0] for l in sales + returns]
        if any(v is None for v in values):
            return False
        net = sum(values[:len(sales)], Decimal(0)) - sum((abs(v) for v in values[len(sales):]), Decimal(0))
        return net == stated

    def _all_costs_total(self, total: DraftTotal, active: list[DraftLine]) -> bool:
        """True when a "Total ..." filed as operating expenses equals cost of goods sold + operating + other expenses
        exactly (and not operating expenses alone), with every amount present."""
        stated, _ = self.value(total.cell)
        here = [l for l in active if l.period_key == total.period_key and l.role is LineRole.DETAIL]
        costs = [l for l in here if l.target in (Category.COGS, Category.OPEX, Category.OTHER_EXPENSE)]
        if stated is None or not any(l.target is Category.COGS for l in costs):
            return False
        values = [self.value(l.cell)[0] for l in costs]
        if any(v is None for v in values):
            return False
        return sum(values, Decimal(0)) == stated  # with cost of goods sold present, never the operating expenses alone

    def _stated_line(self, total: DraftTotal, target, basis: str) -> None:
        self.lines.append(DraftLine(
            order=total.order, period_key=total.period_key, label=total.label, mapping_key=total.mapping_key,
            mapping_label=total.label, role=stated_role(target) if isinstance(target, StatedMeasure) else LineRole.STATED_SUBTOTAL,
            target=target, basis=basis, section=total.section, cell=total.cell, source=total.source,
        ))

    def _check_locally(self, total: DraftTotal, why: str) -> None:
        stated, _ = self.value(total.cell)
        parts = [self.value(child.cell)[0] for child in total.children]
        if total.cell.kind == "blank":
            pass
        elif total.cell.kind in ("invalid", "percent"):
            self.set_aside(total.source, total.cell.reason, "The total was not checked.")
        elif stated is None or any(part is None for part in parts):
            self.issue("TOTAL_NOT_CHECKED",
                       f"Cell {total.source.ref}: the total could not be checked because a value is missing.", total.source)
        elif sum(parts, Decimal(0)) != stated:
            self.issue("CONFLICTING_TOTAL",
                       f"Cell {total.source.ref} says {decimal_text(stated)} but its {len(parts)} line(s) add up to "
                       f"{decimal_text(sum(parts, Decimal(0)))}. The file contradicts itself.", total.source)
        self.excluded.append(ExcludedItem(total.source.ref, total.label, why))

    def resolve_totals(self) -> None:
        active = self.active()
        for total in self.totals:
            if self._ignored(total.period_key):
                continue
            if total.kind == "group" and total.is_section and isinstance(total.target, Category):
                children = [c for c in total.children if not c.excluded]
                if any(c.target is None or c.conflict for c in children):
                    self._check_locally(total, "a section total; checked against its lines and not used in calculations")
                    continue
                kinds = {c.target for c in children if c.role is LineRole.DETAIL}
                measure = self._measure_for(kinds)
                covered = False
                if measure is not None and len(children) == len(total.children):
                    scope = self._scope(measure)
                    everyone = [l for l in active if l.period_key == total.period_key
                                and l.role is LineRole.DETAIL and l.target in scope]
                    ids = {id(c) for c in children}
                    covered = all(id(l) in ids for l in everyone)
                if covered:
                    self._stated_line(total, measure, "stated_total")
                else:
                    self._check_locally(total, "a section total; checked against its lines and not used in calculations")
            elif total.kind == "group":
                self._check_locally(total, "a group subtotal; checked against its lines and not used in calculations")
            else:
                target = total.target
                if isinstance(target, StatedMeasure):
                    self._stated_line(total, target, "stated_total")
                elif target is Category.REVENUE and self._net_of_returns(total, active):
                    # "TOTAL REVENUE" with returns already taken off (owner's management accounts, 2026-10-12): it is
                    # the net revenue, checked as such, never the sales before returns
                    self._stated_line(total, StatedMeasure.NET_REVENUE, "stated_total")
                    self.issue("NET_REVENUE_TOTAL",
                               f"“{total.label}” has returns already taken off, so it is read as net revenue.",
                               total.source)
                elif target is Category.OPEX and self._all_costs_total(total, active):
                    # "Total Expenses" that includes cost of goods sold (owner's monthly table, 2026-10-12): it equals
                    # every cost line exactly, not the operating expenses alone, so it is a check and never used again
                    self.issue("ALL_COSTS_TOTAL",
                               f"“{total.label}” includes cost of goods sold; it matches all your cost lines "
                               "exactly and is used as a check only.", total.source)
                elif any(l.period_key == total.period_key and l.role is LineRole.DETAIL and l.target is target
                         for l in active):
                    self._stated_line(total, target, "stated_total")
                else:
                    self.lines.append(DraftLine(
                        order=total.order, period_key=total.period_key, label=total.label,
                        mapping_key=total.mapping_key, mapping_label=total.label, role=LineRole.DETAIL,
                        target=target, basis="total_as_line", section=total.section, cell=total.cell,
                        source=total.source, notes=["A total with no lines under it, used as the line itself."],
                    ))
                    self.issue("TOTAL_USED_AS_LINE",
                               f"Cell {total.source.ref}: a total with no lines is used as the line.", total.source)

    # ------------------------------------------------------------------ 5/6. values and cross totals

    def dashes(self) -> None:
        """A dash is zero when every one sits under a stated total that adds up with it as zero: Wages 160,000 + Rent 48,000 +
        Marketing "-" = Total operating expenses 208,000 (live-test samples 02 and 07, 2026-10-19). Whatever a dash was meant to
        say, the total leaves it no other value. A dash with no such total, or a total that does not add up, is still asked."""
        if self.dash_zero is not None:
            return
        dashed = [l for l in self.active() if l.cell is not None and l.cell.kind == "dash"]
        if not dashed:
            return
        proved: dict[int, str] = {}
        for total in self.totals:
            children = total.children
            if self._ignored(total.period_key) or total.cell is None or total.cell.kind != "number" or not any(
                    c.cell is not None and c.cell.kind == "dash" for c in children):
                continue
            if any(c.cell is None or c.cell.kind not in ("number", "dash") for c in children):
                continue   # a blank or unreadable line: this total proves nothing
            if sum((c.cell.value for c in children if c.cell.kind == "number"), Decimal(0)) != total.cell.value:
                return     # the total does not add up with the dash as zero: ask
            proved.update((id(c), total.label) for c in children if c.cell.kind == "dash")
        if all(id(l) in proved for l in dashed):
            self.dash_zero = True
            where = "; ".join(f"{l.label} ({self.d.periods[l.period_key].label if l.period_key in self.d.periods else ''}), "
                              f"under {proved[id(l)]}" for l in dashed[:5])
            self.issues.append(make_issue(
                "DASH_PROVED_ZERO", f"A dash is read as zero because the stated total adds up only that way: {where}."
                + (f" ({len(dashed) - 5} more.)" if len(dashed) > 5 else "")))

    def values(self) -> None:
        for line in self.active():
            if line.cell is None:
                continue
            kind = line.cell.kind
            if kind in ("invalid", "percent"):
                self.set_aside(line.source, line.cell.reason,
                               "Results that need it are unavailable until it is fixed.")
            elif kind == "not_available":
                self.not_available += 1
                line.notes.append("Written as not available; kept as a missing value.")
            line.amount, line.value_state = self.value(line.cell)
            if kind == "dash" and self.o.dash_is_zero is None and self.dash_zero:
                line.notes.append("A dash, read as zero: the stated total adds up only that way.")
            elif kind == "dash" and self.o.dash_is_zero is not None:
                line.notes.append("A dash, read as zero by the owner." if self.o.dash_is_zero
                                  else "A dash, read as missing by the owner.")
        if self.not_available:
            self.issues.append(make_issue(
                "NOT_AVAILABLE_AS_BLANK", f"{self.not_available} cell(s) say not available; they are kept as missing."))
        if self.dash_seen and self.dash_zero is None:
            self.questions.append(Clarification(
                id="values:dash", kind="dash",
                question="Some cells contain only a dash (-). Does a dash mean zero, or a missing value?",
                subject="-", options=(ClarificationOption("yes", "A dash means zero"),
                                      ClarificationOption("no", "A dash means the value is missing")),
                answer_field="dash_is_zero", answer_key=None, locations=(), blocking=True,
            ))
        elif self.dash_seen and self.o.dash_is_zero is not None:
            self.issues.append(make_issue(
                "DASH_RESOLVED", "Dashes were read as " + ("zero" if self.o.dash_is_zero else "missing values") + " (owner's answer)."))

    def cross_totals(self) -> None:
        unchecked = 0
        for check in self.d.checks:
            if check.total.kind in ("invalid", "percent"):
                self.set_aside(check.source, check.total.reason, "The total was not checked.")
                continue
            stated, _ = self.value(check.total)
            parts = [self.value(part)[0] for part in check.parts]
            if stated is None or any(p is None for p in parts):
                unchecked += 1
                continue
            if sum(parts, Decimal(0)) != stated:
                self.issue("CONFLICTING_TOTAL",
                           f"Cell {check.source.ref} ({check.what}) says {decimal_text(stated)} but the cells it totals "
                           f"add up to {decimal_text(sum(parts, Decimal(0)))}.", check.source)
            self.excluded.append(ExcludedItem(check.source.ref, check.what, "a total across periods; checked, not used"))
        if unchecked:
            self.issues.append(make_issue(
                "TOTAL_NOT_CHECKED", f"{unchecked} total(s) across periods could not be checked because a value is missing."))

    def ratios(self) -> None:
        for name, raw, source, keys in self.d.ratios:
            parsed = parse_amount_cell(raw.strip().removesuffix("%"))
            percent = raw.strip().endswith("%")
            stated = parsed.value if parsed.kind == "number" else None
            if stated is not None and percent:
                stated = _EXACT.divide(stated, Decimal(100))
            usable, numerator, denominator = True, Decimal(0), Decimal(0)
            for key in keys:
                span = self.period_of(key)
                here = [line for line in self.active() if span and self.period_of(line.period_key) == span
                        and line.role is LineRole.DETAIL and isinstance(line.target, Category)]
                needed = {Category.REVENUE, Category.REVENUE_ADJUSTMENT, Category.COGS}
                if not name.startswith("gross"):
                    needed.add(Category.OPEX)
                if name.startswith("net"):
                    needed = set(Category)
                if not needed <= {line.target for line in here} or any(
                        line.amount is None for line in here if line.target in needed):
                    usable = False
                    break
                totals = {category: sum((line.amount for line in here if line.target == category), Decimal(0))
                          for category in needed}
                revenue = totals[Category.REVENUE] - sum(
                    abs(line.amount) for line in here if line.target is Category.REVENUE_ADJUSTMENT)
                profit = revenue - totals[Category.COGS]
                if Category.OPEX in needed:
                    profit -= totals[Category.OPEX]
                if name.startswith("net"):
                    profit += totals[Category.OTHER_INCOME] - totals[Category.OTHER_EXPENSE] - totals[Category.TAX]
                numerator += profit
                denominator += revenue
            if stated is None or (not percent and abs(stated) > 1) or not usable or denominator <= 0:
                self.issues.append(make_issue(
                    "RATIO_NOT_CHECKED",
                    f"Cell {source.ref}: margin excluded; its units or component amounts could not be established.",
                    row=source.row, column=source.column))
                continue
            tolerance = _EXACT.divide(
                Decimal(5).scaleb(parsed.value.as_tuple().exponent - 1), Decimal(100 if percent else 1))
            if abs(_EXACT.divide(numerator, denominator) - stated) > tolerance:
                self.issues.append(make_issue(
                    "RATIO_MISMATCH",
                    f"Cell {source.ref}: printed margin does not match profit divided by net revenue; the printed ratio is excluded.",
                    row=source.row, column=source.column))

    # ------------------------------------------------------------------ 7. declarations

    def currency(self) -> Declaration:
        signals = self.d.signals.currencies
        # a pound or euro sign names its currency (a bare $ does not: several currencies share it)
        codes = sorted({_SIGN_CODES.get(code, code) for code in signals if len(code) == 3 or code in _SIGN_CODES})
        dollar, yen = "$" in signals, "¥" in signals
        option = self.o.currency
        if len(codes) > 1:
            self.issues.append(make_issue("CONFLICTING_CURRENCY",
                                          "The file uses more than one currency (" + ", ".join(codes) + "). Solwise never converts currencies."))
            return Declaration(None, "file")
        found = codes[0] if codes else None
        chosen, source = (option, "option") if option else (found, "file")
        if option and found and option != found:
            self.issues.append(make_issue("CONFLICTING_CURRENCY", f"The file says {found} but the answer given was {option}."))
            return Declaration(None, "file")
        if chosen and dollar and chosen not in DOLLAR_CURRENCIES:
            self.issues.append(make_issue("CONFLICTING_CURRENCY", f"The amounts use $ but the currency is {chosen}."))
            return Declaration(None, source)
        if chosen and yen and chosen not in YEN_YUAN_CURRENCIES:
            self.issues.append(make_issue("CONFLICTING_CURRENCY", f"The amounts use ¥ but the currency is {chosen}."))
            return Declaration(None, source)
        if chosen is None:
            self.questions.append(Clarification(
                id="currency", kind="currency",
                question=("Which currency are the amounts in? Solwise analyses US dollars, pounds and euros and never "
                          "converts currencies." + (" The amounts use $, which several currencies share." if dollar else "")),
                subject=None, options=(ClarificationOption("USD", "US dollars (USD)"), ClarificationOption("GBP", "Pounds (GBP)"),
                                    ClarificationOption("EUR", "Euros (EUR)")),
                answer_field="currency", answer_key=None, locations=(), blocking=True, free_text=True,
            ))
            return Declaration(None, "none")
        if chosen not in SUPPORTED_CURRENCIES:
            self.issues.append(make_issue("UNSUPPORTED_CURRENCY",
                                          f"The amounts are in {chosen}. Solwise analyses USD, GBP and EUR and does not convert currencies."))
        return Declaration(chosen, source)

    def unit_scale(self) -> Declaration:
        units = sorted(self.d.signals.units)
        option = self.o.unit_scale
        if len(units) > 1:
            self.issues.append(make_issue("CONFLICTING_UNIT_SCALE", "The file declares more than one unit (for example thousands and millions)."))
            return Declaration(None, "file")
        found = units[0] if units else None
        if option and found and option != found:
            self.issues.append(make_issue("CONFLICTING_UNIT_SCALE", f"The file says amounts are in {found}s but the answer given was {option}."))
            return Declaration(None, "file")
        if option or found:
            return Declaration(option or found, "option" if option else "file")
        self.questions.append(Clarification(
            id="unit_scale", kind="unit_scale",
            question="Are the amounts written in exact units, in thousands or in millions? Solwise never guesses this.",
            subject=None,
            options=(ClarificationOption("1", "Exact amounts (units)"), ClarificationOption("1000", "Thousands"),
                     ClarificationOption("1000000", "Millions")),
            answer_field="unit_scale", answer_key=None, locations=(), blocking=True,
        ))
        return Declaration(None, "none")

    def accounting_basis(self) -> Declaration:
        bases = sorted(self.d.signals.bases)
        option = self.o.accounting_basis
        per_row = any(line.row_basis for line in self.lines)
        if per_row:
            if option and any(line.row_basis and line.row_basis != option for line in self.lines):
                self.issues.append(make_issue("CONFLICTING_BASIS", "The file's accounting basis differs from the answer given."))
            return Declaration(bases[0] if len(bases) == 1 else None, "per_row")
        if len(bases) > 1:
            self.issues.append(make_issue("CONFLICTING_BASIS", "The file mentions both cash and accrual basis."))
            return Declaration(None, "file")
        found = bases[0] if bases else None
        if option and found and option != found:
            self.issues.append(make_issue("CONFLICTING_BASIS", f"The file says {found} basis but the answer given was {option}."))
            return Declaration(None, "file")
        if option or found:
            return Declaration(option or found, "option" if option else "file")
        self.questions.append(Clarification(
            id="accounting_basis", kind="accounting_basis",
            question="Is this statement on a cash or an accrual basis? If you do not know, it is shown as unknown.",
            subject=None, options=(ClarificationOption("cash", "Cash"), ClarificationOption("accrual", "Accrual")),
            answer_field="accounting_basis", answer_key=None, locations=(), blocking=False,
        ))
        return Declaration(None, "none")

    # ------------------------------------------------------------------ 8/9. signs and precision

    def negative_costs_reconcile(self, costs) -> bool:
        period_keys = {line.period_key for line in costs}
        if len(period_keys) < 2:
            return False
        for key in period_keys:
            here = [line for line in self.active() if line.period_key == key]
            details = [line for line in here if line.role is LineRole.DETAIL and isinstance(line.target, Category)]
            if any(line.amount is None for line in details):
                return False
            totals = {category: sum((line.amount for line in details if line.target == category), Decimal(0))
                      for category in Category}
            if not any(line.target is Category.REVENUE for line in details):
                return False
            revenue = totals[Category.REVENUE] - sum(
                abs(line.amount) for line in details if line.target is Category.REVENUE_ADJUSTMENT)
            gross = revenue + totals[Category.COGS]
            operating = gross + totals[Category.OPEX]
            net = operating + totals[Category.OTHER_INCOME] + totals[Category.OTHER_EXPENSE] + totals[Category.TAX]
            expected = {StatedMeasure.NET_REVENUE: revenue, StatedMeasure.GROSS_PROFIT: gross,
                        StatedMeasure.OPERATING_PROFIT: operating, StatedMeasure.NET_PROFIT: net}
            stated = [line for line in here if line.role is not LineRole.DETAIL and line.target in expected]
            if sum(line.target is StatedMeasure.NET_PROFIT and line.amount is not None for line in stated) != 1:
                return False
            if any(line.amount is None or line.amount != expected[line.target] for line in stated):
                return False
        return bool(costs)

    def signs(self) -> None:
        costs = [l for l in self.active() if l.role is LineRole.DETAIL and l.target in COST_CATEGORIES
                 and l.amount is not None and l.amount != 0]
        if not costs:
            return
        negative = [l for l in costs if l.amount < 0]
        positive = [l for l in costs if l.amount > 0]
        if self.o.costs_are_negative is True:
            if positive:
                self.issue("SIGN_CONVENTION_MISMATCH",
                           f"Costs were declared as written negative, but cell {positive[0].source.ref} is positive.",
                           positive[0].source)
                return
            flipped = 0
            for line in self.active():
                if line.target in COST_CATEGORIES and line.amount is not None and line.amount != 0:
                    line.amount = -line.amount
                    line.notes.append("Written as a negative cost; reversed by the owner's answer.")
                    flipped += 1
            self.issues.append(make_issue("SIGNS_REVERSED", f"{flipped} cost amount(s) written as negatives were made positive."))
        elif self.o.costs_are_negative is None and negative and not positive:
            if self.negative_costs_reconcile(costs):
                for line in self.active():
                    if line.target in COST_CATEGORIES and line.amount is not None and line.amount < 0:
                        line.amount = -line.amount
                        line.notes.append("Negative cost sign normalized after reconciling the file's printed results; original sign retained in source.")
                self.issues.append(make_issue(
                    "SIGNS_REVERSED",
                    "Costs are written as negatives (in brackets). They are read as costs because the statement's printed results add "
                    "up only that way; the file's own figures are kept as written."))
                return
            self.questions.append(Clarification(
                id="signs:costs", kind="sign_convention",
                question=("Every cost in this file is a negative number. Are costs written as negatives (so Solwise "
                          "should treat them as positive costs)?"),
                subject=None, options=_YES_NO, answer_field="costs_are_negative", answer_key=None,
                locations=tuple(l.source.ref for l in negative if l.source)[:_MAX_LOCATIONS], blocking=True,
            ))

    def precision(self, currency: str | None, unit: int | None) -> None:
        if currency not in CURRENCY_EXPONENTS or unit is None:
            return
        factor = Decimal(unit) * Decimal(10) ** CURRENCY_EXPONENTS[currency]
        for line in self.active():
            if line.amount is None:
                continue
            scaled = _EXACT.multiply(line.amount, factor)
            if scaled != scaled.to_integral_value(context=_EXACT):
                self.issue("EXCESS_PRECISION",
                           f"Cell {line.source.ref if line.source else ''} has more decimal places than the currency and units "
                           "allow. It was not rounded.", line.source)
            elif abs(scaled) > _MAX_ABS_MINOR:
                self.issue("AMOUNT_OUT_OF_RANGE", f"Cell {line.source.ref if line.source else ''} is too large.", line.source)

    # ------------------------------------------------------------------ 10. missing categories

    def _period_hint(self, ref) -> str | None:
        """A hint, never an answer: a bare month-end date under a title that states one period length (for example "For
        the year ended 31 December 2025") would be the same length ending that day, if the column has the title's length."""
        title = self.d.title_period
        if title is None or ref.parse is None or ref.parse.kind != "ambiguous" or "single date" not in ref.parse.reason:
            return None
        read = parse_date(ref.label, self.o.date_order)
        if read is None or read.value is None or read.value != _month_end(read.value.year, read.value.month):
            return None
        t_start, t_end, t_text = title
        months = (t_end.year - t_start.year) * 12 + t_end.month - t_start.month + 1
        if t_start.day != 1 or t_end != _month_end(t_end.year, t_end.month) or not 1 <= months <= 12:
            return None
        year, month = _add_months(read.value.year, read.value.month, -(months - 1))
        start = date(year, month, 1)
        shown = lambda d: f"{d.day} {d.strftime('%b')} {d.year}"  # noqa: E731
        return (f"The title says “{t_text}” ({months} months). If this column is also {months} months long, it is "
                f"{shown(start)} to {shown(read.value)}. Check it, then type it below.")

    def missing(self) -> None:
        if any(q.kind in ("category", "period", "calendar_periods", "date_order") for q in self.questions):
            return  # ask once the lines and periods are settled
        periods: dict[str, tuple[date, date]] = {}
        keys: dict[str, str] = {}
        for key, ref in self.d.periods.items():
            if ref.resolved and not ref.ignored:
                pid = period_id_for(*ref.resolved)
                periods[pid] = ref.resolved
                keys.setdefault(pid, key)
        present: dict[str, set] = {pid: set() for pid in periods}
        for line in self.active():
            span = self.period_of(line.period_key)
            if span and line.role is LineRole.DETAIL and isinstance(line.target, Category):
                present[period_id_for(*span)].add(line.target)
        proved = self._net_profit_proves_nothing_else(periods)
        gaps = [str(c) for c in Category if any(c not in present[pid] and pid not in proved for pid in periods)
                and str(c) not in self.o.declared_zero_categories]
        if gaps and self.o.statement_complete is None:
            self.questions.append(complete_question(gaps))
        for category in Category:
            absent = sorted(pid for pid in periods if category not in present[pid])
            if not absent:
                continue
            value = str(category)
            proved_here = [pid for pid in absent if pid in proved]
            # step 17: with no contradicting period, the periods whose printed net profit proves it; the rest are asked
            if (value not in self.o.declared_zero_categories and proved_here
                    and (len(proved_here) == len(absent) or not self._np_contradicted)):
                for pid in proved_here:
                    self.lines.append(DraftLine(
                        order=10**9 + len(self.lines), period_key=keys[pid],
                        label=f"{DISPLAY_NAMES[value]} (none, per your net profit)", mapping_key="", mapping_label="",
                        role=LineRole.DETAIL, target=category, basis="zero_from_net_profit", amount=Decimal(0),
                        value_state="explicit_zero", source_id=f"netprofit:{value}:{pid}",
                        notes=["Zero: your file's own net profit equals its revenue minus the costs it lists."],
                    ))
                self.issues.append(make_issue(
                    "ZERO_FROM_NET_PROFIT",
                    f"{DISPLAY_NAMES[value]}: none in your file, and your net profit equals revenue minus the costs "
                    "listed, so it is counted as zero" + ("" if len(proved_here) == len(absent) else " in the periods where it does")
                    + "."))
                rest = [pid for pid in absent if pid not in proved]
                if rest:
                    self.questions.append(missing_question(value, rest))
                continue
            if value not in self.o.declared_zero_categories and self.o.statement_complete is not True:
                self.questions.append(missing_question(value, absent))
                continue
            for pid in absent:
                self.lines.append(DraftLine(
                    order=10**9 + len(self.lines), period_key=keys[pid],
                    label=f"{DISPLAY_NAMES[value]} (none, declared by owner)", mapping_key="", mapping_label="",
                    role=LineRole.DETAIL, target=category, basis="declared_zero", amount=Decimal(0),
                    value_state="explicit_zero", source_id=f"declared:{value}:{pid}",
                    notes=["Declared zero by the owner; not in the uploaded file."],
                ))
            self.issues.append(make_issue(
                "DECLARED_ZERO", f"{DISPLAY_NAMES[value]}: the owner declared zero for {len(absent)} period(s) with no lines."))

    def _net_profit_proves_nothing_else(self, periods: dict[str, tuple[date, date]]) -> set[str]:
        """Periods whose stated net profit equals revenue - refunds + other income - every cost line, exactly, with
        every amount present: the statement itself then says it has no other items (owner, 2026-10-12)."""
        proved = set()
        self._np_contradicted = False   # a period with a printed net profit and every amount present that does NOT add up
        for pid, span in periods.items():
            here = [l for l in self.active() if self.period_of(l.period_key) == span]
            stated = [l.amount for l in here if l.target is StatedMeasure.NET_PROFIT and l.role is not LineRole.DETAIL]
            details = [l for l in here if l.role is LineRole.DETAIL and isinstance(l.target, Category)]
            if len(stated) != 1 or stated[0] is None or not details or any(l.amount is None for l in details):
                continue
            total = Decimal(0)
            for l in details:
                if l.target in (Category.REVENUE, Category.OTHER_INCOME):
                    total += l.amount
                elif l.target is Category.REVENUE_ADJUSTMENT:
                    total -= abs(l.amount)
                else:
                    total -= l.amount
            if total == stated[0]:
                proved.add(pid)
            else:
                self._np_contradicted = True
        return proved

    # ------------------------------------------------------------------ result

    def mapping(self) -> tuple[MappingDecision, ...]:
        decisions: dict[str, dict] = {}
        for line in self.lines:
            if not line.mapping_key:
                continue
            d = decisions.setdefault(line.mapping_key, {"label": line.mapping_label, "rows": set(), "line": line})
            if line.source:
                d["rows"].add(line.source.row)
        out = []
        for key, d in decisions.items():
            line = d["line"]
            if line.excluded:
                status, target = "ignored", None
            elif line.target is None or line.conflict:
                status, target = "needs_answer", None
            else:
                status, target = "mapped", str(line.target)
            out.append(MappingDecision(key, d["label"], target, line.basis, tuple(sorted(d["rows"]))[:50], status))
        return tuple(out)

    def emit(self, currency: str, unit: int, basis: str | None) -> tuple[bytes, list[CanonicalRecord]]:
        final = []
        for line in self.active():
            span = self.period_of(line.period_key)
            if span is not None:
                final.append((span, line))
        final.sort(key=lambda item: (item[0][0], item[0][1], item[1].order))
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(CANONICAL_HEADER)
        records = []
        for index, (span, line) in enumerate(final):
            role = line.role
            if isinstance(line.target, StatedMeasure) and role is LineRole.DETAIL:
                role = stated_role(line.target)
            amount = "" if line.amount is None else decimal_text(line.amount)
            source_id = line.source_id or (line.source.ref if line.source else "")
            writer.writerow([
                span[0].isoformat(), span[1].isoformat(), line.label, CANONICAL_CATEGORY_TEXT[line.target],
                line.subcategory or "", amount, currency, str(unit), str(role), line.row_basis or basis or "",
                source_id,
            ])
            number = index + 2
            records.append(CanonicalRecord(
                engine_line_id=f"L{number:05d}", canonical_row=number, period_id=period_id_for(*span),
                account=line.label, category=str(line.target), subcategory=line.subcategory, line_role=str(role),
                amount=amount, value_state=line.value_state, source=line.source,
                original_label=line.mapping_label or line.label, section=line.section,
                mapping_basis=line.basis, notes=tuple(line.notes),
            ))
        return buffer.getvalue().encode("utf-8"), records


def finish(draft: Draft, options: ImportOptions, limits: ImportLimits, *, sha: str, encoding: str | None,
           delimiter: str | None) -> ImportResult:
    f = _Finisher(draft, options, limits)
    f.periods()
    f.childless_totals()
    f.categories()
    f.total_rows()
    f.duplicates()
    f.dashes()
    f.resolve_totals()
    f.values()
    f.cross_totals()
    currency = f.currency()
    unit = f.unit_scale()
    basis = f.accounting_basis()
    f.signs()
    f.precision(currency.value, unit.value)
    f.missing()
    f.ratios()
    if not f.active():
        f.issues.append(make_issue("NO_DATA_ROWS", "No statement lines were found."))
    if len(f.active()) > ENGINE_MAX_ROWS:
        f.issues.append(make_issue(
            "TOO_MANY_RECORDS", f"The statement would have more than {ENGINE_MAX_ROWS} lines; split it into smaller files."))

    questions = sorted(f.questions, key=lambda q: not q.blocking)
    if len(questions) > limits.max_clarifications:
        questions = questions[: limits.max_clarifications]
    blocked = any(i.blocking for i in f.issues)
    status = (ImportStatus.REJECTED if blocked else
              ImportStatus.NEEDS_CLARIFICATION if any(q.blocking for q in questions) else ImportStatus.READY)
    canonical, records = None, []
    if status is ImportStatus.READY:
        canonical, records = f.emit(currency.value, unit.value, basis.value if basis.source != "per_row" else None)
        try:
            read_csv(canonical)
        except CsvReadError as exc:  # a bug, never expected: refuse rather than hand the engine bad input
            f.issues.append(make_issue("CANONICAL_OUTPUT_INVALID", f"Internal check failed ({exc.code})."))
            status, canonical, records = ImportStatus.REJECTED, None, []

    period_ids = {}
    detected: dict[str, DetectedPeriod] = {}
    for key, ref in draft.periods.items():
        if ref.resolved and not ref.ignored:
            pid = period_id_for(*ref.resolved)
            period_ids[key] = pid
            detected.setdefault(pid, DetectedPeriod(pid, ref.resolved[0], ref.resolved[1], ref.label, ref.source))
    columns = tuple(
        DetectedColumn(c.index, c.header, c.role, period_ids.get(c.period_id) if c.period_id else None)
        for c in draft.columns
    )
    return ImportResult(
        status=status, layout=draft.layout, canonical_csv=canonical, passthrough=False,
        records=tuple(records), periods=tuple(sorted(detected.values(), key=lambda p: (p.start, p.end))),
        columns=columns, mapping=f.mapping(), excluded=tuple(f.excluded), issues=tuple(f.issues),
        clarifications=tuple(questions), currency=currency, unit_scale=unit, accounting_basis=basis,
        source_sha256=sha, encoding=encoding, delimiter=delimiter,
    )
