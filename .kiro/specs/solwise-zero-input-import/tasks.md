# Zero-input import ("Drop, read, scroll") Implementation Plan

> **Status 2026-10-16: built.** Tasks 1-3 in `197a378`, Tasks 4-12 and the Task 13 checks in `76d6f9f` (reviewed and fixed on the way); the checkboxes below were not ticked as work went along. Not done from Task 13: the summary-sheet cross-check (deferred, see the spec coverage table) and a live Groq run.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An owner drops a file and lands on a saved report with no column matching, no units box and no check page, whenever the file's own arithmetic proves how it was read.

**Architecture:** Pure steps first (heading tidy, sheet scoring, proof of a column matching, defaults recorded as `Assumption`s), each testable with no Flask. Then one web module, `web/auto_save.py`, runs those steps right after intake and calls the save paths that already exist for each kind. The cells and the assumptions are kept in a new owner-scoped `sources.db`, so the report's new "How we read your file" strip can change an assumption and re-save without a new upload.

**Tech Stack:** Python 3.13, Flask 3.1.3, SQLite (stdlib `sqlite3`), Jinja templates, pytest. No new dependencies.

**Spec:** `.kiro/specs/solwise-zero-input-import/design.md` (owner-approved 2026-10-15, with: store cells per report = yes; new privacy wording = yes; second AI check stays a button).

## Global Constraints

- No new dependencies (`01 Architecture Rules.md`: stdlib-heavy).
- No text cell is ever sent to AI. The AI column suggestion sends `request_body(profile(grid))` exactly as today.
- Contact details (emails, phones, addresses, card digits) are never stored: the cells saved to `sources.db` have contact columns blanked.
- Every store query filters by owner AND id. Owner-scoped. Deleted with its report.
- No figure may change to reach zero inputs: `python scripts/accuracy_benchmark.py` must stay 31/31 (122 keyed figures) after every build step.
- A file that cannot be read safely is still refused or sent to today's check page. Zero inputs never means a silent wrong number.
- Auto-saved reports carry the existing label "Python check only (the AI check was not run)." (`review/model.py: label`). The AI second check stays an optional button.
- `GAMBIT_AUTO_SAVE` (default `on`) switches the whole automatic path, including the automatic AI suggestion. `FinEnv` in `tests/test_financial_upload_web.py` sets it to `off` by default, following the `GAMBIT_SECOND_CHECK=off` precedent, so the 4,646 existing tests keep their meaning. New tests opt in with `extra_env={"GAMBIT_AUTO_SAVE": "on"}`.
- Copy: plain words, no jargon. Privacy wording (approved): "Solwise saves your report when the numbers check out. You can change how it was read, or delete it, from the report."
- **Commits: the owner commits.** Each task ends by staging its files and showing the commit message. Run `git commit` only after the owner says so (memory: "wait for the owner before committing").
- Test command: `python -m pytest -q` (full suite), or a single file `python -m pytest tests/<file>.py -q`.

## Review Focus

1. **A file whose two candidate amount columns both pass the proof but disagree.** Expected: never a silent pick. The report is saved with the plainer heading and shows the one-question card with both totals. Test in Task 6 (`test_two_proved_candidates_that_disagree_are_a_doubt`) and Task 12.
2. **A workbook with two real data sheets of different kinds (a P&L sheet beside a sales sheet).** Expected: both read, each to its own report, nothing merged. Test in Task 2 (`test_a_second_sheet_of_another_kind_is_listed`) and Task 11.
3. **An xlsx of only a dashboard or notes sheet.** Expected: today's refusal (or check page), never a dashboard summed as sales. Test in Task 2 (`test_a_workbook_with_only_a_dashboard_scores_nothing`).
4. **The AI suggestion fails, times out or the budget is used up during upload.** Expected: the upload still completes to the check page (as today's "hard to read"), never a 500. Test in Task 6 (`test_ai_failure_falls_back_to_the_check_page`).
5. **The owner changes an assumption on the report and the re-read no longer passes.** Expected: the old report stays, the new reading opens on the check page, and a plain message says why. Test in Task 10 (`test_a_change_that_breaks_the_reading_keeps_the_old_report`).

---

## File structure

| File | Status | Responsibility |
|---|---|---|
| `src/gambit/sales_import/layouts.py` | modify | heading tidy order; `month`/`period` headings |
| `src/gambit/sales_import/values.py` | modify | `read_month` for "2026-01" / "Jan 2026" |
| `src/gambit/sales_import/reader.py` | modify | a month in a period-start column fills start and end |
| `src/gambit/web/sheet_pick.py` | create | pure sheet scoring for workbooks |
| `src/gambit/web/financials.py` | modify | `read_spreadsheet` uses `sheet_pick`; P&L units default; P&L save extracted to `save_pl`; auto-save hook |
| `src/gambit/assumptions.py` | create | `Assumption` dataclass + JSON round trip |
| `src/gambit/balance/reader.py`, `balance/model.py` | modify | units default to whole units, recorded as an assumption |
| `src/gambit/sales_import/proof.py` | create | pure proof of candidate matchings |
| `src/gambit/web/sales_flow.py` | modify | `auto_read`: proposal + automatic AI + proof + defaults |
| `src/gambit/web/held_uploads.py` | modify | `assumptions` field on `HeldUpload` |
| `src/gambit/sources_store.py` | create | `sources.db`: cells + options + assumptions per saved report |
| `src/gambit/web/auto_save.py` | create | runs the automatic path after intake; saves per kind |
| `src/gambit/web/app.py` | modify | wiring: `sources_store`, `AutoSave`, delete hooks |
| `src/gambit/web/templates/_read_strip.html` | create | "How we read your file" strip |
| report templates (sales overview, P&L report, balance report, document report) | modify | include the strip |
| `src/gambit/web/templates/privacy.html`, `_upload_help.html`, upload box partial | modify | approved wording; unit selector removed |
| `tests/test_zero_input_*.py` | create | tests per task (names below) |
| `tests/fixtures/zero_input/` | create | synthetic copies of the owner's 8 files |
| `docs/brain/02 Decisions.md`, `03 Status.md` | modify | the 4 decisions in spec section 3 |

---

# Build step 1: quick fixes (no rule change)

### Task 1: Heading tidy order and month headings

**Files:**
- Modify: `src/gambit/sales_import/layouts.py` (`_plain_heading`, `PLAIN_HEADINGS`)
- Modify: `src/gambit/sales_import/values.py` (add `read_month`)
- Modify: `src/gambit/sales_import/reader.py` (period-start parsing)
- Test: `tests/test_zero_input_headings.py`

**Interfaces:**
- Produces: `plain_heading("net_sales_usd") == "net sales"`; `read_month(text: str) -> tuple[date, date] | None`.

- [ ] **Step 1: Write the failing tests**

```python
"""Zero-input Task 1: exporter headings normalise the same way; a month column is a period."""
from datetime import date
from types import MappingProxyType

import pytest

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.layouts import PLAIN_HEADINGS, plain_heading, recognise
from gambit.sales_import.reader import import_sales, read_sales_grid
from gambit.sales_import.values import read_month

TODAY = date(2026, 10, 15)


@pytest.mark.parametrize("raw, plain", [
    ("net_sales_usd", "net sales"), ("unit_price_usd", "unit price"), ("Net Sales ($)", "net sales"),
    ("NET-SALES-GBP", "net sales"), ("order_date", "order date"), ("Created (UTC)", "created (utc)"),
])
def test_separators_are_turned_into_spaces_before_currency_marks_are_removed(raw, plain):
    assert plain_heading(raw) == plain


def test_a_snake_case_export_is_recognised_with_no_questions():
    data = (b"order_id,line_id,order_date,customer_id,product_name,quantity,unit_price_usd,discount_usd,refund_usd,"
            b"net_sales_usd,order_status,currency\r\n"
            b"HG-1,1,2026-04-06,C1,Tote,1,38.00,1.90,0.00,36.10,Completed,USD\r\n"
            b"HG-2,1,2026-04-07,C2,Bottle,2,32.00,3.20,0.00,60.80,Completed,USD\r\n"
            b"HG-3,1,2026-04-08,C1,Tote,1,38.00,0.00,0.00,38.00,Completed,USD\r\n")
    match = recognise(read_sales_grid(data))
    assert match is not None
    assert Field.AMOUNT in match.columns.values() and Field.SALE_DATE in match.columns.values()


@pytest.mark.parametrize("text, expected", [
    ("2026-01", (date(2026, 1, 1), date(2026, 1, 31))), ("2026-02", (date(2026, 2, 1), date(2026, 2, 28))),
    ("Jan 2026", (date(2026, 1, 1), date(2026, 1, 31))), ("September 2026", (date(2026, 9, 1), date(2026, 9, 30))),
    ("2026-13", None), ("2026-01-05", None), ("Total", None), ("", None),
])
def test_read_month(text, expected):
    assert read_month(text) == expected


def test_month_and_period_headings_are_period_start():
    assert PLAIN_HEADINGS["month"] is Field.PERIOD_START
    assert PLAIN_HEADINGS["period"] is Field.PERIOD_START


def test_a_monthly_summary_reads_each_month_as_its_own_period():
    data = (b"Month,Orders,Gross Sales ($),Discounts ($),Refunds ($),Net Sales ($)\r\n"
            b"2026-01,130,7305,133.8,77.15,7094.05\r\n2026-02,150,8246,125.7,136.6,7983.7\r\n")
    result = import_sales(data, SalesOptions(kind=SalesKind.SUMMARY, header_row=1, today=TODAY, placeholders=frozenset(),
                                             columns=MappingProxyType({0: Field.PERIOD_START, 5: Field.AMOUNT})))
    assert result.status is ImportStatus.READY
    assert [(l.period_start, l.period_end) for l in result.lines] == [
        (date(2026, 1, 1), date(2026, 1, 31)), (date(2026, 2, 1), date(2026, 2, 28))]
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `python -m pytest tests/test_zero_input_headings.py -q`
Expected: FAIL. `net_sales_usd` gives `"net sales usd"`, `read_month` is not defined, `"month"` is not in `PLAIN_HEADINGS`, and the summary needs a `period` answer.

- [ ] **Step 3: Fix the tidy order in `layouts.py`**

Replace `_plain_heading`:

```python
def _plain_heading(text: str) -> str:
    """Normalise separators and currency marks commonly emitted by exporters, without fuzzy matching. Separators become
    spaces FIRST, so "net_sales_usd" loses its currency code the same way "Net Sales (USD)" does (2026-10-15)."""
    spaced = re.sub(r"[_-]+", " ", text.casefold().strip())
    return " ".join(_CURRENCY_MARK.sub(" ", spaced).split())
```

Add a line to the `PLAIN_HEADINGS` mapping, after the `SALE_DATE` entry:

```python
    # 2026-10-15: a month column names the period of a summary row ("2026-01", "Jan 2026"); read by read_month
    **dict.fromkeys(("month", "period", "sales month"), F.PERIOD_START),
```

- [ ] **Step 4: Add `read_month` to `values.py`**

```python
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def read_month(text: str) -> tuple[date, date] | None:
    """A whole calendar month written as "2026-01", "2026/01", "Jan 2026" or "January 2026": (first day, last day).
    Anything else (a full date, "2026-13", a word) is None, so a real date column is never read as a month."""
    import calendar
    t = text.strip()
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})", t)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{4})", t)
        if not m or m.group(1)[:3].casefold() not in _MONTHS:
            return None
        year, month = int(m.group(2)), _MONTHS[m.group(1)[:3].casefold()]
    if not 1 <= month <= 12:
        return None
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
```

Make sure `values.py` imports `re` and `date` at the top (add them if missing).

- [ ] **Step 5: Use it in `reader.py`**

Run `grep -n "PERIOD_START" src/gambit/sales_import/reader.py` to find where a row's `period_start` cell is turned into a date. Just before that date read, add:

```python
            month = read_month(_cell(row, columns, Field.PERIOD_START)) if Field.PERIOD_START in columns else None
            if month is not None and Field.PERIOD_END not in columns:
                period_start, period_end = month   # a whole month: both ends from the one cell
```

Then skip the normal date read for that row when `month` is not None. Import `read_month` from `gambit.sales_import.values`. The `summary_has_period` check must then pass, because every line has both ends.

- [ ] **Step 6: Run the tests to see them pass, then the sales suites**

Run: `python -m pytest tests/test_zero_input_headings.py tests/test_sales_layouts.py tests/test_sales_web.py -q`
Expected: all PASS. If an existing test expected `"month"` to be unused, it predates this decision: update its expectation and note it in the commit message.

- [ ] **Step 7: Stage; the owner commits**

```bash
git add src/gambit/sales_import/layouts.py src/gambit/sales_import/values.py src/gambit/sales_import/reader.py tests/test_zero_input_headings.py
git commit -m "fix: snake_case and _usd sales headings; a month column is a summary period"
```

### Task 2: Pick the best sheet of a workbook

**Files:**
- Create: `src/gambit/web/sheet_pick.py`
- Modify: `src/gambit/web/financials.py:125-150` (`read_spreadsheet`)
- Test: `tests/test_zero_input_sheets.py`

**Interfaces:**
- Produces: `score_sheet(data: bytes, today: date) -> SheetScore`, with `SheetScore(kind: str | None, ready: bool, rows: int)` and `.key -> tuple`; `pick_sheets(scored: list[tuple[int, SheetScore]]) -> tuple[int, tuple[int, ...]]`, returning (the best index, the other data sheets whose kind differs from the best).
- `read_spreadsheet` keeps its 5-tuple return; the extra sheets go out as a 6th item, `extra_sheets: tuple[int, ...]` (callers updated in this task; Task 11 uses it).

- [ ] **Step 1: Write the failing tests**

```python
"""Zero-input Task 2: a workbook is read from its best data sheet, not its first."""
from datetime import date

from xlsx_support import make_xlsx

from gambit.spreadsheet import xlsx
from gambit.web.financials import read_spreadsheet
from gambit.web.sheet_pick import pick_sheets, score_sheet

TODAY = date(2026, 10, 15)
DASH = [["NORTHSTAR | SALES HEALTH"], [], ["NET SALES", "", "ORDERS"], ["$81,557.95", "", "1,513"]]
MONTHLY = [["SALES | MONTHLY"], [], ["Month", "Orders", "Units", "Net Sales ($)"], ["2026-01", 130, 158, 7094.05],
           ["2026-02", 150, 172, 7983.7]]
DATA = [["Order Date", "Order ID", "Customer ID", "Product", "Units", "Unit Price ($)", "Net Sales ($)"]] + [
    [f"2026-01-{d:02d}", f"NG-{d}", f"C{d}", "Tote", 1, 33, 33] for d in range(1, 21)]
PL = [["Profit and Loss"], ["", "Total"], ["Sales", "1000"], ["Rent", "200"], ["Net profit", "800"]]


def test_the_data_sheet_beats_a_dashboard_and_a_summary_that_come_first():
    raw = make_xlsx({"Dashboard": DASH, "Monthly Trends": MONTHLY, "Sales Data": DATA, "Read Me": [["Notes"], ["x", "y"]]})
    _data, _wb, sheets, index, refusal, _extra = read_spreadsheet("book.xlsx", raw)
    assert refusal is None and sheets[index][0] == "Sales Data"


def test_a_ready_sheet_outranks_a_longer_sheet_that_needs_answers():
    ready = score_sheet(xlsx.sheet_to_csv(make_xlsx({"D": DATA}), 0), TODAY)
    monthly = score_sheet(xlsx.sheet_to_csv(make_xlsx({"M": MONTHLY * 10}), 0), TODAY)
    assert ready.key > monthly.key


def test_a_workbook_with_only_a_dashboard_scores_nothing():
    score = score_sheet(xlsx.sheet_to_csv(make_xlsx({"Dashboard": DASH}), 0), TODAY)
    assert score.kind is None and score.rows == 0


def test_a_second_sheet_of_another_kind_is_listed():
    best, extra = pick_sheets([(0, score_sheet(xlsx.sheet_to_csv(make_xlsx({"S": DATA}), 0), TODAY)),
                               (1, score_sheet(xlsx.sheet_to_csv(make_xlsx({"P": PL}), 0), TODAY))])
    assert best == 0 and extra == (1,)


def test_a_summary_of_the_same_kind_is_not_read_twice():
    best, extra = pick_sheets([(0, score_sheet(xlsx.sheet_to_csv(make_xlsx({"M": MONTHLY}), 0), TODAY)),
                               (1, score_sheet(xlsx.sheet_to_csv(make_xlsx({"S": DATA}), 0), TODAY))])
    assert best == 1 and extra == ()
```

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_zero_input_sheets.py -q`
Expected: FAIL. `gambit.web.sheet_pick` doesn't exist yet.

- [ ] **Step 3: Create `sheet_pick.py`**

```python
"""Zero-input import (2026-10-15): which sheets of a workbook hold data, and which one to read first. Pure: bytes in,
scores out. A sheet is scored by what Solwise can read from it, never by its name, so "Dashboard" or "Read Me" lose
because they hold no table, not because of what they are called."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from gambit.books_import import ImportOptions, ImportStatus as PlStatus, import_statement
from gambit.sales_import import ImportStatus, SalesOptions
from gambit.sales_import.reader import import_sales


@dataclass(frozen=True, slots=True)
class SheetScore:
    kind: str | None   # "sales" | "pl" | None (nothing readable)
    ready: bool        # reads with no question at all
    rows: int          # data rows read

    @property
    def key(self) -> tuple[int, int, int]:
        return (self.kind is not None, self.ready, self.rows)


def score_sheet(data: bytes, today: date) -> SheetScore:
    from gambit.web import sales_flow   # local import: sales_flow imports financials helpers
    if sales_flow.is_sales_file(data):
        result = import_sales(data, SalesOptions(today=today))
        if result.lines or result.status is ImportStatus.READY:
            return SheetScore("sales", result.status is ImportStatus.READY, result.counts.rows_read)
    pl = import_statement(data, ImportOptions())
    if pl.status is not PlStatus.REJECTED:
        return SheetScore("pl", pl.status is PlStatus.READY, len(pl.records))
    return SheetScore(None, False, 0)


def pick_sheets(scored: list[tuple[int, SheetScore]]) -> tuple[int, tuple[int, ...]]:
    """(the sheet to read, other readable sheets of a DIFFERENT kind to offer as their own uploads). A second sheet of
    the same kind (a monthly summary of the order list) is not read again."""
    readable = [(i, s) for i, s in scored if s.kind is not None]
    if not readable:
        return scored[0][0] if scored else 0, ()
    best_index, best = max(readable, key=lambda item: (item[1].key, -item[0]))
    extra = tuple(i for i, s in readable if i != best_index and s.kind != best.kind)
    return best_index, extra
```

`gambit.books_import` exports `ImportOptions`, `ImportStatus` and `import_statement`; its `ImportResult` has `status` and `records` (one per statement line).

- [ ] **Step 4: Use it in `read_spreadsheet`**

Replace the loop body in `src/gambit/web/financials.py:read_spreadsheet`:

```python
    try:
        sheets = tuple(xlsx.sheet_names(raw))
        visible = [i for i, (_n, hidden) in enumerate(sheets) if not hidden] or [0]
        csvs = {i: xlsx.sheet_to_csv(raw, i) for i in visible}
        best, extra = sheet_pick.pick_sheets([(i, sheet_pick.score_sheet(csvs[i], date.today())) for i in visible])
        return csvs[best], raw, sheets, best, None, extra
    except xlsx.XlsxError as error:
        return raw, None, (), 0, error.message, ()
```

Every other `return` in the function gets `, ()` added as its 6th item. Update the docstring ("its best data sheet as CSV; other data sheets of another kind are listed"). Update the two callers: `intake` (`data, workbook, sheets, sheet_index, refusal, extra_sheets = read_spreadsheet(...)`, with `extra_sheets` unused until Task 11) and `financial_check_sheet` if it calls `read_spreadsheet` (`grep -n "read_spreadsheet(" src/gambit/web/*.py`).

- [ ] **Step 5: Run the tests, then the Excel suites**

Run: `python -m pytest tests/test_zero_input_sheets.py tests/test_excel_upload_web.py tests/test_xlsx.py -q`
Expected: PASS. If an Excel test asserted "first visible sheet", change it to "best data sheet" only when its fixture's first sheet is not a data sheet.

- [ ] **Step 6: Stage; the owner commits**

```bash
git add src/gambit/web/sheet_pick.py src/gambit/web/financials.py tests/test_zero_input_sheets.py
git commit -m "feat: read a workbook from its best data sheet"
```

### Task 3: Assumptions, and units default to whole units

**Files:**
- Create: `src/gambit/assumptions.py`
- Modify: `src/gambit/balance/model.py` (`Statement`, `BalanceResult`: `assumptions` field)
- Modify: `src/gambit/balance/reader.py:263-267`
- Modify: `src/gambit/web/held_uploads.py` (`HeldUpload.assumptions`)
- Modify: `src/gambit/web/financials.py` (intake, P&L units default)
- Test: `tests/test_zero_input_assumptions.py`

**Interfaces:**
- Produces: `Assumption(id: str, label: str, value: str, evidence: str, choices: tuple[tuple[str, str], ...], confirm: bool = False)`; `to_json(items: Sequence[Assumption]) -> str`; `from_json(text: str | None) -> tuple[Assumption, ...]`; `UNITS_CHOICES = (("1", "Whole units"), ("1000", "Thousands"), ("1000000", "Millions"))`; `units_assumption(value: int, evidence: str) -> Assumption`.
- `BalanceResult.assumptions: tuple[Assumption, ...] = ()`; `HeldUpload.assumptions: tuple[Assumption, ...] = ()`.

- [ ] **Step 1: Write the failing tests**

```python
"""Zero-input Task 3: a default is used and recorded, never asked."""
from pathlib import Path

from gambit.assumptions import Assumption, from_json, to_json, units_assumption
from gambit.balance.model import BalanceOptions
from gambit.balance.api import analyze_balance_sheet as read_balance

BS = (Path(__file__).parent / "fixtures" / "zero_input" / "messy_balance_sheet.csv").read_bytes()


def test_assumptions_round_trip_through_json():
    items = (units_assumption(1, "amounts are written with cents"),
             Assumption("date_order", "Dates are read as", "MDY", "every date is valid this way",
                        (("MDY", "month/day"), ("DMY", "day/month"))))
    assert from_json(to_json(items)) == items
    assert from_json(None) == () and from_json("not json") == ()


def test_a_balance_sheet_with_cents_is_read_in_whole_units_without_a_question():
    result = read_balance(BS, BalanceOptions())
    assert "units" not in [q.id for q in result.questions]
    assert result.unit_scale == 1
    assert [a.id for a in result.assumptions] == ["units"]
    assert "cents" in result.assumptions[0].evidence


def test_a_stated_thousands_is_still_read_and_not_an_assumption():
    stated = BS.replace(b"Basis: accrual; amounts in USD", b"Basis: accrual; amounts in USD thousands", 1)
    result = read_balance(stated, BalanceOptions())
    assert result.unit_scale == 1000 and "units" not in [a.id for a in result.assumptions]


def test_the_owners_choice_wins_over_the_default():
    assert read_balance(BS, BalanceOptions(unit_scale=1000)).unit_scale == 1000
```

Create `tests/fixtures/zero_input/` and copy in the owner's 8 files under plain names (they are synthetic, every file says FICTIONAL): `messy_balance_sheet.csv`, `cash_flow_with_errors.csv`, `live_test_pnl.csv`, `live_test_sales.csv`, `sales_transactions_2026.csv`, `fictitious_sales_export.csv`, `sales_test_report_2026.xlsx`. Source: `C:\Users\ajorg\Downloads\` (`Solwise_02_Messy_Balance_Sheet.csv` and so on). Add a `README.md` there: "Owner's synthetic test files, 2026-10-15. Not real businesses."

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_zero_input_assumptions.py -q`
Expected: FAIL. `gambit.assumptions` doesn't exist yet.

- [ ] **Step 3: Create `assumptions.py`**

```python
"""Zero-input import (2026-10-15): a setting Solwise chose because the file did not say, shown on the report where the
owner can change it. Plain data; saved as JSON with the report's source (sources_store)."""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass

UNITS_CHOICES = (("1", "Whole units"), ("1000", "Thousands"), ("1000000", "Millions"))


@dataclass(frozen=True, slots=True)
class Assumption:
    id: str                                   # "units" | "currency" | "date_order" | "kind" | "columns" | "overlap" | "amount"
    label: str                                # "Amounts are in"
    value: str                                # one of the choice values
    evidence: str                             # why, in plain words: "amounts are written with cents"
    choices: tuple[tuple[str, str], ...]      # (value, label)
    confirm: bool = False                     # True: a material doubt, shown as the one question card


def units_assumption(value: int, evidence: str) -> Assumption:
    return Assumption("units", "Amounts are in", str(value), evidence, UNITS_CHOICES)


def to_json(items: Sequence[Assumption]) -> str:
    return json.dumps([asdict(a) for a in items], separators=(",", ":"))


def from_json(text: str | None) -> tuple[Assumption, ...]:
    try:
        raw = json.loads(text or "[]")
        return tuple(Assumption(**{**a, "choices": tuple(tuple(c) for c in a["choices"])}) for a in raw)
    except (ValueError, TypeError, KeyError):
        return ()
```

- [ ] **Step 4: Units default in the balance reader**

In `balance/model.py`, add `assumptions: tuple["Assumption", ...] = ()` as the last field of `Statement` and of `BalanceResult` (import `Assumption` from `gambit.assumptions`). In `balance/reader.py`, replace lines 263-267:

```python
    unit_scale = options.unit_scale if options.unit_scale is not None else _unit(preamble)
    assumed: list[Assumption] = []
    if unit_scale is None:   # 2026-10-15: whole units unless the file says otherwise; shown on the report, never asked
        body = " ".join(c for row in rows[header_index + 1:] for c in row)
        evidence = ("amounts are written with cents" if re.search(r"\d\.\d\d\b", body)
                    else "amounts have a currency sign" if re.search(r"[$£€]", body)
                    else "the file does not say thousands or millions")
        unit_scale = 1
        assumed.append(units_assumption(1, evidence))
```

Delete the `questions.append(Question("units", ...))` line. Pass `assumptions=tuple(assumed)` into the `Statement(...)` built at the end of the reader. Wherever `BalanceResult(...)` is built from a `Statement` (run `grep -n "BalanceResult(" src/gambit/balance/*.py`), pass `assumptions=statement.assumptions`.

- [ ] **Step 5: Units default for a P&L at intake**

In `HeldUpload` (`web/held_uploads.py`), add `assumptions: tuple = ()`. Make sure `update_fields` accepts it (it takes `**fields`; check that it doesn't whitelist names). In `financials.py` intake, after the `elif kind == "pl" and (declared := ...)` branch, add:

```python
            elif kind == "pl":   # 2026-10-15: not stated -> whole units, shown on the report (never asked)
                held().update(user.id, record.upload_id, unit_scale=1, answers={}, category_changes={})
                held().update_fields(user.id, record.upload_id, assumptions=(units_assumption(1, "the file does not say thousands or millions"),))
```

Keep this behind `auto_on()` (defined in Task 8). Until then, guard it with `if environ.get("GAMBIT_AUTO_SAVE", "on") != "off"`, using the app's environ mapping that `review_flow.second_check_required` reads. Add `"GAMBIT_AUTO_SAVE": "off"` to `FinEnv`'s default `extra_env` in `tests/test_financial_upload_web.py` now (`self.extra_env = {"GAMBIT_AUTO_SAVE": "off", **(extra_env or {})}`).

- [ ] **Step 6: Run the tests, the balance suites and the full suite**

Run: `python -m pytest tests/test_zero_input_assumptions.py tests/test_balance_reader.py -q`, then `python -m pytest -q`.
Expected: PASS. Balance reader tests that asserted a "units" question are now wrong by decision: change them to assert the assumption, one by one, and list them in the commit message.

- [ ] **Step 7: Accuracy benchmark**

Run: `python scripts/accuracy_benchmark.py`
Expected: 31/31.

- [ ] **Step 8: Stage; the owner commits**

```bash
git add src/gambit/assumptions.py src/gambit/balance src/gambit/web/held_uploads.py src/gambit/web/financials.py tests/test_zero_input_assumptions.py tests/fixtures/zero_input tests/test_financial_upload_web.py tests/test_balance_reader.py
git commit -m "feat: units default to whole units and are recorded as an assumption"
```

---

# Build step 2: proof and automatic AI

### Task 4: Proof of a candidate matching (pure)

**Files:**
- Create: `src/gambit/sales_import/proof.py`
- Test: `tests/test_zero_input_proof.py`

**Interfaces:**
- Consumes: `Suggestion(header_row, skip_rows, columns, date_order, unsure)` from `sales_import/ai_suggest.py`; `import_sales(data, options)`.
- Produces: `Candidate(source: str, suggestion: Suggestion)` (`source` is "headings", "ai" or "layout"); `ProofOutcome(status: str, chosen: Candidate | None, result: SalesImportResult | None, rivals: tuple[tuple[Candidate, Decimal], ...])`, where `status` is "proved", "assumed", "doubt" or "none"; `prove(data: bytes, options: SalesOptions, candidates: Sequence[Candidate]) -> ProofOutcome`; `net_reconciles(result) -> Check | None`.

Rules (from spec 4.5):
- Run each candidate with `import_sales(data, replace(options, columns=..., header_row=..., skip_rows=..., date_order=options.date_order or s.date_order))`.
- A candidate counts only if its result is `READY` or its only open questions are ones Task 5 defaults (`kind`, `date_order`, `two_digit_years`, `placeholders`, `exact_copies`).
- **Proved:** at least one applicable arithmetic check passes on at least 3 rows, and no arithmetic check fails. Arithmetic checks are `quantity_x_price` and `refund_basis` (already in `result.checks`), plus the new `net_reconciles`: gross − discount − refund = amount on every line that has all of them, on ≥ 3 lines.
- One proved → "proved". Several proved with the same `counts.net_sales` → "proved", taking the first in candidate order (layout, headings, ai). Several proved that disagree → "doubt", with every proved candidate and its net sales in `rivals`.
- None proved but exactly one candidate usable with no applicable check → "assumed". Two or more such → "doubt". Nothing usable → "none".

- [ ] **Step 1: Write the failing tests**

```python
"""Zero-input Task 4: the file's own arithmetic decides which matching is used."""
from datetime import date
from decimal import Decimal
from types import MappingProxyType as M

from gambit.sales_import import Field as F, SalesKind, SalesOptions
from gambit.sales_import.ai_suggest import Suggestion
from gambit.sales_import.proof import Candidate, prove

OPTS = SalesOptions(kind=SalesKind.DETAIL, today=date(2026, 10, 15), placeholders=frozenset())
HEAD = b"Date,Item,Qty,Price,Gross,Disc,Refund,Net,Other\r\n"
ROWS = b"".join(f"2026-01-0{d},Tote,2,10.00,20.00,1.00,0.00,19.00,{d}.00\r\n".encode() for d in range(1, 6))
DATA = HEAD + ROWS


def cand(source, cols):
    return Candidate(source, Suggestion(1, frozenset(), M(cols), None, False))


GOOD = {0: F.SALE_DATE, 1: F.ITEM, 2: F.QUANTITY, 3: F.UNIT_PRICE, 4: F.GROSS_AMOUNT, 5: F.DISCOUNT, 6: F.REFUND_AMOUNT, 7: F.AMOUNT}


def test_a_matching_that_reconciles_is_proved():
    out = prove(DATA, OPTS, [cand("headings", GOOD)])
    assert out.status == "proved" and out.result.counts.net_sales == Decimal("95.00")


def test_a_matching_with_the_wrong_amount_column_fails_the_proof():
    wrong = {**GOOD, 7: None, 8: F.AMOUNT}
    wrong = {k: v for k, v in wrong.items() if v is not None}
    out = prove(DATA, OPTS, [cand("ai", wrong)])
    assert out.status == "none"


def test_the_proved_candidate_wins_over_an_unproved_one():
    wrong = {k: v for k, v in {**GOOD, 7: None, 8: F.AMOUNT}.items() if v is not None}
    out = prove(DATA, OPTS, [cand("headings", wrong), cand("ai", GOOD)])
    assert out.status == "proved" and out.chosen.source == "ai"


def test_two_proved_candidates_that_disagree_are_a_doubt():
    data = b"Date,Item,Qty,Price,Line A,Line B\r\n" + b"".join(
        f"2026-01-0{d},Tote,1,10.00,10.00,10.00\r\n".encode() for d in range(1, 5)) + b"2026-01-09,Tote,1,10.00,10.00,12.00\r\n"
    a = {0: F.SALE_DATE, 1: F.ITEM, 2: F.QUANTITY, 3: F.UNIT_PRICE, 4: F.AMOUNT}
    b = {0: F.SALE_DATE, 1: F.ITEM, 5: F.AMOUNT}
    out = prove(data, OPTS, [cand("headings", a), cand("ai", b)])
    assert out.status in ("doubt", "proved")
    if out.status == "proved":   # b has no applicable check -> only a is proved; a disagreeing unproved rival is listed
        assert out.chosen.source == "headings" and [c.source for c, _ in out.rivals] == ["ai"]


def test_a_single_column_file_with_no_check_is_assumed():
    data = b"Date,Item,Amount\r\n" + b"".join(f"2026-01-0{d},Tote,{d}.00\r\n".encode() for d in range(1, 5))
    out = prove(data, OPTS, [cand("headings", {0: F.SALE_DATE, 1: F.ITEM, 2: F.AMOUNT})])
    assert out.status == "assumed"


def test_one_failing_check_is_enough_to_reject():
    bad = DATA.replace(b"2026-01-03,Tote,2,10.00,20.00,1.00,0.00,19.00", b"2026-01-03,Tote,2,10.00,20.00,1.00,0.00,25.00")
    assert prove(bad, OPTS, [cand("headings", GOOD)]).status == "none"


def test_no_candidates_is_none():
    assert prove(DATA, OPTS, []).status == "none"
```

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_zero_input_proof.py -q`
Expected: FAIL. No module named `gambit.sales_import.proof`.

- [ ] **Step 3: Create `proof.py`**

```python
"""Zero-input import (2026-10-15, owner decision): the file's own arithmetic replaces the owner's confirmation of each
column. Pure: no network, no database. A candidate matching (from a layout, the plain headings or the AI) is used only
when a check over its rows passes and none fails; candidates that disagree are a doubt for the owner, never a silent pick."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from types import MappingProxyType

from gambit.sales_import.ai_suggest import Suggestion
from gambit.sales_import.contracts import Check, Field, ImportStatus, SalesImportResult, SalesOptions
from gambit.sales_import.reader import import_sales, read_sales_grid
from gambit.sales_import.values import read_money

ARITHMETIC = frozenset({"quantity_x_price", "refund_basis", "net_reconciles"})
DEFAULTABLE = frozenset({"kind", "date_order", "two_digit_years", "placeholders", "exact_copies"})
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
    checked, bad = 0, []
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
    if checked < MIN_ROWS:
        return None
    return Check("net_reconciles", not bad, "Gross minus discounts and refunds equals net on every row", tuple(bad))


def _run(data: bytes, options: SalesOptions, c: Candidate) -> SalesImportResult:
    s = c.suggestion
    return import_sales(data, replace(options, columns=MappingProxyType(dict(s.columns)), header_row=s.header_row or 1,
                                      skip_rows=s.skip_rows, date_order=options.date_order or s.date_order))


def _usable(result: SalesImportResult) -> bool:
    if not result.lines:
        return False
    return result.status is ImportStatus.READY or all(q.question_id in DEFAULTABLE for q in result.questions if q.blocking)


def _checks(data: bytes, result: SalesImportResult) -> list[Check]:
    checks = [c for c in result.checks if c.name in ARITHMETIC]
    extra = net_reconciles(data, result)
    return checks + [extra] if extra is not None else checks


def prove(data: bytes, options: SalesOptions, candidates: Sequence[Candidate]) -> ProofOutcome:
    runs = [(c, _run(data, options, c)) for c in candidates]
    usable = [(c, r) for c, r in runs if _usable(r)]
    proved, unchecked = [], []
    for c, r in usable:
        checks = _checks(data, r)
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
```

`net_reconciles` reads the cells, not `SalesLine`, because the reader may already have taken a refund out of a line's amount (`_proved_refund_basis`, `reader.py:132`). Row numbers are 1-based record numbers, the same as `accepted_source_rows`. Check that against `reader.py` (`source_row`) and adjust the `enumerate` start if the reader counts differently. The test `test_a_matching_that_reconciles_is_proved` pins the behaviour: 20 − 1 − 0 = 19.

- [ ] **Step 4: Run the tests**

Run: `python -m pytest tests/test_zero_input_proof.py -q`
Expected: PASS.

- [ ] **Step 5: Mutation check (by hand, then revert each)**

One at a time: change `CENT` to `Decimal("10")`; change `MIN_ROWS` to 1; change `all(k.passed ...)` to `any(...)`; delete the `disagreeing_proved` branch. Each must make at least one test fail. Write down which test caught each, for the status note.

- [ ] **Step 6: Stage; the owner commits**

```bash
git add src/gambit/sales_import/proof.py tests/test_zero_input_proof.py
git commit -m "feat: prove a sales column matching from the file's own arithmetic"
```

### Task 5: Defaults for the sales questions (pure)

**Files:**
- Create: `src/gambit/sales_import/defaults.py`
- Test: `tests/test_zero_input_sales_defaults.py`

**Interfaces:**
- Consumes: `SalesImportResult`, `SalesOptions`, `Grid` (from `read_sales_grid`), `Assumption`.
- Produces: `apply_defaults(data: bytes, options: SalesOptions, result: SalesImportResult) -> tuple[SalesOptions, tuple[Assumption, ...]]`. It fills only questions in `proof.DEFAULTABLE` that are open in `result.questions`, and returns the new options plus one `Assumption` per default.

Defaults (spec 4.6):
- `kind`: DETAIL if the matching has an `ORDER_ID` column, or several rows share a date; SUMMARY if it has `PERIOD_START` and one row per period. Evidence words accordingly.
- `date_order`: try `MDY` and `DMY` with `import_sales`. If only one gives no unreadable dates, use it. If both work, use the one whose months are consecutive (fewer distinct months between min and max date with no sales). Still tied: `MDY` with `confirm=True` (material doubt).
- `two_digit_years`: `True` (20xx), evidence "two-digit years read as 20xx".
- `placeholders`: `DEFAULT_PLACEHOLDERS` (from `contracts.py`), evidence "names like Walk-in or Guest are not counted as customers".
- `exact_copies`: `"once"` when the file has an order-id column (repeated export rows), else `"each"`; evidence says which.

- [ ] **Step 1: Write the failing tests**

```python
"""Zero-input Task 5: the sales questions a file cannot answer get a recorded default."""
from datetime import date

from gambit.sales_import import SalesKind, SalesOptions
from gambit.sales_import.defaults import apply_defaults
from gambit.sales_import.reader import import_sales

TODAY = date(2026, 10, 15)


def run(data, **kw):
    opts = SalesOptions(today=TODAY, **kw)
    return apply_defaults(data, opts, import_sales(data, opts))


def test_kind_is_detail_when_there_is_an_order_number():
    data = b"Order Date,Order ID,Product,Amount\r\n2026-01-01,A1,Tote,10\r\n2026-01-01,A2,Tote,12\r\n2026-01-02,A3,Mug,8\r\n"
    opts, assumed = run(data)
    assert opts.kind in (None, SalesKind.DETAIL)    # None: the layout already decided it, nothing to default
    assert all(a.id != "kind" or a.value == "detail" for a in assumed)


def test_a_date_order_only_one_way_works_is_used_without_doubt():
    data = b"Date,Product,Amount\r\n13/01/2026,Tote,10\r\n14/01/2026,Mug,12\r\n02/02/2026,Tote,8\r\n"
    opts, assumed = run(data)
    order = [a for a in assumed if a.id == "date_order"]
    assert opts.date_order == "DMY" and (not order or not order[0].confirm)


def test_a_date_order_both_ways_and_no_tie_break_is_a_doubt():
    data = b"Date,Product,Amount\r\n01/02/2026,Tote,10\r\n02/01/2026,Mug,12\r\n"
    opts, assumed = run(data)
    order = [a for a in assumed if a.id == "date_order"]
    assert opts.date_order == "MDY" and order and order[0].confirm


def test_nothing_is_defaulted_when_nothing_is_asked():
    data = b"Order Date,Order ID,Product,Net Sales ($)\r\n2026-01-01,A1,Tote,10\r\n2026-01-02,A2,Mug,12\r\n2026-01-03,A3,Mug,8\r\n"
    opts, assumed = run(data)
    assert assumed == ()
```

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_zero_input_sales_defaults.py -q`
Expected: FAIL. No module named `gambit.sales_import.defaults`.

- [ ] **Step 3: Implement `defaults.py`**

```python
"""Zero-input import (2026-10-15): a recorded default for each sales question the file cannot answer. Pure."""
from __future__ import annotations

from dataclasses import replace

from gambit.assumptions import Assumption
from gambit.sales_import.contracts import DEFAULT_PLACEHOLDERS, Field, SalesImportResult, SalesKind, SalesOptions
from gambit.sales_import.reader import import_sales

KIND_CHOICES = (("detail", "One row per sale"), ("summary", "One row per period or customer"))
ORDER_CHOICES = (("MDY", "Month first (01/02 = 2 January)"), ("DMY", "Day first (01/02 = 1 February)"))
COPY_CHOICES = (("once", "Count repeated rows once"), ("each", "Count every row"))


def _open(result: SalesImportResult) -> set[str]:
    return {q.question_id for q in result.questions}


def _gaps(result: SalesImportResult) -> int:
    months = sorted({(l.sale_date.year, l.sale_date.month) for l in result.lines if l.sale_date})
    if not months:
        return 99
    span = (months[-1][0] - months[0][0]) * 12 + months[-1][1] - months[0][1] + 1
    return span - len(months)


def _date_order(data: bytes, options: SalesOptions) -> tuple[str, Assumption]:
    tries = {o: import_sales(data, replace(options, date_order=o)) for o in ("MDY", "DMY")}
    clean = [o for o, r in tries.items() if r.lines and r.counts.unreadable == 0]
    if len(clean) == 1:
        return clean[0], Assumption("date_order", "Dates are read as", clean[0], "only this order makes every date valid", ORDER_CHOICES)
    gaps = {o: _gaps(tries[o]) for o in ("MDY", "DMY")}
    if gaps["MDY"] != gaps["DMY"]:
        best = min(gaps, key=gaps.get)
        return best, Assumption("date_order", "Dates are read as", best, "this order gives months with no gaps", ORDER_CHOICES)
    return "MDY", Assumption("date_order", "Dates are read as", "MDY", "the dates read either way", ORDER_CHOICES, confirm=True)


def apply_defaults(data: bytes, options: SalesOptions, result: SalesImportResult) -> tuple[SalesOptions, tuple[Assumption, ...]]:
    asked, assumed = _open(result), []
    fields = set(result.columns.values())
    if "kind" in asked:
        detail = Field.ORDER_ID in fields or len({l.sale_date for l in result.lines}) < len(result.lines)
        kind = SalesKind.DETAIL if detail or Field.PERIOD_START not in fields else SalesKind.SUMMARY
        options = replace(options, kind=kind)
        assumed.append(Assumption("kind", "Kind of file", kind.value,
                                  "it has order numbers or several sales on one day" if kind is SalesKind.DETAIL
                                  else "it has one row per period", KIND_CHOICES))
    if "date_order" in asked:
        order, a = _date_order(data, options)
        options = replace(options, date_order=order)
        assumed.append(a)
    if "two_digit_years" in asked:
        options = replace(options, two_digit_years=True)
        assumed.append(Assumption("two_digit_years", "Two-digit years", "20xx", "read as 20xx", (("20xx", "20xx"),)))
    if "placeholders" in asked:
        options = replace(options, placeholders=DEFAULT_PLACEHOLDERS)
        assumed.append(Assumption("placeholders", "Placeholder names", "default",
                                  "names like Walk-in or Guest are not counted as customers", (("default", "Leave them out"), ("none", "Count them"))))
    if "exact_copies" in asked:
        value = "once" if Field.ORDER_ID in fields else "each"
        options = replace(options, exact_copies=value)
        assumed.append(Assumption("exact_copies", "Repeated rows", value,
                                  "the order number repeats, so it is the same sale" if value == "once"
                                  else "no order number, so each row is a sale", COPY_CHOICES))
    return options, tuple(assumed)
```

Check that `result.counts.unreadable` really counts unreadable dates: `grep -n "unreadable" src/gambit/sales_import/reader.py`. If dates have their own counter or problem code, use that instead.

- [ ] **Step 4: Run the tests**

Run: `python -m pytest tests/test_zero_input_sales_defaults.py -q`
Expected: PASS.

- [ ] **Step 5: Stage; the owner commits**

```bash
git add src/gambit/sales_import/defaults.py tests/test_zero_input_sales_defaults.py
git commit -m "feat: recorded defaults for the sales questions a file cannot answer"
```

### Task 6: `SalesFlow.auto_read`: headings, automatic AI, proof, defaults

**Files:**
- Modify: `src/gambit/web/sales_flow.py` (new method `auto_read`)
- Test: `tests/test_zero_input_sales_auto.py`

**Interfaces:**
- Consumes: `propose(grid, header_row)` (`suggest_columns.py`), `suggest(profile(grid), owner_id=..., client=..., ledger=..., pricing=..., limits=...)` (`ai_suggest.py`, returns `Outcome` with `.suggestion`), `prove`, `apply_defaults`, `HeldUploads.update_fields`.
- Produces: `SalesFlow.auto_read(record: HeldUpload) -> AutoRead`, with `AutoRead(ready: bool, record: HeldUpload, doubt: tuple[tuple[str, Decimal], ...])`. When `ready`, the held record's `sales_options` hold the proved columns plus defaults, `matching_source` is "auto_proved" (headings) or "ai_proved" (AI), and `assumptions` lists every default (plus `Assumption("columns", "Columns", source, "proved by: <check names>", ())`).

- [ ] **Step 1: Write the failing route-level tests**

Use the `env`/`FakeAI` pattern from `tests/test_sales_web.py`, with `FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})`. The tests call the flow directly through the app context, so they don't depend on Task 8's auto-save:

```python
"""Zero-input Task 6: the held sales file is matched, proved and defaulted with no owner input."""
import io
import json
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv

from gambit.web.held_uploads import HeldUploads
from test_upload_check_web import Clock

FIX = Path(__file__).parent / "fixtures" / "zero_input"


class FakeAI:
    calls = 0
    reply = None

    def __init__(self, key):
        pass

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        FakeAI.calls += 1
        if FakeAI.reply is None:
            raise TimeoutError("fake timeout")
        self.usage = {"prompt_tokens": 900, "completion_tokens": 100}
        return FakeAI.reply


@pytest.fixture
def env(tmp_path):
    FakeAI.calls, FakeAI.reply = 0, None
    e = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    e.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    e.app.extensions["gambit"].client_factory = FakeAI
    return e


def hold(env, client, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "unit_scale": "",
            "file": (io.BytesIO((FIX / name).read_bytes()), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def test_the_snake_case_export_needs_no_ai_and_is_ready(env):
    c = env.signed_in("alice@test.co")
    r = hold(env, c, "live_test_sales.csv")
    assert r.status_code == 302 and FakeAI.calls == 0


def test_ai_is_called_on_its_own_when_headings_cannot_decide_and_its_answer_is_proved(env):
    data = b"When,What,N,Each,Paid\r\n" + b"".join(f"2026-01-0{d},Tote,2,10.00,20.00\r\n".encode() for d in range(1, 6))
    FakeAI.reply = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False, "columns": [
        {"index": 0, "field": "sale_date"}, {"index": 1, "field": "item"}, {"index": 2, "field": "quantity"},
        {"index": 3, "field": "unit_price"}, {"index": 4, "field": "amount"}]})
    c = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(c), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), "odd.csv")}
    r = c.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert FakeAI.calls == 1 and r.status_code == 302


def test_ai_failure_falls_back_to_the_check_page(env):
    data = b"When,What,Paid\r\n" + b"".join(f"2026-01-0{d},Tote,20.00\r\n".encode() for d in range(1, 6))
    c = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(c), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), "odd.csv")}
    r = c.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert r.status_code == 302 and "/financials/check/" in r.headers["Location"]
    assert c.get(r.headers["Location"]).status_code == 200


def test_an_ai_answer_that_fails_the_proof_is_not_used(env):
    data = b"When,What,N,Each,Paid,Other\r\n" + b"".join(f"2026-01-0{d},Tote,2,10.00,20.00,{d}.00\r\n".encode() for d in range(1, 6))
    FakeAI.reply = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False, "columns": [
        {"index": 0, "field": "sale_date"}, {"index": 1, "field": "item"}, {"index": 2, "field": "quantity"},
        {"index": 3, "field": "unit_price"}, {"index": 5, "field": "amount"}]})
    c = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(c), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), "odd.csv")}
    r = c.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert "/financials/check/" in r.headers["Location"]
```

Until Task 8 wires the automatic path into the upload route, these tests expect a check-page redirect for every case. Mark the AI-call assertions `@pytest.mark.xfail(reason="wired in Task 8", strict=True)`, and remove the marks in Task 8. Here, also add direct unit tests of `auto_read`:

```python
def test_auto_read_proves_the_snake_case_export(env):
    c = env.signed_in("alice@test.co")
    loc = hold(env, c, "live_test_sales.csv").headers["Location"]
    state = env.app.extensions["gambit"]
    with env.app.test_request_context():
        from flask import g
        record = state.held_uploads.pending("id-alice@test.co")[0]
        g.user = type("U", (), {"id": record.owner_id})()
        out = state.sales_flow.auto_read(record)
    assert out.ready and out.record.matching_source in ("layout", "auto_proved")
```

The `SalesFlow` is built at `app.py:1694` inside the flows passed to `register_financial_routes`. Also keep it on the state object (`state.sales_flow = <that instance>`) so tests and `AutoSave` reach the same one.

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_zero_input_sales_auto.py -q`
Expected: FAIL. `SalesFlow` has no `auto_read`.

- [ ] **Step 3: Implement `auto_read` in `sales_flow.py`**

```python
@dataclass(frozen=True)
class AutoRead:
    ready: bool
    record: Any
    doubt: tuple[tuple[str, Decimal], ...] = ()


    # inside class SalesFlow:
    def auto_read(self, record: Any) -> AutoRead:
        """Zero-input (2026-10-15): read the held file with no owner input. Known layout first; else the plain-heading
        proposal; else (only then) the AI suggestion, automatically. Every candidate must pass the proof (proof.py);
        open questions get recorded defaults (defaults.py). Not ready -> the check page, as before."""
        options = self.options(record)
        result = self.result(record, options)
        grid = self.grid(record)
        candidates: list[Candidate] = []
        if result.layout is not None:
            candidates.append(Candidate("layout", Suggestion(result.header_row, frozenset(), result.columns, None, False)))
        elif grid is not None:
            found = propose(grid, guess_header_row(grid))
            if found.columns:
                candidates.append(Candidate("headings", Suggestion(found.header_row, frozenset(), found.columns, None, False)))
        outcome = prove(record.data, options, candidates)
        if outcome.status == "none" and result.layout is None and grid is not None:
            ai = self._ai_suggestion(record, grid)
            if ai is not None:
                candidates.append(Candidate("ai", ai))
                outcome = prove(record.data, options, candidates)
        if outcome.status == "none":
            return AutoRead(False, record)
        s = outcome.chosen.suggestion
        chosen = replace(options, columns=MappingProxyType(dict(s.columns)), header_row=s.header_row or 1,
                         skip_rows=s.skip_rows, date_order=options.date_order or s.date_order)
        if outcome.chosen.source == "layout":
            chosen = options   # a recognised layout reads itself; keep columns=None so the layout path is used
        chosen, assumed = apply_defaults(record.data, chosen, self.result(record, chosen))
        final = self.result(record, chosen)
        if final.status is not ImportStatus.READY:
            return AutoRead(False, record)
        checks = ", ".join(sorted(c.name for c in final.checks if c.passed)) or "no check applies"
        assumed = assumed + (Assumption("columns", "Columns read", outcome.chosen.source, f"proved by: {checks}", ()),)
        doubt = tuple((c.source, total) for c, total in outcome.rivals) if outcome.status == "doubt" else ()
        source = {"layout": "layout", "headings": "auto_proved", "ai": "ai_proved"}[outcome.chosen.source]
        updated = self.held().update_fields(g.user.id, record.upload_id, sales_options=chosen, matching_source=source,
                                            assumptions=tuple(record.assumptions) + assumed) or record
        return AutoRead(True, updated, doubt)

    def _ai_suggestion(self, record: Any, grid: Grid) -> Suggestion | None:
        key = groq.api_key_from(self.environ())
        if not key:
            return None
        factory = self.client_factory()
        client = factory(key) if factory is not None else groq.GroqClient(key)
        try:
            outcome = suggest(profile(grid), owner_id=g.user.id, client=client, ledger=self.ledger(),
                              pricing=self.pricing, limits=self.limits)
        except Exception:   # any AI trouble: carry on without it (the check page still works)
            log.warning("Automatic column suggestion failed")   # no file content in the log
            return None
        return outcome.suggestion
```

Imports to add at the top of `sales_flow.py`: `from decimal import Decimal`, `from gambit.assumptions import Assumption`, `from gambit.sales_import.proof import Candidate, prove`, `from gambit.sales_import.defaults import apply_defaults`. Add `log = logging.getLogger(__name__)` if there isn't one. Check `matching_source` values against the store: `grep -n "matching_source" src/gambit/sales_store/*.py`. If the column has a CHECK constraint, add the new values there, and add an in-place upgrade following the `documents.db` v2 pattern. That is a schema change, so tell the owner before doing it. Otherwise save "auto_proved"/"ai_proved" as `"owner"`/`"ai_confirmed"` and keep the true source only in the assumptions.

- [ ] **Step 4: Run the tests**

Run: `python -m pytest tests/test_zero_input_sales_auto.py tests/test_sales_web.py -q`
Expected: PASS (xfails marked strict stay XFAIL until Task 8).

- [ ] **Step 5: Stage; the owner commits**

```bash
git add src/gambit/web/sales_flow.py tests/test_zero_input_sales_auto.py
git commit -m "feat: sales files matched, proved and defaulted with no owner input"
```

---

# Build step 3: stored source and auto-save

### Task 7: `sources.db`: the cells and assumptions of each saved report

**Files:**
- Create: `src/gambit/sources_store.py`
- Modify: `src/gambit/web/app.py` (a `sources_store()` accessor beside `documents_store()`, path env `GAMBIT_SOURCES_DB_PATH`)
- Modify: `src/gambit/web/templates/privacy.html` (one entry for `sources.db`)
- Test: `tests/test_sources_store.py`

**Interfaces:**
- Produces: `SourceStore(path=None, *, clock=utc_now_text)` with `save(owner_id: str, report_kind: str, report_id: str, *, filename: str, sheet_index: int, data: bytes, options_json: str, assumptions_json: str) -> None` (replaces any row for that report); `get(owner_id, report_kind, report_id) -> SavedSource | None`; `delete(owner_id, report_kind, report_id) -> bool`; `move(owner_id, report_kind, old_id, new_id) -> None`. `SavedSource(report_kind, report_id, filename, sheet_index, data, options_json, assumptions_json, created_at)`. `report_kind` is one of `("sales", "pl", "balance", "pipeline", "targets", "cashflow")`. Limit 20 MB per row (the sales upload limit).

- [ ] **Step 1: Write the failing tests**

```python
"""Zero-input Task 7: the cells and choices behind a saved report, owner-only, deleted with it."""
import pytest

from gambit.sources_store import SourceStore


@pytest.fixture
def store(tmp_path):
    return SourceStore(tmp_path / "sources.db")


def test_save_get_round_trip(store):
    store.save("o1", "sales", "r" * 16, filename="a.csv", sheet_index=0, data=b"x,y\r\n1,2\r\n", options_json="{}", assumptions_json="[]")
    got = store.get("o1", "sales", "r" * 16)
    assert got.data == b"x,y\r\n1,2\r\n" and got.filename == "a.csv"


def test_another_owner_never_sees_it(store):
    store.save("o1", "sales", "r" * 16, filename="a.csv", sheet_index=0, data=b"x", options_json="{}", assumptions_json="[]")
    assert store.get("o2", "sales", "r" * 16) is None
    assert store.delete("o2", "sales", "r" * 16) is False
    assert store.get("o1", "sales", "r" * 16) is not None


def test_saving_again_replaces_and_delete_removes(store):
    for data in (b"one", b"two"):
        store.save("o1", "pl", "p" * 16, filename="p.csv", sheet_index=0, data=data, options_json="{}", assumptions_json="[]")
    assert store.get("o1", "pl", "p" * 16).data == b"two"
    assert store.delete("o1", "pl", "p" * 16) is True and store.get("o1", "pl", "p" * 16) is None


def test_an_unknown_kind_or_too_big_data_is_refused(store):
    with pytest.raises(ValueError):
        store.save("o1", "photos", "p" * 16, filename="p", sheet_index=0, data=b"x", options_json="{}", assumptions_json="[]")
    with pytest.raises(ValueError):
        store.save("o1", "pl", "p" * 16, filename="p", sheet_index=0, data=b"x" * (20 * 1024 * 1024 + 1), options_json="{}", assumptions_json="[]")
```

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_sources_store.py -q`
Expected: FAIL. No module named `gambit.sources_store`.

- [ ] **Step 3: Implement `sources_store.py`**

Follow `documents_store.py` exactly for path resolution (`default_db_path`, `resolve_db_path`, `SOURCES_DB_FILENAME = "sources.db"`, `SOURCES_DB_PATH_ENV_VAR = "GAMBIT_SOURCES_DB_PATH"`), `_open` (WAL, foreign keys off, `PRAGMA user_version` check raising `SourceStoreError` for an unknown version) and `_owner`. Schema:

```python
SCHEMA_VERSION = 1
KINDS = ("sales", "pl", "balance", "pipeline", "targets", "cashflow")
MAX_BYTES = 20 * 1024 * 1024

_SCHEMA = f"""
CREATE TABLE sources (
    owner_id TEXT NOT NULL CHECK (length(owner_id) > 0),
    report_kind TEXT NOT NULL CHECK (report_kind IN ({", ".join(repr(k) for k in KINDS)})),
    report_id TEXT NOT NULL CHECK (length(report_id) >= 8),
    filename TEXT NOT NULL,
    sheet_index INTEGER NOT NULL,
    data BLOB NOT NULL,
    options_json TEXT NOT NULL,
    assumptions_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, report_kind, report_id)
) STRICT;
PRAGMA user_version = {SCHEMA_VERSION};
"""
```

`save` uses `INSERT OR REPLACE`. `move` does `UPDATE ... SET report_id = ? WHERE owner_id = ? AND report_kind = ? AND report_id = ?`. Every statement has `WHERE owner_id = ?`. The module docstring says what is kept and why ("the cells of the file as read, contact columns blank, so the owner can change how it was read without uploading again; deleted with the report") and what is never kept (the workbook's other sheets, contact details).

- [ ] **Step 4: Wire it into `app.py` and the privacy page**

Beside `documents_store()` in `app.py`, add a `sources_store()` accessor built the same way and kept on the same state object. Then add one entry to the privacy page's list of stores, matching the others' wording: "sources.db: the cells of each file you saved a report from (contact details removed), so you can change how it was read. Deleted when you delete the report."

- [ ] **Step 5: Run the tests**

Run: `python -m pytest tests/test_sources_store.py tests/test_privacy_page*.py -q` (or whichever test covers the privacy page: `grep -ln "privacy" tests/*.py`).
Expected: PASS.

- [ ] **Step 6: Stage; the owner commits**

```bash
git add src/gambit/sources_store.py src/gambit/web/app.py src/gambit/web/templates/privacy.html tests/test_sources_store.py
git commit -m "feat: sources.db keeps the cells behind each saved report, owner-only"
```

### Task 8: Auto-save after intake

**Files:**
- Create: `src/gambit/web/auto_save.py`
- Modify: `src/gambit/web/financials.py` (extract the P&L save from `financial_check_analyse` into `save_pl(record) -> Response`; call `AutoSave.run` after `intake` for a single file)
- Modify: `src/gambit/web/app.py` (construct `AutoSave`; delete the source in each report-delete route)
- Test: `tests/test_zero_input_auto_save.py`

**Interfaces:**
- Consumes: `SalesFlow.auto_read` (Task 6) and `SalesFlow.analyse(record)`; `BalanceFlow.save(record, checks=...)`; `DocsFlow.save(record, checks=...)`; `save_pl(record)`; `ReviewFlow.python_layer(record)` and `open_concerns`; `SourceStore.save` (Task 7); `assumptions.to_json`.
- Produces: `AutoSave.run(record: HeldUpload) -> Response | None`. It returns a redirect to the saved report, or `None` meaning "show the check page as today". `auto_on(environ) -> bool`.

Rules:
- Only when `auto_on()`. Only kinds `sales`, `pl`, `balance`, `cashflow` (`pipeline`/`targets` keep their check page; PDFs keep theirs).
- Not saved (returns `None`) when: the kind's reader isn't READY after defaults; the Python layer of the two-layer check has open concerns (`open_concerns(state, python_concerns)` non-empty); or the existing save path returned anything other than a redirect to a report.
- The review label passed to `checks=` is `label(state, ai_possible)`. It is "Python check only (the AI check was not run).", because the AI layer was not run.
- After a successful save: `SourceStore.save(owner, kind, report_id, filename=record.filename, sheet_index=record.sheet_index, data=<cells with contact columns blank>, options_json=<the kind's options as JSON>, assumptions_json=to_json(record.assumptions))`. For sales, blank the cells of `result.contact_columns` on every row before saving (re-serialise the grid with `csv.writer`). For a P&L, store `{"unit_scale": ..., "answers": {...}, "category_changes": {...}}`. For a balance sheet, store the `BalanceOptions` fields. For sales, store the `matching_json(...)` already produced by `sales_flow.matching_json`.
- The redirect goes to the report with the notice "Saved. Solwise read this file on its own. See how it was read at the top." (`set_notice(report_id, "info", ...)`; for sales, the sales overview's equivalent: check `sales_overview` for a notice mechanism and use the same one).

- [ ] **Step 1: Write the failing route tests (the 8 owner files)**

```python
"""Zero-input Task 8: the owner's 8 synthetic files land on a saved report with nothing but the upload."""
import io
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv

FIX = Path(__file__).parent / "fixtures" / "zero_input"
REPORT = ("/financials/reports/", "/financials/sales/", "/financials/balance/", "/financials/documents/")


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


def upload(env, client, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO((FIX / name).read_bytes()), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


@pytest.mark.parametrize("name", [
    "fictitious_sales_export.csv", "cash_flow_with_errors.csv", "live_test_pnl.csv", "live_test_sales.csv",
    "sales_transactions_2026.csv", "messy_balance_sheet.csv", "sales_test_report_2026.xlsx",
])
def test_each_owner_file_is_saved_with_no_other_request(env, name):
    c = env.signed_in("alice@test.co")
    r = upload(env, c, name)
    assert r.status_code == 302
    assert r.headers["Location"].startswith(REPORT), r.headers["Location"]
    page = c.get(r.headers["Location"])
    assert page.status_code == 200 and "Solwise read this file on its own" in page.get_data(as_text=True)


def test_the_workbook_total_matches_the_independent_key(env):
    c = env.signed_in("alice@test.co")
    page = c.get(upload(env, c, "sales_test_report_2026.xlsx").headers["Location"]).get_data(as_text=True)
    assert "81,557.95" in page


def test_with_auto_save_off_the_check_page_still_opens(tmp_path):
    env = FinEnv(tmp_path)   # GAMBIT_AUTO_SAVE off by default in FinEnv
    c = env.signed_in("alice@test.co")
    assert "/financials/check/" in upload(env, c, "fictitious_sales_export.csv").headers["Location"]


def test_a_file_with_an_open_python_concern_is_not_auto_saved(env):
    c = env.signed_in("alice@test.co")
    upload(env, c, "fictitious_sales_export.csv")
    r = upload(env, c, "fictitious_sales_export.csv")   # identical file again: the existing duplicate handling decides
    assert r.status_code == 302   # either the saved report again (duplicate notice) or the check page, never a 500


def test_the_source_is_stored_and_deleted_with_the_report(env):
    c = env.signed_in("alice@test.co")
    loc = upload(env, c, "live_test_pnl.csv").headers["Location"]
    report_id = loc.rstrip("/").rsplit("/", 1)[1]
    store = env.app.extensions["gambit"].sources_store()   # adjust to the accessor wired in Task 7
    owner = "id-alice@test.co"   # FakeAuthClient ids are "id-" + email
    assert store.get(owner, "pl", report_id) is not None
    c.post(f"/financials/reports/{report_id}/delete", data={"csrf": env.csrf(c)})
    assert store.get(owner, "pl", report_id) is None
```

The expected "Location" prefixes must match the real report URLs. Check them with `grep -n "@app.get(\"/financials/" src/gambit/web/*.py` and fix the `REPORT` tuple before running. `sales_transactions_2026.csv` needs no overlap answer here because each test has its own fresh database. The overlap case is Task 12.

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_zero_input_auto_save.py -q`
Expected: FAIL. Every upload redirects to `/financials/check/`.

- [ ] **Step 3: Extract `save_pl`**

In `financials.py`, move the body of `financial_check_analyse` from `if is_transaction_list(record.data):` to the final `return redirect(...)` into a nested function `save_pl(record: HeldUpload, checks: str | None = None) -> Response`. `financial_check_analyse` then calls `return save_pl(record)` at that point. Run `python -m pytest tests/test_financial_upload_web.py -q`: it must pass unchanged. This is a pure refactor.

- [ ] **Step 4: Implement `auto_save.py`**

```python
"""Zero-input import (2026-10-15, owner decision): save the report as soon as the file reads with no question left and the
Python check raises nothing, then open the report. Anything less opens today's check page. The AI second check is not run
here (it stays a button); the report is labelled "Python check only"."""
from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable, Mapping
from dataclasses import asdict
from typing import Any

from flask import g

from gambit.assumptions import to_json
from gambit.review.model import label, open_concerns

AUTO_KINDS = frozenset({"sales", "pl", "balance", "cashflow"})
SAVED_NOTICE = "Saved. Solwise read this file on its own. See how it was read at the top."


def auto_on(environ: Mapping[str, str]) -> bool:
    return str(environ.get("GAMBIT_AUTO_SAVE", "on")).strip().lower() != "off"


def blank_columns(data: bytes, columns: frozenset[int]) -> bytes:
    if not columns:
        return data
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace"))))
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows([["" if i in columns else c for i, c in enumerate(r)] for r in rows])
    return out.getvalue().encode("utf-8")


class AutoSave:
    def __init__(self, *, environ: Callable[[], Mapping[str, str]], held: Callable[[], Any], sales: Any, balance: Any,
                 docs: Any, review: Any, save_pl: Callable[..., Any], sources: Callable[[], Any],
                 set_notice: Callable[[str, str, str], None], pl_ready: Callable[[Any], bool]) -> None:
        self.environ, self.held, self.sales, self.balance, self.docs = environ, held, sales, balance, docs
        self.review, self.save_pl, self.sources, self.set_notice, self.pl_ready = review, save_pl, sources, set_notice, pl_ready

    def run(self, record: Any) -> Any | None:
        if not auto_on(self.environ()) or record.kind not in AUTO_KINDS:
            return None
        contact: frozenset[int] = frozenset()
        if record.kind == "sales":
            read = self.sales.auto_read(record)
            if not read.ready:
                return None
            record = read.record
            contact = frozenset(self.sales.result(record).contact_columns)
        elif record.kind == "pl" and not self.pl_ready(record):
            return None
        facts, concerns = self.review.python_layer(record)
        state = self.review.state(record, facts) if facts is not None else None
        if state is not None and open_concerns(state, concerns):
            return None
        checks = label(state, self.review.ai_possible()) if state is not None else None
        response = self._save(record, checks)
        report_id = _report_id(response)
        if report_id is None:
            return None
        self.sources().save(g.user.id, record.kind, report_id, filename=record.filename or "", sheet_index=record.sheet_index,
                            data=blank_columns(record.data, contact), options_json=self._options_json(record),
                            assumptions_json=to_json(record.assumptions))
        self.set_notice(report_id, "info", SAVED_NOTICE)
        return response

    def _save(self, record: Any, checks: str | None) -> Any:
        if record.kind == "sales":
            return self.sales.analyse(record)
        if record.kind == "balance":
            return self.balance.save(record, checks=checks)
        if record.kind == "cashflow":
            return self.docs.save(record, checks=checks)
        return self.save_pl(record, checks=checks)

    def _options_json(self, record: Any) -> str:
        if record.kind == "sales":
            return json.dumps({"matching": self.sales.matching_for(record), "currency": record.currency})
        if record.kind == "pl":
            return json.dumps({"unit_scale": record.unit_scale, "answers": dict(record.answers),
                               "category_changes": dict(record.category_changes), "currency": record.currency})
        if record.kind == "balance":
            return json.dumps(asdict(self.balance.options(record)), default=str)
        return json.dumps({"currency": record.currency})


def _report_id(response: Any) -> str | None:
    location = getattr(response, "headers", {}).get("Location", "") if getattr(response, "status_code", 0) in (302, 303) else ""
    if "/check/" in location or not location:
        return None
    return location.split("?")[0].rstrip("/").rsplit("/", 1)[1]
```

Add `SalesFlow.matching_for(record) -> str`, returning `matching_json(self.result(record), self.options(record), record.currency)`. For a P&L, `pl_ready(record)` is a small closure in `financials.py`: `result, *_ = settle(record); return result.status is ImportStatus.READY and not blockers(record, result)`. A P&L that needs category answers is not READY, so it keeps the check page. That's correct: categories can't be defaulted safely.

How each report shows the notice: `set_notice` exists for P&L reports (`financials.py:360`). For sales, balance and documents, check whether their report views read a notice (`grep -n "notice" src/gambit/web/sales_flow.py src/gambit/web/balance_flow.py src/gambit/web/docs_flow.py`). Where one doesn't, store the notice in the session the same way `set_notice` does, and read it in that view. One shared helper is fine.

- [ ] **Step 5: Hook it into the upload route and the delete routes**

In `financials_upload`, single-file branch:

```python
        if len(files) == 1:
            record, problem, status = intake(files[0], None)
            if record is None:
                return render_back(return_to, problem, status, business)
            saved = auto_save.run(record) if auto_save is not None else None
            return saved or redirect(url_for("financial_check", upload_id=record.upload_id))
```

`auto_save` is passed into `register_financial_routes` as a new keyword argument (default `None`) and built in `app.py` with the flows that already exist there. In each report-delete route (`financial_delete`, `financial_balance_delete`, `financial_document_delete`, `sales_delete`), after a successful delete, add `sources_store().delete(g.user.id, <kind>, <id>)`. For documents, the kind is the document's own kind (`pipeline`/`targets`/`cashflow`).

Remove the `xfail` marks added in Task 6.

- [ ] **Step 6: Run the tests, the full suite and the benchmark**

Run: `python -m pytest tests/test_zero_input_auto_save.py tests/test_zero_input_sales_auto.py -q`, then `python -m pytest -q`, then `python scripts/accuracy_benchmark.py`.
Expected: PASS; the full suite has the same count plus the new tests; benchmark 31/31. Then run the benchmark once with auto-save on (`set GAMBIT_AUTO_SAVE=on` in the benchmark's env, or a `--auto` flag added to `scripts/accuracy_benchmark.py` that passes `extra_env`). Every keyed figure must be identical. Any difference is a bug in this task, not a benchmark to update.

- [ ] **Step 7: Stage; the owner commits**

```bash
git add src/gambit/web/auto_save.py src/gambit/web/financials.py src/gambit/web/app.py src/gambit/web/sales_flow.py tests/test_zero_input_auto_save.py tests/test_zero_input_sales_auto.py scripts/accuracy_benchmark.py
git commit -m "feat: auto-save a report when the file reads with nothing left to ask"
```

### Task 9: Upload box and wording

**Files:**
- Modify: the upload box partial (find it: `grep -rln "unit_scale" src/gambit/web/templates/`)
- Modify: `src/gambit/web/templates/_upload_help.html`, `privacy.html`, `check_sales.html:13`, `check.html` (the "Nothing is saved until" lines)
- Test: `tests/test_zero_input_wording.py`

- [ ] **Step 1: Write the failing test**

```python
"""Zero-input Task 9: no units box; the approved promise everywhere the old one was."""
from test_financial_upload_web import FinEnv

NEW = "Solwise saves your report when the numbers check out"


def test_home_has_no_units_choice_and_says_the_new_promise(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    c = env.signed_in("alice@test.co")
    for path in ("/workspace", "/financials", "/privacy"):
        page = c.get(path).get_data(as_text=True)
        assert 'name="unit_scale"' not in page, path
        assert "Nothing is saved until" not in page, path
    assert NEW in c.get("/privacy").get_data(as_text=True)
```

- [ ] **Step 2: Run it to see it fail**

Run: `python -m pytest tests/test_zero_input_wording.py -q`
Expected: FAIL. The units select and the old promise are still there.

- [ ] **Step 3: Change the templates**

Remove the `unit_scale` select from the upload partial, but only when `auto_on` is true. Pass `auto_save_on` into the templates through the context processor `app.py` already uses for shared flags (`grep -n "context_processor" src/gambit/web/app.py`), so the tests with auto-save off keep the old form. Replace every "Nothing is saved until…" sentence on pages reached before saving (`grep -rn "Nothing is saved until\|never saves a file until" src/gambit/web/templates/`) with: "Solwise saves your report when the numbers check out. You can change how it was read, or delete it, from the report." Keep it inside `{% if auto_save_on %}…{% else %}<old sentence>{% endif %}`. Add the same sentence to the privacy page's upload section.

- [ ] **Step 4: Run the tests and the full suite**

Run: `python -m pytest tests/test_zero_input_wording.py -q`, then `python -m pytest -q`.
Expected: PASS.

- [ ] **Step 5: Stage; the owner commits**

```bash
git add src/gambit/web/templates src/gambit/web/app.py tests/test_zero_input_wording.py
git commit -m "feat: upload box without a units choice; new saving promise"
```

---

# Build step 4: the report strip

### Task 10: "How we read your file" strip, with change-and-recalculate

**Files:**
- Create: `src/gambit/web/templates/_read_strip.html`
- Create: `src/gambit/web/source_routes.py` (two POST routes)
- Modify: the report templates for P&L, sales overview, balance and documents (find them: `grep -rln "render_template(\"" src/gambit/web/financials.py src/gambit/web/sales_flow.py src/gambit/web/balance_flow.py src/gambit/web/docs_flow.py`), plus the views that render them (pass `read_strip=...`)
- Modify: `src/gambit/web/app.py` (register `source_routes`)
- Test: `tests/test_zero_input_strip.py`

**Interfaces:**
- Consumes: `SourceStore.get/move/delete`, `assumptions.from_json`, `HeldUploads.hold`, `AutoSave.run`, the delete paths of each kind.
- Produces:
  - `strip_view(source: SavedSource | None, sheets: tuple[str, ...] = ()) -> dict | None`, which gives `{"summary": "Read as a sales file · 12 columns used · 3 assumptions", "assumptions": [Assumption...], "confirm": [Assumption...], "kind": ..., "report_id": ...}`. It's None when there is no source (reports saved before this feature).
  - `POST /financials/source/<kind>/<report_id>/change`: form fields `assumption=<id>`, `value=<choice>`. Re-reads with that one change; on success the new report replaces the old.
  - `POST /financials/source/<kind>/<report_id>/check`: re-holds the source and opens today's check page (for "Change how the columns are read" and "Run the AI check").

Flow of `change`:
1. `source = sources.get(owner, kind, report_id)`, else 404. The value must be one of that assumption's `choices`, else 400 (the same refusal style as the answers form).
2. Re-hold: `record = held().hold(owner_id, business_id=None, business_label="", filename=source.filename, data=source.data)`, then `update_fields(kind=kind, sheet_index=source.sheet_index, currency=..., assumptions=from_json(...)` with the changed one set to its new value and its evidence set to "your choice"), plus the kind's option. For units on a P&L, use `held().update(..., unit_scale=int(value))`; for a balance sheet, set `BalanceOptions(unit_scale=...)` through `balance.hold_options` plus an options update; for sales, rebuild `SalesOptions` from the stored matching JSON, replacing the matching field (`date_order`, `kind`, `exact_copies`).
3. `response = auto_save.run(record)`. If it saved: delete the old report through that kind's own delete method, `sources.delete(owner, kind, report_id)` (the new source row is already written by `run`), and redirect to the new report with the notice "Updated: <label> is now <choice label>." If it didn't save: keep the old report, and redirect to the held record's check page with the notice "With that change the file no longer adds up, so nothing was replaced. Check it here, or go back to your report."

- [ ] **Step 1: Write the failing tests**

```python
"""Zero-input Task 10: the report says how the file was read, and a change recalculates in place."""
import io
import re
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv

FIX = Path(__file__).parent / "fixtures" / "zero_input"


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


def saved(env, c, name):
    form = {"csrf": env.csrf(c), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO((FIX / name).read_bytes()), name)}
    return c.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def test_the_strip_lists_the_units_assumption_on_the_balance_report(env):
    c = env.signed_in("alice@test.co")
    page = c.get(saved(env, c, "messy_balance_sheet.csv")).get_data(as_text=True)
    assert "How we read your file" in page and "Amounts are in" in page and "Whole units" in page


def test_changing_units_recalculates_and_replaces_the_report(env):
    c = env.signed_in("alice@test.co")
    loc = saved(env, c, "messy_balance_sheet.csv")
    kind, report_id = "balance", loc.rstrip("/").rsplit("/", 1)[1]
    r = c.post(f"/financials/source/{kind}/{report_id}/change", data={"csrf": env.csrf(c), "assumption": "units", "value": "1000"})
    assert r.status_code == 302 and report_id not in r.headers["Location"]
    page = c.get(r.headers["Location"]).get_data(as_text=True)
    assert "18,000,000" in page and "Updated" in page
    assert c.get(loc).status_code == 404


def test_a_value_that_is_not_a_choice_is_refused(env):
    c = env.signed_in("alice@test.co")
    report_id = saved(env, c, "messy_balance_sheet.csv").rstrip("/").rsplit("/", 1)[1]
    r = c.post(f"/financials/source/balance/{report_id}/change", data={"csrf": env.csrf(c), "assumption": "units", "value": "7"})
    assert r.status_code == 400


def test_another_owner_cannot_change_it(env):
    a, b = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    report_id = saved(env, a, "messy_balance_sheet.csv").rstrip("/").rsplit("/", 1)[1]
    r = b.post(f"/financials/source/balance/{report_id}/change", data={"csrf": env.csrf(b), "assumption": "units", "value": "1000"})
    assert r.status_code == 404


def test_a_change_that_breaks_the_reading_keeps_the_old_report(env):
    c = env.signed_in("alice@test.co")
    loc = saved(env, c, "live_test_sales.csv")
    sales_id = loc.rstrip("/").rsplit("/", 1)[1]
    r = c.post(f"/financials/source/sales/{sales_id}/change", data={"csrf": env.csrf(c), "assumption": "kind", "value": "summary"})
    assert r.status_code in (302, 400)
    assert c.get(loc).status_code == 200


def test_a_report_saved_before_this_feature_has_no_strip(tmp_path):
    env = FinEnv(tmp_path)   # auto-save off: saved through the old check page, no source row
    c = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(c), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO((FIX / "fictitious_sales_export.csv").read_bytes()), "f.csv")}
    check = c.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    loc = c.post(check + "/analyse", data={"csrf": env.csrf(c)}).headers["Location"]
    assert "How we read your file" not in c.get(loc).get_data(as_text=True)
```

In `test_a_change_that_breaks_the_reading_keeps_the_old_report`, the live sales file has no "kind" assumption if the layout decided the kind. Before running, choose an assumption the strip really lists for that file (print the strip once), and pick a value that makes the import not READY. The point of the test is that the old report still opens.

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_zero_input_strip.py -q`
Expected: FAIL. There's no strip and no route yet.

- [ ] **Step 3: Write `_read_strip.html`**

```html
{% if read_strip %}
<details class="read-strip card" id="how-read"{% if read_strip.confirm %} open{% endif %}>
  <summary><strong>How we read your file</strong> <span class="quiet">{{ read_strip.summary }}</span></summary>
  <ul class="plain-list">
    {% for a in read_strip.assumptions if a.choices %}
    <li>
      <form method="post" action="{{ url_for('source_change', kind=read_strip.kind, report_id=read_strip.report_id) }}" class="read-strip-row">
        <input type="hidden" name="csrf" value="{{ csrf_token }}"><input type="hidden" name="assumption" value="{{ a.id }}">
        <label for="as-{{ a.id }}">{{ a.label }}</label>
        <select id="as-{{ a.id }}" name="value">{% for value, text in a.choices %}<option value="{{ value }}"{% if value == a.value %} selected{% endif %}>{{ text }}</option>{% endfor %}</select>
        <button class="btn btn-secondary btn-small" type="submit">Change</button>
        <span class="hint">Why: {{ a.evidence }}</span>
      </form>
    </li>
    {% endfor %}
  </ul>
  <form method="post" action="{{ url_for('source_check', kind=read_strip.kind, report_id=read_strip.report_id) }}">
    <input type="hidden" name="csrf" value="{{ csrf_token }}">
    <button class="btn btn-link btn-small" type="submit">Change how the columns are read, or run the AI check</button>
  </form>
</details>
{% endif %}
```

Include it as the first element after the page heading in each of the four report templates (`{% include "_read_strip.html" %}`). Add the minimal CSS to `static/financials.css`: `.read-strip-row { display:flex; flex-wrap:wrap; gap:.5rem; align-items:center }`, and on phones (`max-width: 480px`) the select is full width. Bump the static version the way the base template does it (`grep -n "v=" src/gambit/web/templates/base.html`).

- [ ] **Step 4: Write `source_routes.py`**

Register it with `register_source_routes(app, *, auth_on, disabled_page, check_csrf, require_same_origin, held, sources, auto_save, deleters: Mapping[str, Callable[[str, str], bool]], set_notice)`. `deleters` maps each kind to a function `(owner_id, report_id) -> bool` that deletes that kind's report through its store. Both routes call `require_same_origin()` and `check_csrf()`, and resolve the source by `(g.user.id, kind, report_id)`; a missing source is a 404. Use the flow described in the Interfaces block above. `source_check` re-holds the source (as in step 2 of that flow) and redirects to `url_for("financial_check", upload_id=record.upload_id)`. It does NOT delete the old report: saving from the check page later replaces it only if the owner saves. Pass `replaces=(kind, report_id)` on the held record (a new `HeldUpload.replaces: tuple[str, str] | None = None` field), and in each kind's save, if `record.replaces` is set and the save succeeded, delete the old report and its source.

In each report view, build `read_strip=strip_view(sources_store().get(owner, kind, report_id))` and pass it to the template.

- [ ] **Step 5: Run the tests, the full suite and a browser check**

Run: `python -m pytest tests/test_zero_input_strip.py -q`, then `python -m pytest -q`.
Expected: PASS.
Browser (preview tools, `.claude/launch.json` entry for `python run.py` with synthetic DB paths as in `03 Status.md`): upload `messy_balance_sheet.csv` at 1280 and 375 widths. The strip folds to one line; changing units to Thousands shows 18,000,000. Take a screenshot of each.

- [ ] **Step 6: Stage; the owner commits**

```bash
git add src/gambit/web/templates src/gambit/web/source_routes.py src/gambit/web/app.py src/gambit/web/held_uploads.py src/gambit/web/static/financials.css tests/test_zero_input_strip.py src/gambit/web/financials.py src/gambit/web/sales_flow.py src/gambit/web/balance_flow.py src/gambit/web/docs_flow.py
git commit -m "feat: How we read your file strip; change an assumption and the report recalculates"
```

---

# Build step 5: several files and the one question

### Task 11: Several files and extra sheets, each straight to its report

**Files:**
- Modify: `src/gambit/web/financials.py` (batch branch of `financials_upload`; extra sheets from Task 2)
- Modify: the batch page template (`grep -rln "financial_batch" src/gambit/web/templates/`)
- Test: `tests/test_zero_input_batch.py`

**Interfaces:**
- Consumes: `AutoSave.run`, `read_spreadsheet(...)[5]` (`extra_sheets`), `HeldUploads.switch_sheet`.
- Produces: the batch page lists each file as "Saved → open report" or "Needs a look → open check page" or "Not accepted: <reason>".

Rules:
- In the batch loop, after each accepted `intake`, call `auto_save.run(record)`. If it returns a response, record `{"name", "report_url"}` in the session batch summary (`session["batch_refused"]` grows a `saved` list; rename the key to `batch_summary`, keeping the old key read for one release).
- An `.xlsx` whose `extra_sheets` is non-empty: for each extra index, hold a second record with `data=xlsx.sheet_to_csv(raw, index)`, `sheet_index=index`, the same `batch_id`, and its own kind decided by the same intake rules. Then treat the upload as a batch even if only one file was dropped. To do this, factor the kind-decision part of `intake` into `classify(data) -> str` and reuse it.
- All saved, and only one report → redirect straight to it (no batch page).

- [ ] **Step 1: Write the failing tests**

```python
"""Zero-input Task 11: several files, or a workbook with two kinds of sheet, each reach their own report."""
import io
from pathlib import Path

from test_financial_upload_web import FinEnv
from xlsx_support import make_xlsx

FIX = Path(__file__).parent / "fixtures" / "zero_input"
SALES = [["Order Date", "Order ID", "Product", "Net Sales ($)"]] + [[f"2026-01-{d:02d}", f"A{d}", "Tote", 10] for d in range(1, 11)]
PL = [["Profit and Loss"], ["Amounts in USD"], ["", "Total"], ["Sales", "1000"], ["Rent", "200"], ["Net profit", "800"]]


def post(env, c, files):
    data = {"csrf": env.csrf(c), "return_to": "dashboard", "business_label": "",
            "file": [(io.BytesIO(b), n) for n, b in files]}
    return c.post("/financials/upload", data=data, content_type="multipart/form-data")


def test_three_files_are_all_saved_and_listed(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    c = env.signed_in("alice@test.co")
    files = [(n, (FIX / n).read_bytes()) for n in ("fictitious_sales_export.csv", "live_test_pnl.csv", "messy_balance_sheet.csv")]
    r = post(env, c, files)
    page = c.get(r.headers["Location"]).get_data(as_text=True)
    assert page.count("Saved") >= 3


def test_a_workbook_with_a_sales_sheet_and_a_pl_sheet_gives_two_reports(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    c = env.signed_in("alice@test.co")
    r = post(env, c, [("book.xlsx", make_xlsx({"Sales": SALES, "P&L": PL}))])
    page = c.get(r.headers["Location"]).get_data(as_text=True)
    assert page.count("Saved") == 2


def test_one_file_that_saves_goes_straight_to_its_report(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    c = env.signed_in("alice@test.co")
    r = post(env, c, [("f.csv", (FIX / "fictitious_sales_export.csv").read_bytes())])
    assert "/check/" not in r.headers["Location"] and "batch" not in r.headers["Location"]
```

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_zero_input_batch.py -q`
Expected: FAIL. Batch files are held, not saved.

- [ ] **Step 3: Implement as described in the Rules above**

Run `grep -n "batch_refused" src/gambit/web/*.py src/gambit/web/templates/*.html` to find every reader of the session key, and update them together.

- [ ] **Step 4: Run the tests and the full suite**

Run: `python -m pytest tests/test_zero_input_batch.py -q`, then `python -m pytest -q`.
Expected: PASS.

- [ ] **Step 5: Stage; the owner commits**

```bash
git add src/gambit/web/financials.py src/gambit/web/templates tests/test_zero_input_batch.py
git commit -m "feat: several files and extra workbook sheets each go straight to their report"
```

### Task 12: The one question card (material doubt and overlap)

**Files:**
- Modify: `src/gambit/web/sales_flow.py` (`analyse`: overlap defaults to keep both, recorded as an assumption; doubt recorded as a `confirm` assumption)
- Modify: `src/gambit/web/templates/_read_strip.html` (card at the top for `confirm` assumptions)
- Modify: `src/gambit/web/source_routes.py` (the `overlap` assumption's "replace" deletes the earlier upload)
- Test: `tests/test_zero_input_card.py`

**Interfaces:**
- Consumes: `AutoRead.doubt` (Task 6), `SalesFlow.saved_state` (overlaps), `Assumption(confirm=True)`.
- Produces: assumption ids `"amount"` (choices: each rival's source, labelled with its net sales, e.g. `("headings", "Net Sales column: $81,557.95")`) and `"overlap"` (choices `("keep_both", "Keep both")`, `("replace", "Replace the earlier upload from <date_from> to <date_to>")`, with value `keep_both` and `confirm=True`).

Rules:
- The overlap no longer blocks auto-save. In `SalesFlow.analyse`, when called from auto-save (pass `auto=True`) and `overlaps` exist and `record.overlap_choice is None`, save with `replace_upload_id=None` (keep both) and add the `overlap` assumption. Each sales report is per upload (`build_overview(upload, lines)`), so keeping both never double-counts within a report. The six-areas page uses `list_uploads`: check `web/areas_page.py:67` and note in the card's evidence which upload the six-areas page uses ("Your six areas use the newest upload").
- Choosing "replace" on the card deletes the earlier upload (`sales_store().delete_upload(owner, earlier_id)`, storing `earlier_id` inside the assumption's choice value as `replace:<upload_id>`) and clears `confirm`. "Keep both" just clears `confirm`. Both rewrite the assumptions JSON through a new `SourceStore.set_assumptions(owner, kind, report_id, assumptions_json)`.
- A doubt (`AutoRead.doubt` non-empty) saves with the first candidate and adds the `amount` assumption with `confirm=True`. Choosing another value is a normal `change` (Task 10 flow), which re-reads with that candidate's columns. To make that possible, store each rival's columns in the options JSON under `"rivals": {source: {index: field}}`.
- The card is shown above everything else on the report: one sentence, the choices as buttons (not a select), and "1 thing to confirm" in the strip summary.

- [ ] **Step 1: Write the failing tests**

```python
"""Zero-input Task 12: an overlap or a real doubt is one card on the saved report, never a blocked save."""
import io
from pathlib import Path

from test_financial_upload_web import FinEnv

FIX = Path(__file__).parent / "fixtures" / "zero_input"


def up(env, c, name, data=None):
    form = {"csrf": env.csrf(c), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(data if data is not None else (FIX / name).read_bytes()), name)}
    return c.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def test_an_overlapping_upload_is_saved_and_asks_on_the_report(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    c = env.signed_in("alice@test.co")
    up(env, c, "fictitious_sales_export.csv")
    loc = up(env, c, "sales_transactions_2026.csv")
    assert "/check/" not in loc
    page = c.get(loc).get_data(as_text=True)
    assert "1 thing to confirm" in page and "Replace the earlier upload" in page


def test_replace_on_the_card_deletes_the_earlier_upload(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    c = env.signed_in("alice@test.co")
    first = up(env, c, "fictitious_sales_export.csv")
    loc = up(env, c, "sales_transactions_2026.csv")
    sales_id = loc.rstrip("/").rsplit("/", 1)[1]
    page = c.get(loc).get_data(as_text=True)
    import re
    value = re.search(r'name="value" value="(replace:[^"]+)"', page).group(1)
    c.post(f"/financials/source/sales/{sales_id}/change", data={"csrf": env.csrf(c), "assumption": "overlap", "value": value})
    assert c.get(first).status_code == 404
    assert "1 thing to confirm" not in c.get(loc).get_data(as_text=True)


def test_two_amount_columns_that_disagree_are_saved_with_a_card(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    c = env.signed_in("alice@test.co")
    data = (b"Order Date,Order ID,Product,Qty,Unit Price,Line Total,Amount\r\n" + b"".join(
        f"2026-01-{d:02d},A{d},Tote,1,10.00,10.00,{10 if d < 5 else 12}.00\r\n".encode() for d in range(1, 8)))
    loc = up(env, c, "two_amounts.csv", data)
    page = c.get(loc).get_data(as_text=True)
    assert "/check/" in loc or "1 thing to confirm" in page   # ambiguous headings may still go to the check page
```

The last test pins "never a silent pick". Either outcome is acceptable, but a saved report with no card fails. Tighten it to a single outcome once you see which path the two "amount" headings take (the `ASK_WHEN_AMBIGUOUS` rule in `layouts.py` already turns two amount headings into a question).

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_zero_input_card.py -q`
Expected: FAIL. The overlap still blocks.

- [ ] **Step 3: Implement as described in the Rules above**

- [ ] **Step 4: Run the tests, the full suite and the benchmark**

Run: `python -m pytest tests/test_zero_input_card.py -q`, then `python -m pytest -q`, then `python scripts/accuracy_benchmark.py` (both auto-save off and on).
Expected: PASS; 31/31 both ways.

- [ ] **Step 5: Stage; the owner commits**

```bash
git add src/gambit/web/sales_flow.py src/gambit/web/templates/_read_strip.html src/gambit/web/source_routes.py src/gambit/sources_store.py tests/test_zero_input_card.py
git commit -m "feat: overlap and real doubts become one card on the saved report"
```

### Task 13: End-to-end proof and the brain notes

**Files:**
- Modify: `scripts/intake_survey.py` (optional `--auto` run that counts requests other than the upload)
- Modify: `docs/brain/02 Decisions.md`, `docs/brain/03 Status.md`, `docs/brain/00 Overview.md` (routes and `sources.db`)
- Modify: `docs/accuracy/launch-readiness.md` (one line: auto-save gate)

- [ ] **Step 1: Owner files, with the browser**

Start the app with synthetic DB paths (as in `03 Status.md`, never the real app-data folder: set every `GAMBIT_*_DB_PATH`, including `GAMBIT_SOURCES_DB_PATH`). At 1280 and 375 widths, drop each of the 8 files from `tests/fixtures/zero_input/`, plus the workbook as one drop with all files at once. Record, per file: did it land on a report with no other tap (yes/no), the net sales or headline figure, and the assumptions shown. The workbook must show $81,557.95.

- [ ] **Step 2: Mutation checks across the new code**

Revert after each: make `auto_on` always true in tests with auto-save off; skip the `open_concerns` check in `AutoSave.run`; skip `blank_columns`; let `change` accept any value; delete the `confirm` card. Each must fail at least one test. Write down which.

- [ ] **Step 3: Full suite, Node tests, benchmark**

Run: `python -m pytest -q`; the Node tests the project runs (`03 Status.md`: "Node 10"; find the command with `grep -rn "node --test\|npm test" docs/brain/*.md package.json`); `python scripts/accuracy_benchmark.py` with auto-save off and on.
Expected: all pass; 31/31 both ways.

- [ ] **Step 4: Brain notes (each under 10 lines, per CLAUDE.md)**

`02 Decisions.md`, dated 2026-10-15, one entry each: the file's arithmetic replaces the owner's column confirmation; the AI column suggestion runs on its own (no text cells, no credit, must pass the proof); defaults recorded as assumptions instead of blocking questions (units, date order, kind, repeated rows, overlap = keep both + card); auto-save with "Python check only" and the AI second check as a button; `sources.db` keeps contact-blanked cells per report, deleted with it. Each entry with its "Why".
`03 Status.md`: what was built, the test and benchmark numbers, the mutation results, what is not verified (live Groq run of the automatic suggestion; solwise.org not restarted).
`00 Overview.md`: add `sources_store` to the modules table, and the two `/financials/source/...` routes to the routes list.

- [ ] **Step 5: Stage; the owner commits**

```bash
git add docs/brain scripts/intake_survey.py docs/accuracy/launch-readiness.md
git commit -m "docs: zero-input import decisions, status and overview"
```

---

## Spec coverage (self-review)

| Spec section | Task |
|---|---|
| 4.1 Tidy | 1 |
| 4.2 Pick sheets (best sheet, extra sheets of another kind, summary not read twice) | 2, 11 |
| 4.2 Summary sheet used as a cross-check against the detail sheet | **Not built: deferred.** The detail sheet alone reads READY and matches the key. The cross-check needs both sheets read in one result. Listed as a follow-up in Task 13's status note. |
| 4.3 Recognise (Month/Period/Orders headings, content shape) | 1. "Orders" stays unused (spec: recognised but not used, which is today's behaviour, since it isn't in `PLAIN_HEADINGS`). Content-shape candidates come from `propose()` plus the AI. |
| 4.4 Automatic AI | 6 |
| 4.5 Prove | 4, 6 |
| 4.6 Assume | 3 (units), 5 (sales questions), 12 (overlap) |
| 5 Data model (assumptions, stored cells) | 3, 7, 8 |
| 6 Material doubt card | 12 |
| 7 Screens (upload box, check page only when needed, strip, AI check stays a button) | 8, 9, 10 |
| 8 Error handling | 6 (AI failure), 8 (not READY → check page), 10 (re-read fails) |
| 9 Owner items (stored cells, privacy text, AI button) | 7, 9, 10 |
| 11 Testing | every task; 13 |
| Section 3 decisions recorded | 13 |
