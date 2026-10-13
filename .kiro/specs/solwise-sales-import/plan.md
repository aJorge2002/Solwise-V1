# M6 Sales File Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An owner uploads a sales export (POS or accounting report), Solwise reads it with fixed rules (or an
owner-requested AI column suggestion when the file is hard to read), the owner confirms on the check page, the rows
are saved to a new owner-only `sales.db`, and a sales overview shows fixed calculations.

**Architecture:** A pure `gambit.sales_import` package turns CSV bytes plus the owner's options into a
`SalesImportResult` (ready / needs answers / refused), recognising known layouts by their headings. A pure
`column_profile` builds the only thing ever sent to AI; `ai_suggest` sends it through the existing AI ledger. A new
`gambit.sales_store` (SQLite, `sales.db`) saves owner-scoped uploads, lines and customers. `insights.sales_overview`
computes the overview. The web layer extends M5.2's held upload and check page. `books`, `books_import` and
`books_store` are not changed (only imported read-only).

**Tech Stack:** Python 3.13, Flask 3.1.3, SQLite (`sqlite3`), standard library only, pytest 9.1.1.

**Spec:** `.kiro/specs/solwise-sales-import/design.md` (approved by the owner 2026-10-11). Read it first; this plan
argues from it. Section references below (`spec §3.2`) point there.

## Global Constraints

- **Precondition:** M5.2 is finished and accepted. Its `held_uploads.py`, `check_view.py`, `check.html` and the routes
  `/financials/upload`, `/financials/check/<upload_id>`, `/answers`, `/analyse`, `/cancel` exist. If not, stop.
- **No git in this folder.** No commits. Each task ends by appending one line to
  `.agents/tasks/solwise-sales-import-m6/progress.md`: task number, tests run, result, mutation results.
- **Work in single passes.** No background loops, no polling, no automatic reviewer loops. Stop at the end and report.
- **Do not change** `src/gambit/books/`, `src/gambit/books_import/`, `src/gambit/books_store/`. Importing from
  `books_import.values` and `books_import.grid` read-only is allowed.
- **No new dependencies.** Standard library only.
- **Test data is synthetic only.** Real owner samples contribute headings and layout, never values.
- **Never send any text cell of an uploaded file to AI** (spec D6). Only `column_profile.profile()` builds AI input.
- **Never store** emails, phone numbers, postal addresses or card digits (spec D4, §3.2).
- **Paid calls only on an owner click,** through `AiLedger` (reserve worst case, one request, no retry). GET and
  refresh never call a provider.
- **Blank is never zero.** An explicit `0.00` is kept; a blank or unreadable amount is unknown and left out of totals.
- **Limits (exact):** sales file 20 MB (`20 * 1024 * 1024` bytes); P&L stays 5 MB; 200,000 data rows; 60 columns;
  50 saved sales uploads per owner; held files total 200 MB (`200 * 1024 * 1024`); AI request at most 12,000 input
  tokens and 3,000 output tokens; AI headings only when the file has at most 40 columns.
- **Model:** `openai/gpt-oss-20b`, reasoning effort low (`gambit.research.groq` conventions). Ledger purpose
  `sales_column_suggestion`, `credits=0`.
- **Private routes:** every new endpoint is in `PRIVATE_ENDPOINTS` (`web/app.py`); POSTs need CSRF and same origin;
  another owner's id is a plain 404; private pages send `Cache-Control: no-store`.
- **Copy:** visible brand is "Solwise"; code, env vars and paths keep `gambit`.
- **Windows:** preserve CRLF in files that already use it; write new files with LF.

## Review Focus

Inputs the spec implies but no single task obviously owns. Each has a test added to the owning task.

1. **A sales file between 5 MB and 20 MB hits Flask's `MAX_CONTENT_LENGTH`** (today `financials.REQUEST_LIMIT`,
   about 5 MB) and gets a bare 413 before any Solwise code runs. Expected: it uploads. → Task 9,
   `test_a_twelve_megabyte_sales_file_is_accepted`.
2. **POS dates carry a time** (`2024-03-01 10:22:13`, `3/1/2024 10:22 AM`). Expected: read as the date. → Task 1,
   `test_dates_with_times_read_as_the_date`.
3. **Two-digit years** (`3/1/24`, common in POS exports). Expected: asked once ("Is 24 the year 2024?"), never
   assumed. → Task 3, `test_two_digit_years_are_asked_not_assumed`.
4. **Negative amounts with no refund marker.** Expected: asked once (refunds, or leave out), never silently netted.
   → Task 3, `test_unmarked_negative_amounts_are_asked_about`.
5. **QuickBooks detail reports name the customer in a group row**, not a column (`Jane Doe` alone, then lines, then
   `Total for Jane Doe`). Expected: each line gets that customer; the "Total for" row is a subtotal, left out.
   → Task 4, `test_quickbooks_detail_takes_the_customer_from_group_rows`.

## File Structure

| File | Responsibility |
|---|---|
| `src/gambit/sales_import/__init__.py` | Public names. |
| `src/gambit/sales_import/contracts.py` | Enums, options, lines, problems, questions, result, limits. |
| `src/gambit/sales_import/values.py` | Money and date reading for sales cells (wraps `books_import.values`). |
| `src/gambit/sales_import/contacts.py` | Which columns are contact columns; which values look like contacts. |
| `src/gambit/sales_import/layouts.py` | Known layouts (`LayoutSpec`) and `recognise(grid)`. |
| `src/gambit/sales_import/reader.py` | `read_sales_grid(data)`, `import_sales(data, options)`: matching, row reading, checks, questions. |
| `src/gambit/sales_import/column_profile.py` | `profile(grid)`: the only AI input builder. |
| `src/gambit/sales_import/ai_suggest.py` | `suggest(...)`: one metered request, parsed into a `Suggestion`. |
| `src/gambit/sales_store/schema_v1.sql` | `sales.db` schema. |
| `src/gambit/sales_store/store.py` | `SalesStore`: owner-scoped save, read, duplicate, overlap, delete, delete names. |
| `src/gambit/sales_store/__init__.py` | Public names. |
| `src/gambit/insights/sales_overview.py` | `build_overview(upload, lines)`: figures with formulas and source rows. |
| `src/gambit/web/held_uploads.py` (modify) | Sales fields on a held record; `MAX_HELD_BYTES`. |
| `src/gambit/web/sales_routes.py` | Sales routes: kind, columns, AI suggest, analyse (sales branch), overview, deletes. |
| `src/gambit/web/check_view.py` (modify) | Sales branch of the check page view model. |
| `src/gambit/web/templates/check_sales.html` | The sales check page. |
| `src/gambit/web/templates/sales_overview.html` | The overview page. |
| `src/gambit/web/financials.py` (modify) | Upload reads up to 20 MB; `REQUEST_LIMIT` raised; P&L still 5 MB. |
| `src/gambit/web/app.py` (modify) | `sales_db_path` argument, lazy `SalesStore`, register sales routes, `PRIVATE_ENDPOINTS`. |
| `tests/conftest.py` (modify) | `GAMBIT_SALES_DB_PATH` to a temp path. |
| `tests/fixtures/sales/*.csv` | Synthetic fixtures (Task 3 and Task 4). |
| `tests/test_sales_*.py` | One test file per task (named in each task). |

---

### Task 1: Contracts and cell values

**Files:**
- Create: `src/gambit/sales_import/__init__.py`, `src/gambit/sales_import/contracts.py`,
  `src/gambit/sales_import/values.py`
- Test: `tests/test_sales_values.py`

**Interfaces:**
- Consumes: `gambit.books_import.values.parse_amount_cell`, `parse_date`, `decimal_text`.
- Produces (used by every later task):
  - `SalesKind` (`DETAIL="detail"`, `SUMMARY="summary"`), `ImportStatus` (`READY`, `NEEDS_ANSWERS`, `REFUSED`)
  - `Field` (StrEnum, values exactly: `sale_date, period_start, period_end, amount, gross_amount, discount, tax, tip,
    refund, status, quantity, unit_price, item, item_category, customer_name, order_id, channel, location`)
  - `SalesLimits` (frozen): `max_bytes=20*1024*1024`, `max_data_rows=200_000`, `max_columns=60`,
    `max_field_chars=256`, `header_scan_rows=30`
  - `Money(kind: str, value: Decimal | None)` with kinds `number`, `blank`, `invalid`, `european`
  - `read_money(text: str) -> Money`
  - `DateRead(kind: str, value: date | None)` with kinds `date`, `blank`, `needs_order`, `two_digit`, `invalid`
  - `read_date(text: str, order: str | None, two_digit_years: bool | None) -> DateRead` (`order` is `"MDY"`/`"DMY"`)

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_values.py
"""M6 Task 1: reading money and dates from sales cells. Blank is never zero; nothing is guessed."""
from datetime import date
from decimal import Decimal

import pytest

from gambit.sales_import.values import read_date, read_money


@pytest.mark.parametrize("text, value", [
    ("$1,234.50", "1234.50"), ("1234.5", "1234.5"), ("(120.00)", "-120.00"), ("-120.00", "-120.00"),
    ("0.00", "0.00"), ("USD 15", "15"),
])
def test_money_reads_exact_decimals(text, value):
    money = read_money(text)
    assert money.kind == "number" and money.value == Decimal(value)


@pytest.mark.parametrize("text", ["", "   ", "-", "n/a"])
def test_blank_money_is_blank_never_zero(text):
    money = read_money(text)
    assert money.kind == "blank" and money.value is None


def test_european_decimals_are_named_not_guessed():
    assert read_money("1.234,56").kind == "european"


@pytest.mark.parametrize("text", ["abc", "=SUM(A1)", "12%", "€15.00"])
def test_other_money_is_invalid(text):
    assert read_money(text).kind == "invalid"


@pytest.mark.parametrize("text", ["2024-03-01 10:22:13", "2024-03-01T10:22:13Z", "Mar 1, 2024 10:22 AM"])
def test_dates_with_times_read_as_the_date(text):
    read = read_date(text, None, None)
    assert read.kind == "date" and read.value == date(2024, 3, 1)


def test_numeric_dates_need_an_order_unless_only_one_reading():
    assert read_date("03/04/2024", None, None).kind == "needs_order"
    assert read_date("03/04/2024", "MDY", None).value == date(2024, 3, 4)
    assert read_date("03/04/2024", "DMY", None).value == date(2024, 4, 3)
    assert read_date("31/01/2024", None, None).value == date(2024, 1, 31)


def test_two_digit_years_are_asked_then_read_as_2000s():
    assert read_date("3/1/24", "MDY", None).kind == "two_digit"
    assert read_date("3/1/24", "MDY", False).kind == "invalid"
    assert read_date("3/1/24", "MDY", True).value == date(2024, 3, 1)


def test_blank_and_nonsense_dates():
    assert read_date("", None, None).kind == "blank"
    assert read_date("soon", None, None).kind == "invalid"
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_values.py -q`
Expected: FAIL, `ModuleNotFoundError: No module named 'gambit.sales_import'`.

- [ ] **Step 3: Write the contracts**

```python
# src/gambit/sales_import/contracts.py
"""Contracts for the sales importer (M6). Pure data: no I/O.

A sales file becomes ``SalesLine`` rows in one standard format (spec section 3). The importer never guesses:
whatever it cannot decide becomes a ``Question``; whatever it cannot read becomes a ``Problem``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType


class SalesKind(StrEnum):
    DETAIL = "detail"
    SUMMARY = "summary"


class ImportStatus(StrEnum):
    READY = "ready"
    NEEDS_ANSWERS = "needs_answers"
    REFUSED = "refused"


class Field(StrEnum):
    SALE_DATE = "sale_date"
    PERIOD_START = "period_start"
    PERIOD_END = "period_end"
    AMOUNT = "amount"
    GROSS_AMOUNT = "gross_amount"
    DISCOUNT = "discount"
    TAX = "tax"
    TIP = "tip"
    REFUND = "refund"
    STATUS = "status"
    QUANTITY = "quantity"
    UNIT_PRICE = "unit_price"
    ITEM = "item"
    ITEM_CATEGORY = "item_category"
    CUSTOMER_NAME = "customer_name"
    ORDER_ID = "order_id"
    CHANNEL = "channel"
    LOCATION = "location"


MONEY_FIELDS = frozenset({Field.AMOUNT, Field.GROSS_AMOUNT, Field.DISCOUNT, Field.TAX, Field.TIP, Field.UNIT_PRICE})
NUMBER_FIELDS = MONEY_FIELDS | {Field.QUANTITY}
DATE_FIELDS = frozenset({Field.SALE_DATE, Field.PERIOD_START, Field.PERIOD_END})
TEXT_FIELDS = frozenset({Field.ITEM, Field.ITEM_CATEGORY, Field.CUSTOMER_NAME, Field.ORDER_ID, Field.CHANNEL,
                         Field.LOCATION, Field.STATUS, Field.REFUND})

FIELD_LABELS: Mapping[Field, str] = MappingProxyType({
    Field.SALE_DATE: "Date of sale", Field.PERIOD_START: "Period start", Field.PERIOD_END: "Period end",
    Field.AMOUNT: "Amount (net sales)", Field.GROSS_AMOUNT: "Gross sales", Field.DISCOUNT: "Discount",
    Field.TAX: "Sales tax", Field.TIP: "Tip", Field.REFUND: "Refund marker", Field.STATUS: "Status (void, refund)",
    Field.QUANTITY: "Quantity", Field.UNIT_PRICE: "Unit price", Field.ITEM: "Item", Field.ITEM_CATEGORY: "Item category",
    Field.CUSTOMER_NAME: "Customer name", Field.ORDER_ID: "Order number", Field.CHANNEL: "Channel",
    Field.LOCATION: "Location",
})

DEFAULT_PLACEHOLDERS = frozenset({"walk-in", "walk in", "guest", "cash", "cash customer", "customer", "no name",
                                  "unknown", "n/a", "-"})


@dataclass(frozen=True, slots=True)
class SalesLimits:
    max_bytes: int = 20 * 1024 * 1024
    max_data_rows: int = 200_000
    max_columns: int = 60
    max_field_chars: int = 256
    header_scan_rows: int = 30


@dataclass(frozen=True, slots=True)
class SalesOptions:
    """Everything the owner has decided. ``None`` means "not decided yet" (never a default)."""

    kind: SalesKind | None = None
    header_row: int | None = None                 # 1-based record number; with ``columns`` only
    columns: Mapping[int, Field] | None = None    # 0-based column -> field; None: use the recognised layout
    skip_rows: frozenset[int] = frozenset()       # 1-based record numbers to leave out
    date_order: str | None = None                 # "MDY" | "DMY"
    two_digit_years: bool | None = None
    placeholders: frozenset[str] | None = None    # None: defaults shown, not yet confirmed
    negatives_are_refunds: bool | None = None
    period: tuple[date, date] | None = None       # summary files without a stated period
    today: date | None = None                     # injected; dates after it fail the check


@dataclass(frozen=True, slots=True)
class SalesLine:
    source_row: int
    amount: Decimal
    sale_date: date | None = None
    period_start: date | None = None
    period_end: date | None = None
    gross_amount: Decimal | None = None
    discount: Decimal | None = None
    tax: Decimal | None = None
    tip: Decimal | None = None
    refund: bool = False
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    item: str | None = None
    item_category: str | None = None
    customer_name: str | None = None
    order_id: str | None = None
    channel: str | None = None
    location: str | None = None


@dataclass(frozen=True, slots=True)
class Problem:
    code: str
    message: str
    rows: tuple[int, ...] = ()   # 1-based record numbers; never cell content


@dataclass(frozen=True, slots=True)
class Question:
    question_id: str             # "kind" | "date_order" | "two_digit_years" | "placeholders" | "negatives" | "period"
    prompt: str
    options: tuple[tuple[str, str], ...]   # (value, label); empty for "period" (two date inputs)
    blocking: bool = True
    examples: tuple[str, ...] = ()         # values safe to show the OWNER (their own file), never sent anywhere


@dataclass(frozen=True, slots=True)
class Check:
    name: str            # "readable:<field>" | "quantity_x_price" | "no_future_dates" | "summary_has_period"
    passed: bool
    detail: str
    rows: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Counts:
    records: int = 0
    rows_read: int = 0
    rows_left_out: int = 0
    voided: int = 0
    subtotals: int = 0
    blank_amount: int = 0
    unreadable: int = 0
    names_dropped_as_contact: int = 0
    customers: int = 0
    items: int = 0
    net_sales: Decimal = Decimal("0")
    date_from: date | None = None
    date_to: date | None = None


@dataclass(frozen=True, slots=True)
class SalesImportResult:
    status: ImportStatus
    kind: SalesKind | None
    layout: str | None                          # known layout id, or None
    layout_label: str | None
    header_row: int | None
    columns: Mapping[int, Field]
    headings: tuple[str, ...]                   # the header row's cells, for the owner's matching table
    contact_columns: tuple[int, ...]
    lines: tuple[SalesLine, ...]
    problems: tuple[Problem, ...]
    questions: tuple[Question, ...]
    checks: tuple[Check, ...]
    hard_to_read: tuple[str, ...]               # "layout_not_recognised" | "no_date" | "no_amount" | "many_unreadable_rows"
    counts: Counts = field(default_factory=Counts)
    placeholders_found: tuple[str, ...] = ()
```

```python
# src/gambit/sales_import/__init__.py
"""Sales file importer (M6): sales exports -> standard sales lines. Pure: no network, no database."""

from gambit.sales_import.contracts import (
    Field, ImportStatus, SalesImportResult, SalesKind, SalesLimits, SalesLine, SalesOptions,
)

__all__ = ["Field", "ImportStatus", "SalesImportResult", "SalesKind", "SalesLimits", "SalesLine", "SalesOptions"]
```

- [ ] **Step 4: Write the value readers**

```python
# src/gambit/sales_import/values.py
"""Money and dates in sales cells. Wraps ``books_import.values`` (read-only) and adds what sales exports need:
times after dates, and two-digit years (asked, never assumed)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from gambit.books_import.values import parse_amount_cell, parse_date

_EUROPEAN = re.compile(r"[-(]?\$?\s*\d{1,3}(?:\.\d{3})+,\d{1,2}\)?|[-(]?\$?\s*\d+,\d{1,2}\)?")
_TIME_TAIL = re.compile(
    r"(?:[ T]+\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?\s*(?:[ap]\.?m\.?)?)\s*(?:z|utc|[+-]\d{2}:?\d{2}|[a-z]{2,5})?$",
    re.IGNORECASE,
)
_TWO_DIGIT = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2})")


@dataclass(frozen=True, slots=True)
class Money:
    kind: str                     # number | blank | invalid | european
    value: Decimal | None = None


@dataclass(frozen=True, slots=True)
class DateRead:
    kind: str                     # date | blank | needs_order | two_digit | invalid
    value: date | None = None


def read_money(text: str) -> Money:
    stripped = (text or "").strip()
    if _EUROPEAN.fullmatch(stripped):
        return Money("european")
    cell = parse_amount_cell(stripped)
    if cell.kind in ("blank", "dash", "not_available"):
        return Money("blank")
    if cell.kind == "number" and cell.marker in (None, "$", "USD"):
        return Money("number", cell.value)
    return Money("invalid")


def _strip_time(text: str) -> str:
    return _TIME_TAIL.sub("", text.strip()).strip()


def read_date(text: str, order: str | None, two_digit_years: bool | None) -> DateRead:
    raw = (text or "").strip()
    if not raw:
        return DateRead("blank")
    plain = _strip_time(raw)
    if m := _TWO_DIGIT.fullmatch(plain):
        if two_digit_years is None:
            return DateRead("two_digit")
        if not two_digit_years:
            return DateRead("invalid")
        plain = f"{m.group(1)}/{m.group(2)}/20{m.group(3)}"
    parsed = parse_date(plain, order)
    if parsed is None:
        return DateRead("invalid")
    if parsed.value is not None:
        return DateRead("date", parsed.value)
    if parsed.by_order:
        return DateRead("needs_order")
    return DateRead("invalid")
```

- [ ] **Step 5: Run to verify they pass**

Run: `python -m pytest tests/test_sales_values.py -q`
Expected: all pass. If `"Mar 1, 2024 10:22 AM"` fails, print `_strip_time` of it and fix `_TIME_TAIL` (the date
part must remain `Mar 1, 2024`); if `"€15.00"` reads as a number, confirm `parse_amount_cell` returns marker `EUR`
and that the `marker in (None, "$", "USD")` guard is present.

- [ ] **Step 6: Record**

Append to `.agents/tasks/solwise-sales-import-m6/progress.md`:
`Task 1: complete (pytest tests/test_sales_values.py -> N passed)`.

---

### Task 2: Contact columns and contact-like values

**Files:**
- Create: `src/gambit/sales_import/contacts.py`
- Test: `tests/test_sales_contacts.py`

**Interfaces:**
- Produces:
  - `is_contact_heading(heading: str) -> bool`
  - `looks_like_contact(value: str) -> bool` (email or phone number)
  - `contact_columns(headings: Sequence[str], data_rows: Sequence[Sequence[str]]) -> tuple[int, ...]`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_contacts.py
"""M6 Task 2: contact details are recognised so they are never stored or offered (spec section 3.2)."""
import pytest

from gambit.sales_import.contacts import contact_columns, is_contact_heading, looks_like_contact


@pytest.mark.parametrize("heading", ["Email", "Customer E-mail", "Phone", "Mobile Number", "Telephone",
                                     "Billing Address", "Street", "ZIP", "Postal Code", "Postcode",
                                     "Card Number", "Card Last 4", "Last 4", "PAN Suffix"])
def test_contact_headings(heading):
    assert is_contact_heading(heading)


@pytest.mark.parametrize("heading", ["Gift Card Sales", "Card", "Card Brand", "Customer Name", "Net Sales",
                                     "Location", "Dining Option", "Panini Sales"])
def test_headings_that_are_not_contact(heading):
    assert not is_contact_heading(heading)


@pytest.mark.parametrize("value", ["jane@example.test", "(555) 010-0199", "+1 555 010 0199", "555.010.0199"])
def test_contact_values(value):
    assert looks_like_contact(value)


@pytest.mark.parametrize("value", ["Jane Doe", "Table 4", "12.50", "2024-03-01", "Order 1001", "555"])
def test_values_that_are_not_contact(value):
    assert not looks_like_contact(value)


def test_a_column_is_contact_by_heading_or_when_half_its_values_look_like_contacts():
    headings = ["Customer Name", "Notes", "Phone", "Net Sales"]
    rows = [["Jane Doe", "jane@example.test", "", "12.00"],
            ["Ann Lee", "ann@example.test", "", "8.00"],
            ["Bo Kim", "call back", "", "5.00"]]
    assert contact_columns(headings, rows) == (1, 2)
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_contacts.py -q`
Expected: FAIL, `ModuleNotFoundError`.

- [ ] **Step 3: Implement**

```python
# src/gambit/sales_import/contacts.py
"""Contact details (spec D4): emails, phone numbers, addresses and card digits are never stored or offered."""

from __future__ import annotations

import re
from collections.abc import Sequence

_CONTACT_WORDS = re.compile(
    r"\b(?:e-?mail|phone|mobile|telephone|address|street|zip|postal code|postcode|card number|card last|last 4|pan)\b",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"\+?\d?[\s.-]?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")


def is_contact_heading(heading: str) -> bool:
    return bool(_CONTACT_WORDS.search(heading or ""))


def looks_like_contact(value: str) -> bool:
    text = (value or "").strip()
    return bool(_EMAIL.fullmatch(text) or _PHONE.fullmatch(text))


def contact_columns(headings: Sequence[str], data_rows: Sequence[Sequence[str]]) -> tuple[int, ...]:
    found: list[int] = []
    for index, heading in enumerate(headings):
        if is_contact_heading(heading):
            found.append(index)
            continue
        values = [row[index].strip() for row in data_rows if index < len(row) and row[index].strip()]
        if values and sum(looks_like_contact(v) for v in values) * 2 >= len(values):
            found.append(index)
    return tuple(found)
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_sales_contacts.py -q`
Expected: all pass. (`Panini Sales` must not match `pan`: the `\b` boundaries handle it.)

- [ ] **Step 5: Record** — append `Task 2: complete (...)` to the progress file.

---

### Task 3: The reader (explicit matching, rows, checks, questions)

**Files:**
- Create: `src/gambit/sales_import/reader.py`
- Create fixtures: `tests/fixtures/sales/generic_detail.csv`, `tests/fixtures/sales/messy_detail.csv`
- Test: `tests/test_sales_reader.py`

**Interfaces:**
- Consumes: Task 1 contracts and values; Task 2 `contact_columns`, `looks_like_contact`;
  `gambit.books_import.grid.read_grid`, `Grid`, `GridError`; `gambit.books_import.contracts.ImportLimits`.
- Produces:
  - `read_sales_grid(data: bytes, limits: SalesLimits = SalesLimits()) -> Grid` (raises `GridError`)
  - `import_sales(data: bytes, options: SalesOptions, limits: SalesLimits = SalesLimits()) -> SalesImportResult`
  - `apply_layout_hook: Callable[[Grid], LayoutMatch | None]` is filled in Task 4. In this task `import_sales` calls
    `_recognise(grid)`, which returns `None` until Task 4 replaces it with `layouts.recognise`.

Fixture `tests/fixtures/sales/generic_detail.csv` (LF, invented values):

```csv
Sold On,Product,Units,Each,Total,Buyer,Buyer Email
2024-01-05,Latte,2,4.50,9.00,Jane Doe,jane@example.test
2024-01-05,Muffin,1,3.25,3.25,Walk-in,
2024-02-11,Latte,1,4.50,4.50,Jane Doe,jane@example.test
2024-02-12,Beans 1kg,1,18.00,18.00,Ann Lee,ann@example.test
2024-02-12,Latte,1,4.50,-4.50,Jane Doe,jane@example.test
2024-03-01,Muffin,2,3.25,,Bo Kim,
```

Fixture `tests/fixtures/sales/messy_detail.csv` (LF, invented values):

```csv
Sample Cafe
Sales export
Date,Item,Qty,Net,Tax,Tip,Status,Customer
3/1/24 10:22 AM,Latte,1,$4.50,$0.36,$1.00,Completed,jane@example.test
3/1/24 10:40 AM,Muffin,1,"$3,250.00",$0.26,,Voided,Ann Lee
3/2/24 9:05 AM,Latte,1,(4.50),($0.36),,Refunded,Ann Lee
Total,,,"$3,250.00",,,,
Generated 2024-03-03
```

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_reader.py
"""M6 Task 3: the sales reader with an explicit column matching. Ask, never guess; blank is never zero."""
from datetime import date
from decimal import Decimal
from pathlib import Path

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.reader import import_sales

FIX = Path(__file__).parent / "fixtures" / "sales"
GENERIC = (FIX / "generic_detail.csv").read_bytes()
MESSY = (FIX / "messy_detail.csv").read_bytes()
TODAY = date(2026, 10, 11)
GENERIC_COLUMNS = {0: Field.SALE_DATE, 1: Field.ITEM, 2: Field.QUANTITY, 3: Field.UNIT_PRICE, 4: Field.AMOUNT,
                   5: Field.CUSTOMER_NAME}
ANSWERED = dict(kind=SalesKind.DETAIL, header_row=1, columns=GENERIC_COLUMNS, today=TODAY,
                placeholders=frozenset({"walk-in"}), negatives_are_refunds=True)


def test_an_unrecognised_file_with_no_matching_is_hard_to_read():
    result = import_sales(GENERIC, SalesOptions(today=TODAY))
    assert result.status is ImportStatus.NEEDS_ANSWERS
    assert "layout_not_recognised" in result.hard_to_read
    assert result.lines == ()


def test_the_owners_matching_reads_every_line_and_drops_the_email_column():
    result = import_sales(GENERIC, SalesOptions(**ANSWERED))
    assert result.status is ImportStatus.READY, (result.problems, result.questions, result.checks)
    assert 6 in result.contact_columns and 6 not in result.columns
    assert [line.source_row for line in result.lines] == [2, 3, 4, 5, 6]
    assert result.lines[0].amount == Decimal("9.00") and result.lines[0].customer_name == "Jane Doe"


def test_a_blank_amount_is_left_out_and_never_zero():
    result = import_sales(GENERIC, SalesOptions(**ANSWERED))
    assert all(line.source_row != 7 for line in result.lines)
    assert any(p.code == "blank_amount" and p.rows == (7,) for p in result.problems)
    assert result.counts.blank_amount == 1
    assert result.counts.net_sales == Decimal("9.00") + Decimal("3.25") + Decimal("4.50") + Decimal("18.00") - Decimal("4.50")


def test_placeholders_are_found_and_count_as_no_customer_once_confirmed():
    unconfirmed = import_sales(GENERIC, SalesOptions(**{**ANSWERED, "placeholders": None}))
    assert "Walk-in" in unconfirmed.placeholders_found
    assert any(q.question_id == "placeholders" for q in unconfirmed.questions)
    confirmed = import_sales(GENERIC, SalesOptions(**ANSWERED))
    muffin = next(line for line in confirmed.lines if line.source_row == 3)
    assert muffin.customer_name is None


def test_unmarked_negative_amounts_are_asked_about():
    asked = import_sales(GENERIC, SalesOptions(**{**ANSWERED, "negatives_are_refunds": None}))
    assert any(q.question_id == "negatives" and q.blocking for q in asked.questions)
    assert asked.status is ImportStatus.NEEDS_ANSWERS
    refunds = import_sales(GENERIC, SalesOptions(**ANSWERED))
    assert next(l for l in refunds.lines if l.source_row == 6).refund is True
    left_out = import_sales(GENERIC, SalesOptions(**{**ANSWERED, "negatives_are_refunds": False}))
    assert all(l.source_row != 6 for l in left_out.lines)


def test_names_are_never_merged_by_guesswork():
    data = GENERIC.replace(b"Ann Lee", b"Jane D.")
    result = import_sales(data, SalesOptions(**ANSWERED))
    assert {l.customer_name for l in result.lines} >= {"Jane Doe", "Jane D."}


MESSY_COLUMNS = {0: Field.SALE_DATE, 1: Field.ITEM, 2: Field.QUANTITY, 3: Field.AMOUNT, 4: Field.TAX, 5: Field.TIP,
                 6: Field.STATUS, 7: Field.CUSTOMER_NAME}
MESSY_ANSWERED = dict(kind=SalesKind.DETAIL, header_row=3, columns=MESSY_COLUMNS, today=TODAY, date_order="MDY",
                      two_digit_years=True, placeholders=frozenset(), negatives_are_refunds=False)


def test_two_digit_years_are_asked_not_assumed():
    result = import_sales(MESSY, SalesOptions(**{**MESSY_ANSWERED, "two_digit_years": None}))
    assert any(q.question_id == "two_digit_years" for q in result.questions)
    assert result.status is ImportStatus.NEEDS_ANSWERS


def test_messy_file_titles_footers_totals_voids_refunds_tax_and_tips():
    result = import_sales(MESSY, SalesOptions(**MESSY_ANSWERED))
    assert result.status is ImportStatus.READY, (result.problems, result.questions, result.checks)
    rows = {line.source_row: line for line in result.lines}
    assert set(rows) == {4, 6}                       # row 5 voided, row 7 total, row 8 footer
    assert rows[4].amount == Decimal("4.50") and rows[4].tax == Decimal("0.36") and rows[4].tip == Decimal("1.00")
    assert rows[4].sale_date == date(2024, 3, 1)
    assert rows[6].refund is True and rows[6].amount == Decimal("-4.50")
    assert result.counts.voided == 1 and result.counts.subtotals == 1


def test_an_email_in_the_name_column_is_dropped_and_counted():
    result = import_sales(MESSY, SalesOptions(**MESSY_ANSWERED))
    row4 = next(l for l in result.lines if l.source_row == 4)
    assert row4.customer_name is None
    assert result.counts.names_dropped_as_contact == 1


def test_future_dates_fail_the_check():
    result = import_sales(GENERIC, SalesOptions(**{**ANSWERED, "today": date(2024, 2, 1)}))
    assert result.status is ImportStatus.NEEDS_ANSWERS
    assert any(c.name == "no_future_dates" and not c.passed for c in result.checks)


def test_quantity_times_price_must_match_the_amount():
    data = GENERIC.replace(b"2024-01-05,Latte,2,4.50,9.00", b"2024-01-05,Latte,2,4.50,7.00")
    result = import_sales(data, SalesOptions(**ANSWERED))
    check = next(c for c in result.checks if c.name == "quantity_x_price")
    assert check.rows == (2,)


def test_european_decimals_are_refused_with_a_message():
    data = GENERIC.replace(b"18.00,Ann", b"\"1.018,00\",Ann")
    result = import_sales(data, SalesOptions(**ANSWERED))
    assert result.status is ImportStatus.REFUSED
    assert any(p.code == "european_decimals" for p in result.problems)


def test_many_unreadable_rows_make_the_file_hard_to_read():
    bad = b"\n".join([GENERIC.splitlines()[0]] + [b"soon,Latte,1,4.50,4.50,Jane Doe,"] * 30) + b"\n"
    result = import_sales(bad, SalesOptions(**ANSWERED))
    assert "many_unreadable_rows" in result.hard_to_read


def test_too_many_columns_is_refused():
    wide = (",".join(f"c{i}" for i in range(61)) + "\n" + ",".join("1" for _ in range(61)) + "\n").encode()
    result = import_sales(wide, SalesOptions(today=TODAY))
    assert result.status is ImportStatus.REFUSED


def test_same_input_same_result():
    a = import_sales(GENERIC, SalesOptions(**ANSWERED))
    b = import_sales(GENERIC, SalesOptions(**ANSWERED))
    assert a == b
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_reader.py -q`
Expected: FAIL, `ModuleNotFoundError: No module named 'gambit.sales_import.reader'`.

- [ ] **Step 3: Implement the reader**

```python
# src/gambit/sales_import/reader.py
"""Sales file -> standard sales lines (spec sections 2 to 3). Pure and deterministic.

Order of work: read the grid; choose the matching (owner's, else a recognised layout, else none: hard to read);
drop contact columns; read each data row; build questions for anything undecided; run the checks; decide the status.
Messages never quote a cell: they name record numbers only."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType

from gambit.books_import.contracts import ImportLimits
from gambit.books_import.grid import Grid, GridError, read_grid
from gambit.sales_import.contacts import contact_columns, looks_like_contact
from gambit.sales_import.contracts import (
    DATE_FIELDS, DEFAULT_PLACEHOLDERS, Check, Counts, Field, ImportStatus, Problem, Question, SalesImportResult,
    SalesKind, SalesLimits, SalesLine, SalesOptions,
)
from gambit.sales_import.values import read_date, read_money

_VOID = frozenset({"void", "voided", "canceled", "cancelled", "deleted"})
_REFUND = frozenset({"refund", "refunded", "return", "returned"})
_TRUE = frozenset({"yes", "y", "true", "1", "refund", "refunded"})
_MAX_SHOWN_ROWS = 20


def _recognise(grid: Grid):  # replaced by layouts.recognise in Task 4
    return None


def read_sales_grid(data: bytes, limits: SalesLimits = SalesLimits()) -> Grid:
    return read_grid(data, ImportLimits(
        max_bytes=limits.max_bytes, max_rows=limits.max_data_rows + 100, max_columns=limits.max_columns,
        max_field_chars=limits.max_field_chars, max_cells=(limits.max_data_rows + 100) * limits.max_columns,
        header_scan_rows=limits.header_scan_rows,
    ))


def _refused(code: str, message: str) -> SalesImportResult:
    return SalesImportResult(ImportStatus.REFUSED, None, None, None, None, MappingProxyType({}), (), (), (),
                             (Problem(code, message),), (), (), ())


def _cell(row: tuple[str, ...], columns: Mapping[Field, int], f: Field) -> str:
    index = columns.get(f)
    return row[index].strip() if index is not None and index < len(row) else ""


def _is_subtotal(row: tuple[str, ...]) -> bool:
    first = next((c.strip() for c in row if c.strip()), "")
    return first.casefold().startswith("total")


def import_sales(data: bytes, options: SalesOptions, limits: SalesLimits = SalesLimits()) -> SalesImportResult:
    try:
        grid = read_sales_grid(data, limits)
    except GridError as error:
        return _refused(error.code.lower(), error.message)

    layout = None if options.columns is not None else _recognise(grid)
    if options.columns is not None:
        header_row, by_column = options.header_row, dict(options.columns)
    elif layout is not None:
        header_row, by_column = layout.header_row, dict(layout.columns)
    else:
        header_row, by_column = None, {}
    headings = grid.rows[header_row - 1] if header_row else ()
    first_data = header_row or 0
    body = [grid.rows[i] for i in range(first_data, len(grid.rows))]
    if len(body) > limits.max_data_rows:
        return _refused("too_many_rows", f"The file has more than {limits.max_data_rows:,} rows.")

    contacts = contact_columns(headings, body) if headings else ()
    for index in contacts:
        by_column.pop(index, None)
    columns = {f: i for i, f in by_column.items()}

    kind = options.kind or (layout.kind if layout is not None else None)
    hard: list[str] = []
    if layout is None and options.columns is None:
        hard.append("layout_not_recognised")
    date_field = Field.SALE_DATE if kind is not SalesKind.SUMMARY else None
    if options.columns is not None or layout is not None:
        if kind is SalesKind.DETAIL and Field.SALE_DATE not in columns:
            hard.append("no_date")
        if Field.AMOUNT not in columns:
            hard.append("no_amount")

    questions: list[Question] = []
    if kind is None:
        questions.append(Question("kind", "What kind of sales file is this?", (
            ("detail", "One row per sale or item, each with its own date"),
            ("summary", "One row per customer or item for a whole period"))))

    problems: list[Problem] = []
    lines: list[SalesLine] = []
    blank_rows, unreadable_rows, void_rows, subtotal_rows, skipped_rows = [], [], [], [], []
    negative_rows, two_digit_rows, needs_order_rows, contact_name_rows = [], [], [], []
    european = False
    placeholders = options.placeholders if options.placeholders is not None else DEFAULT_PLACEHOLDERS
    placeholders_found: set[str] = set()

    for offset, row in enumerate(body):
        number = first_data + offset + 1
        if number in options.skip_rows or not any(c.strip() for c in row):
            continue
        if not columns:
            continue
        if _is_subtotal(row):
            subtotal_rows.append(number)
            continue
        status = _cell(row, columns, Field.STATUS).casefold()
        if status in _VOID:
            void_rows.append(number)
            continue
        money = read_money(_cell(row, columns, Field.AMOUNT))
        if money.kind == "european":
            european = True
            continue
        filled = sum(1 for c in row if c.strip())
        if money.kind == "blank":
            (skipped_rows if filled < 2 else blank_rows).append(number)
            continue
        if money.kind != "number":
            (skipped_rows if filled < 2 else unreadable_rows).append(number)
            continue
        sale_date = None
        if date_field is not None and Field.SALE_DATE in columns:
            read = read_date(_cell(row, columns, Field.SALE_DATE), options.date_order, options.two_digit_years)
            if read.kind == "two_digit":
                two_digit_rows.append(number)
                continue
            if read.kind == "needs_order":
                needs_order_rows.append(number)
                continue
            if read.kind != "date":
                unreadable_rows.append(number)
                continue
            sale_date = read.value
        refund = status in _REFUND or _cell(row, columns, Field.REFUND).casefold() in _TRUE
        if money.value < 0 and not refund:
            negative_rows.append(number)
            if options.negatives_are_refunds is None:
                continue
            if not options.negatives_are_refunds:
                continue
            refund = True
        name = _cell(row, columns, Field.CUSTOMER_NAME)
        name = " ".join(name.split()) or None
        if name and looks_like_contact(name):
            contact_name_rows.append(number)
            name = None
        if name and name.casefold() in placeholders:
            placeholders_found.add(name)
            if options.placeholders is not None:
                name = None

        def num(f: Field) -> Decimal | None:
            m = read_money(_cell(row, columns, f))
            return m.value if m.kind == "number" else None

        lines.append(SalesLine(
            source_row=number, amount=money.value, sale_date=sale_date,
            period_start=options.period[0] if kind is SalesKind.SUMMARY and options.period else None,
            period_end=options.period[1] if kind is SalesKind.SUMMARY and options.period else None,
            gross_amount=num(Field.GROSS_AMOUNT), discount=num(Field.DISCOUNT), tax=num(Field.TAX), tip=num(Field.TIP),
            refund=refund, quantity=num(Field.QUANTITY), unit_price=num(Field.UNIT_PRICE),
            item=_cell(row, columns, Field.ITEM) or None, item_category=_cell(row, columns, Field.ITEM_CATEGORY) or None,
            customer_name=name, order_id=_cell(row, columns, Field.ORDER_ID) or None,
            channel=_cell(row, columns, Field.CHANNEL) or None, location=_cell(row, columns, Field.LOCATION) or None,
        ))

    if european:
        return _refused("european_decimals", "Amounts are written with a decimal comma (1.234,56). Solwise reads "
                        "US-style amounts only. Export the file with US number formatting and upload it again.")
    if two_digit_rows:
        questions.append(Question("two_digit_years", "Dates in this file use two-digit years (for example 3/1/24). "
                                  "Are they years in the 2000s (24 is 2024)?", (("yes", "Yes"), ("no", "No"))))
    if needs_order_rows and options.date_order is None:
        questions.append(Question("date_order", "Dates such as 03/04/2024 can be read two ways. Which comes first?",
                                  (("MDY", "Month first (March 4)"), ("DMY", "Day first (3 April)"))))
    if negative_rows and options.negatives_are_refunds is None:
        questions.append(Question("negatives", f"{len(negative_rows)} rows have a negative amount and no refund marker. "
                                  "What are they?", (("yes", "Refunds"), ("no", "Leave them out"))))
    if placeholders_found and options.placeholders is None:
        questions.append(Question("placeholders", "These names look like placeholders, not customers. Count them as "
                                  "\"no customer\"?", (("yes", "Yes"), ("no", "No, they are real customers")),
                                  examples=tuple(sorted(placeholders_found))))
    if kind is SalesKind.SUMMARY and options.period is None:
        questions.append(Question("period", "Which dates does this summary cover?", ()))

    def show(rows: list[int]) -> tuple[int, ...]:
        return tuple(rows[:_MAX_SHOWN_ROWS])

    if blank_rows:
        problems.append(Problem("blank_amount", f"{len(blank_rows)} rows have no amount and were left out. "
                                "A missing amount is never counted as zero.", show(blank_rows)))
    if unreadable_rows:
        problems.append(Problem("unreadable", f"{len(unreadable_rows)} rows could not be read and were left out.",
                                show(unreadable_rows)))
    if void_rows:
        problems.append(Problem("voided", f"{len(void_rows)} voided rows were left out.", show(void_rows)))
    if subtotal_rows:
        problems.append(Problem("subtotal", f"{len(subtotal_rows)} total rows were left out.", show(subtotal_rows)))
    if contact_name_rows:
        problems.append(Problem("name_was_contact", f"{len(contact_name_rows)} customer names were an email address "
                                "or phone number and were dropped.", show(contact_name_rows)))

    data_rows = len(lines) + len(blank_rows) + len(unreadable_rows) + len(negative_rows if options.negatives_are_refunds is not True else [])
    if data_rows and len(unreadable_rows) * 20 > data_rows:
        hard.append("many_unreadable_rows")

    checks: list[Check] = []
    today = options.today
    future = [l.source_row for l in lines if today and l.sale_date and l.sale_date > today]
    checks.append(Check("no_future_dates", not future, "Dates after today." if future else "No dates after today.",
                        show(future)))
    mismatched = []
    for l in lines:
        if l.quantity is not None and l.unit_price is not None:
            expected = l.quantity * l.unit_price - (l.discount or Decimal("0"))
            if abs(abs(expected) - abs(l.amount)) >= Decimal("0.01"):
                mismatched.append(l.source_row)
    has_qp = any(l.quantity is not None and l.unit_price is not None for l in lines)
    if has_qp:
        checks.append(Check("quantity_x_price", len(mismatched) * 20 <= len(lines),
                            f"{len(mismatched)} rows where quantity x unit price does not equal the amount.",
                            show(mismatched)))
    if kind is SalesKind.SUMMARY:
        checks.append(Check("summary_has_period", options.period is not None, "A summary needs the dates it covers."))

    dates = [l.sale_date for l in lines if l.sale_date] + [d for l in lines for d in (l.period_start, l.period_end) if d]
    counts = Counts(
        records=len(grid.rows), rows_read=len(lines),
        rows_left_out=len(blank_rows) + len(unreadable_rows) + len(void_rows) + len(subtotal_rows),
        voided=len(void_rows), subtotals=len(subtotal_rows), blank_amount=len(blank_rows),
        unreadable=len(unreadable_rows), names_dropped_as_contact=len(contact_name_rows),
        customers=len({l.customer_name for l in lines if l.customer_name}),
        items=len({l.item for l in lines if l.item}),
        net_sales=sum((l.amount for l in lines), Decimal("0")),
        date_from=min(dates) if dates else None, date_to=max(dates) if dates else None,
    )
    blocking = [q for q in questions if q.blocking]
    ready = (not hard and not blocking and all(c.passed for c in checks) and lines and kind is not None)
    return SalesImportResult(
        status=ImportStatus.READY if ready else ImportStatus.NEEDS_ANSWERS, kind=kind,
        layout=layout.layout_id if layout is not None else None,
        layout_label=layout.label if layout is not None else None,
        header_row=header_row, columns=MappingProxyType(dict(by_column)), headings=tuple(headings),
        contact_columns=contacts, lines=tuple(lines), problems=tuple(problems), questions=tuple(questions),
        checks=tuple(checks), hard_to_read=tuple(hard), counts=counts,
        placeholders_found=tuple(sorted(placeholders_found)),
    )
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_sales_reader.py -q`
Expected: all pass. Likely adjustments, each a real fix not a test change:
- the messy file's footer row 8 (`Generated 2024-03-03`) must land in `skipped_rows`, not `unreadable_rows`;
- the `"$3,250.00"` voided row 5 must be counted as voided before its amount is read;
- the `quantity_x_price` check compares absolute values so refunds with positive quantity pass.

- [ ] **Step 5: Mutation check M6** — change `if money.kind == "blank":` to treat blank as `Decimal("0")` (append a
  line with amount 0 instead of `continue`). Run `python -m pytest tests/test_sales_reader.py::test_a_blank_amount_is_left_out_and_never_zero -q`;
  it must FAIL. Restore exactly; re-run; it must PASS.

- [ ] **Step 6: Record** — append `Task 3: complete (... ; M6 caught)`.

---

### Task 4: Known layouts

**Files:**
- Create: `src/gambit/sales_import/layouts.py`
- Modify: `src/gambit/sales_import/reader.py` (replace `_recognise`; add group-row customers)
- Create fixtures (LF, invented values): `tests/fixtures/sales/square_item_sales.csv`,
  `square_transactions.csv`, `toast_item_details.csv`, `qb_sales_by_customer_detail.csv`,
  `qb_sales_by_customer_summary.csv`, `qb_sales_by_item_summary.csv`
- Test: `tests/test_sales_layouts.py`

**Note on coverage:** Clover and Xero layouts are **not** in this task. Their published column lists could not be
confirmed; they are added from the owner's real samples using the procedure in Step 6 (spec D8). Say so in the report.

**Interfaces:**
- Produces:
  - `LayoutSpec(layout_id: str, label: str, kind: SalesKind, headings: Mapping[str, Field | None], required:
    frozenset[str], customer_from_groups: bool = False, period_from_title: bool = False)`; heading keys are
    casefolded; `""` names a blank first heading; value `None` means "known column, ignored".
  - `LayoutMatch(layout_id: str, label: str, kind: SalesKind, header_row: int, columns: Mapping[int, Field],
    customer_from_groups: bool, period: tuple[date, date] | None)`
  - `recognise(grid: Grid) -> LayoutMatch | None`
  - `LAYOUTS: tuple[LayoutSpec, ...]`

Fixture `tests/fixtures/sales/square_item_sales.csv`:

```csv
Date,Time,Time Zone,Category,Item,Qty,Price Point Name,SKU,Modifiers Applied,Gross Sales,Discounts,Net Sales,Tax,Transaction ID,Payment ID,Device Name,Notes,Details,Event Type,Location,Dining Option,Customer ID,Customer Name,Customer Reference ID,Unit,Count,Itemization Type,Fulfillment Note,Channel,Token,Card Brand,PAN Suffix
2024-01-05,08:12:01,Pacific Time (US & Canada),Coffee,Latte,2,Regular,,,$9.00,$0.00,$9.00,$0.72,T1,P1,Front,,,Payment,Main St,For Here,C1,Jane Doe,,,,Physical Item,,Point of Sale,tok1,Visa,4242
2024-01-05,08:30:44,Pacific Time (US & Canada),Bakery,Muffin,1,Regular,,,$3.25,$0.00,$3.25,$0.26,T2,P2,Front,,,Payment,Main St,To Go,,,,,,Physical Item,,Point of Sale,tok2,Mastercard,1111
2024-02-12,09:01:10,Pacific Time (US & Canada),Coffee,Latte,1,Regular,,,($4.50),$0.00,($4.50),($0.36),T3,P3,Front,,,Refund,Main St,For Here,C1,Jane Doe,,,,Physical Item,,Point of Sale,tok3,Visa,4242
```

Fixture `tests/fixtures/sales/square_transactions.csv`:

```csv
Date,Time,Time Zone,Gross Sales,Discounts,Service Charges,Net Sales,Gift Card Sales,Tax,Tip,Partial Refunds,Total Collected,Source,Card,Card Entry Methods,Cash,Square Gift Card,Other Tender,Other Tender Type,Other Tender Note,Fees,Net Total,Transaction ID,Payment ID,Card Brand,PAN Suffix,Device Name,Staff Name,Staff ID,Details,Description,Event Type,Location,Dining Options,Customer ID,Customer Name,Customer Reference ID,Device Nickname,Channel
2024-01-05,08:12:01,Pacific Time (US & Canada),$9.00,$0.00,$0.00,$9.00,$0.00,$0.72,$1.00,$0.00,$10.72,Square POS,$10.72,Tapped,$0.00,$0.00,$0.00,,,($0.31),$10.41,T1,P1,Visa,4242,Front,Sam,S1,,Latte x 2,Payment,Main St,For Here,C1,Jane Doe,,Front,Point of Sale
```

Fixture `tests/fixtures/sales/toast_item_details.csv`:

```csv
Location,Order Id,Order #,Sent Date,Order Date,Check Id,Server,Table,Dining Area,Service,Dining Option,Item Selection Id,Item Id,Master Id,SKU,PLU,Menu Item,Menu Subgroup(s),Menu Group,Menu,Sales Category,Gross Price,Discount,Net Price,Qty,Tax,Void?,Deferred,Tax Exempt,Tax Inclusion Option,Dining Option Tax,Tab Name
Main St,O1,101,3/1/2024 10:22 AM,3/1/2024 10:20 AM,K1,Sam,4,Patio,Lunch,Dine In,S1,I1,M1,,,Burger,,Mains,Lunch,Food,14.00,0.00,14.00,1,1.12,false,false,false,,,Jane Doe
Main St,O2,102,3/1/2024 10:40 AM,3/1/2024 10:38 AM,K2,Sam,5,Patio,Lunch,Dine In,S2,I2,M2,,,Fries,,Sides,Lunch,Food,5.00,0.00,5.00,1,0.40,true,false,false,,,Ann Lee
```

Fixture `tests/fixtures/sales/qb_sales_by_customer_detail.csv`:

```csv
Sample Cafe LLC
Sales by Customer Detail
"January 1 - March 31, 2024"

,Date,Transaction Type,Num,Product/Service,Memo/Description,Qty,Sales Price,Amount,Balance
Jane Doe,,,,,,,,,
,01/05/2024,Invoice,1001,Catering Tray,,2,45.00,90.00,90.00
,02/11/2024,Invoice,1007,Catering Tray,,1,45.00,45.00,135.00
Total for Jane Doe,,,,,,,,$135.00,
Ann Lee,,,,,,,,,
,03/01/2024,Sales Receipt,1010,Coffee Beans,,3,18.00,54.00,54.00
Total for Ann Lee,,,,,,,,$54.00,
TOTAL,,,,,,,,$189.00,

"Accrual Basis Monday, April 1, 2024 09:00 AM GMT-07:00"
```

Fixture `tests/fixtures/sales/qb_sales_by_customer_summary.csv`:

```csv
Sample Cafe LLC
Sales by Customer Summary
"January 1 - March 31, 2024"

,Total
Jane Doe,135.00
Ann Lee,54.00
TOTAL,$189.00

"Accrual Basis Monday, April 1, 2024 09:00 AM GMT-07:00"
```

Fixture `tests/fixtures/sales/qb_sales_by_item_summary.csv`:

```csv
Sample Cafe LLC
Sales by Product/Service Summary
"January 1 - March 31, 2024"

,Quantity,Amount,% of Sales,Avg Price,COGS,Gross Margin,Gross Margin %
Catering Tray,3,135.00,71.43 %,45.00,,,
Coffee Beans,3,54.00,28.57 %,18.00,,,
TOTAL,6,$189.00,100.00 %,,,,
```

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_layouts.py
"""M6 Task 4: known layouts are recognised by their headings, read with no questions where nothing is ambiguous."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.layouts import recognise
from gambit.sales_import.reader import import_sales, read_sales_grid

FIX = Path(__file__).parent / "fixtures" / "sales"
TODAY = date(2026, 10, 11)
NO_PLACEHOLDERS = dict(today=TODAY, placeholders=frozenset())


def load(name: str) -> bytes:
    return (FIX / name).read_bytes()


@pytest.mark.parametrize("name, layout_id, kind", [
    ("square_item_sales.csv", "square_item_sales", SalesKind.DETAIL),
    ("square_transactions.csv", "square_transactions", SalesKind.DETAIL),
    ("toast_item_details.csv", "toast_item_details", SalesKind.DETAIL),
    ("qb_sales_by_customer_detail.csv", "qb_sales_by_customer_detail", SalesKind.DETAIL),
    ("qb_sales_by_customer_summary.csv", "qb_sales_by_customer_summary", SalesKind.SUMMARY),
    ("qb_sales_by_item_summary.csv", "qb_sales_by_item_summary", SalesKind.SUMMARY),
])
def test_each_known_layout_is_recognised(name, layout_id, kind):
    match = recognise(read_sales_grid(load(name)))
    assert match is not None and match.layout_id == layout_id and match.kind is kind


def test_an_extra_column_does_not_stop_recognition_and_is_ignored():
    data = load("square_item_sales.csv").replace(b"Card Brand,PAN Suffix", b"Card Brand,PAN Suffix,My Extra", 1)
    match = recognise(read_sales_grid(data))
    assert match is not None and match.layout_id == "square_item_sales"
    assert 32 not in match.columns


def test_square_item_sales_reads_refunds_and_never_keeps_card_digits():
    result = import_sales(load("square_item_sales.csv"), SalesOptions(**NO_PLACEHOLDERS))
    assert result.status is ImportStatus.READY, (result.questions, result.problems, result.checks)
    assert [l.amount for l in result.lines] == [Decimal("9.00"), Decimal("3.25"), Decimal("-4.50")]
    assert result.lines[2].refund is True                 # Event Type: Refund
    assert result.lines[0].tax == Decimal("0.72")
    headings = result.headings
    assert headings.index("PAN Suffix") in result.contact_columns


def test_square_transactions_keeps_tax_and_tip_out_of_the_amount():
    result = import_sales(load("square_transactions.csv"), SalesOptions(**NO_PLACEHOLDERS))
    line = result.lines[0]
    assert line.amount == Decimal("9.00") and line.tax == Decimal("0.72") and line.tip == Decimal("1.00")


def test_toast_voids_are_left_out():
    result = import_sales(load("toast_item_details.csv"), SalesOptions(**NO_PLACEHOLDERS, date_order="MDY"))
    assert [l.source_row for l in result.lines] == [2] and result.counts.voided == 1


def test_quickbooks_detail_takes_the_customer_from_group_rows():
    result = import_sales(load("qb_sales_by_customer_detail.csv"), SalesOptions(**NO_PLACEHOLDERS, date_order="MDY"))
    assert result.status is ImportStatus.READY, (result.questions, result.problems, result.checks)
    assert [(l.customer_name, l.amount) for l in result.lines] == [
        ("Jane Doe", Decimal("90.00")), ("Jane Doe", Decimal("45.00")), ("Ann Lee", Decimal("54.00"))]
    assert result.counts.subtotals == 3                   # two "Total for" rows and TOTAL


def test_quickbooks_summary_takes_its_period_from_the_title():
    result = import_sales(load("qb_sales_by_customer_summary.csv"), SalesOptions(**NO_PLACEHOLDERS))
    assert result.status is ImportStatus.READY, (result.questions, result.problems, result.checks)
    assert {(l.customer_name, l.period_start, l.period_end) for l in result.lines} == {
        ("Jane Doe", date(2024, 1, 1), date(2024, 3, 31)), ("Ann Lee", date(2024, 1, 1), date(2024, 3, 31))}


def test_quickbooks_item_summary_reads_items_and_quantities():
    result = import_sales(load("qb_sales_by_item_summary.csv"), SalesOptions(**NO_PLACEHOLDERS))
    assert [(l.item, l.quantity, l.amount) for l in result.lines] == [
        ("Catering Tray", Decimal("3"), Decimal("135.00")), ("Coffee Beans", Decimal("3"), Decimal("54.00"))]
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_layouts.py -q`
Expected: FAIL, `ModuleNotFoundError: No module named 'gambit.sales_import.layouts'`.

- [ ] **Step 3: Implement the layouts**

```python
# src/gambit/sales_import/layouts.py
"""Known sales export layouts, recognised by exact headings (spec section 4.1). Add a layout from an owner's real
sample by copying its heading row into a new LayoutSpec and a synthetic fixture (plan Task 4, Step 6)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType

from gambit.books_import.grid import Grid
from gambit.books_import.values import parse_period
from gambit.sales_import.contracts import Field, SalesKind

F = Field


@dataclass(frozen=True, slots=True)
class LayoutSpec:
    layout_id: str
    label: str
    kind: SalesKind
    headings: Mapping[str, Field | None]
    required: frozenset[str]
    customer_from_groups: bool = False
    period_from_title: bool = False


@dataclass(frozen=True, slots=True)
class LayoutMatch:
    layout_id: str
    label: str
    kind: SalesKind
    header_row: int
    columns: Mapping[int, Field]
    customer_from_groups: bool
    period: tuple[date, date] | None


def _spec(layout_id, label, kind, headings, required, **flags) -> LayoutSpec:
    return LayoutSpec(layout_id, label, kind, MappingProxyType({k.casefold(): v for k, v in headings.items()}),
                      frozenset(r.casefold() for r in required), **flags)


LAYOUTS: tuple[LayoutSpec, ...] = (
    _spec("square_item_sales", "Square item sales", SalesKind.DETAIL, {
        "Date": F.SALE_DATE, "Category": F.ITEM_CATEGORY, "Item": F.ITEM, "Qty": F.QUANTITY,
        "Gross Sales": F.GROSS_AMOUNT, "Discounts": F.DISCOUNT, "Net Sales": F.AMOUNT, "Tax": F.TAX,
        "Transaction ID": F.ORDER_ID, "Event Type": F.STATUS, "Location": F.LOCATION, "Customer Name": F.CUSTOMER_NAME,
        "Channel": F.CHANNEL,
    }, {"Date", "Item", "Qty", "Net Sales", "Event Type", "Price Point Name"}),
    _spec("square_transactions", "Square transactions", SalesKind.DETAIL, {
        "Date": F.SALE_DATE, "Gross Sales": F.GROSS_AMOUNT, "Discounts": F.DISCOUNT, "Net Sales": F.AMOUNT,
        "Tax": F.TAX, "Tip": F.TIP, "Transaction ID": F.ORDER_ID, "Event Type": F.STATUS, "Location": F.LOCATION,
        "Customer Name": F.CUSTOMER_NAME, "Channel": F.CHANNEL,
    }, {"Date", "Net Sales", "Total Collected", "Event Type"}),
    _spec("toast_item_details", "Toast item selection details", SalesKind.DETAIL, {
        "Location": F.LOCATION, "Order Id": F.ORDER_ID, "Order Date": F.SALE_DATE, "Dining Option": F.CHANNEL,
        "Menu Item": F.ITEM, "Sales Category": F.ITEM_CATEGORY, "Gross Price": F.GROSS_AMOUNT,
        "Discount": F.DISCOUNT, "Net Price": F.AMOUNT, "Qty": F.QUANTITY, "Tax": F.TAX, "Void?": F.STATUS,
    }, {"Order Id", "Order Date", "Menu Item", "Net Price", "Void?"}),
    _spec("qb_sales_by_customer_detail", "QuickBooks sales by customer (detail)", SalesKind.DETAIL, {
        "Date": F.SALE_DATE, "Num": F.ORDER_ID, "Product/Service": F.ITEM, "Qty": F.QUANTITY,
        "Sales Price": F.UNIT_PRICE, "Amount": F.AMOUNT, "Transaction Type": None, "Memo/Description": None,
        "Balance": None,
    }, {"Date", "Transaction Type", "Num", "Product/Service", "Amount", "Balance"}, customer_from_groups=True),
    _spec("qb_sales_by_customer_summary", "QuickBooks sales by customer (summary)", SalesKind.SUMMARY, {
        "": F.CUSTOMER_NAME, "Total": F.AMOUNT,
    }, {"", "Total"}, period_from_title=True),
    _spec("qb_sales_by_item_summary", "QuickBooks sales by product/service (summary)", SalesKind.SUMMARY, {
        "": F.ITEM, "Quantity": F.QUANTITY, "Amount": F.AMOUNT, "% of Sales": None, "Avg Price": None,
        "COGS": None, "Gross Margin": None, "Gross Margin %": None,
    }, {"", "Quantity", "Amount", "% of Sales"}, period_from_title=True),
)


def _title_period(grid: Grid, header_index: int) -> tuple[date, date] | None:
    for row in grid.rows[:header_index]:
        for cell in row:
            parsed = parse_period(cell.strip()) if cell.strip() else None
            if parsed is not None and parsed.kind == "exact":
                return parsed.start, parsed.end
    return None


def recognise(grid: Grid) -> LayoutMatch | None:
    for index, row in enumerate(grid.rows[:30]):
        cells = [c.strip().casefold() for c in row]
        present = set(cells)
        for spec in LAYOUTS:
            if not spec.required <= present:
                continue
            if "" in spec.required and cells[0] != "":
                continue
            if len({c for c in cells if c}) != sum(1 for c in cells if c):   # repeated headings: not this layout
                continue
            columns = {i: spec.headings[c] for i, c in enumerate(cells)
                       if c in spec.headings and spec.headings[c] is not None and (c or i == 0)}
            period = _title_period(grid, index) if spec.period_from_title else None
            return LayoutMatch(spec.layout_id, spec.label, spec.kind, index + 1, MappingProxyType(columns),
                               spec.customer_from_groups, period)
    return None
```

- [ ] **Step 4: Wire layouts into the reader**

In `src/gambit/sales_import/reader.py`:

1. Delete `_recognise` and add `from gambit.sales_import.layouts import recognise as _recognise` near the imports.
2. Use the layout's title period for summaries: after `kind = ...`, add

```python
    period = options.period or (layout.period if layout is not None else None)
```

   and replace each `options.period` used for building lines, the `period` question and the `summary_has_period`
   check with `period`.
3. Event Type `Refund` and Toast `Void?` `true`: extend the sets:

```python
_VOID = frozenset({"void", "voided", "canceled", "cancelled", "deleted", "true"})
```

   and only treat `"true"` as void when the matched STATUS heading is `void?`. Do it explicitly:

```python
        status_heading = headings[columns[Field.STATUS]].strip().casefold() if Field.STATUS in columns and headings else ""
        is_void = status in _VOID - {"true"} or (status_heading == "void?" and status == "true")
        if is_void:
            void_rows.append(number)
            continue
```

4. Group-row customers (QuickBooks detail): before the row loop add `group_customer: str | None = None`; inside the
   loop, right after the blank-row check:

```python
        if layout is not None and layout.customer_from_groups:
            first = row[0].strip()
            rest_blank = not any(c.strip() for c in row[1:])
            if first and rest_blank and not first.casefold().startswith("total"):
                group_customer = " ".join(first.split())
                continue
```

   and where `name` is read: `name = _cell(row, columns, Field.CUSTOMER_NAME) or (group_customer or "")`.
5. `TOTAL` rows (QuickBooks) are subtotals already (`_is_subtotal` matches "total..."); the footer
   (`Accrual Basis ...`) has one filled cell, so it is skipped.

- [ ] **Step 5: Run to verify all sales tests pass**

Run: `python -m pytest tests/test_sales_layouts.py tests/test_sales_reader.py -q`
Expected: all pass. If `parse_period("January 1 - March 31, 2024")` does not return kind `exact`, print it; the
`books_import` README lists that label as read without a question, so the period must come back exact.

- [ ] **Step 6: Procedure for an owner's real sample** (repeat per sample; Clover and Xero arrive this way)
  1. Copy only its heading row (and any title rows' *shape*, with invented text) into a new fixture with 2 to 4
     invented data rows.
  2. Add a `_spec(...)` entry: map each useful heading to a `Field`, contact headings stay unmapped (they are dropped
     anyway), `required` = 4 to 6 headings that together are unique to that export.
  3. Add a parametrize row to `test_each_known_layout_is_recognised` and one reading test.
  4. Never commit a value from the real file.

- [ ] **Step 7: Record** — append `Task 4: complete (...)`.

---

### Task 5: The AI input profile (privacy boundary)

**Files:**
- Create: `src/gambit/sales_import/column_profile.py`
- Test: `tests/test_sales_column_profile.py`

**Interfaces:**
- Consumes: `read_sales_grid`, `Grid`; `values.read_money`, `values.read_date`.
- Produces:
  - `MAX_AI_COLUMNS = 40`
  - `profile(grid: Grid) -> dict | None` — `None` when the grid has more than 40 columns. Shape:
    `{"columns": int, "records": int, "headings_row_candidates": [...], "headings": [str, ...] (row texts of the 3
    most likely heading rows are NOT included; only the chosen candidate row's cells, see below), "row_shapes":
    [{"row": int, "cells": [type, ...]}], "column_stats": [{"index": int, "type": "date"|"number"|"text"|"empty",
    "samples": [str, ...] (dates/numbers only), "distinct": int, "blank": int, "mean_length": float}]}`

**Headings rule:** a heading row is unknown before matching, so the profile sends, for each of the first 40 records,
only its row shape; and it sends **the text of exactly one row**: the first row among the first 30 whose filled cells
are all text and number at least half the widest row's filled count. Those cells are headings, not customer data.
If no such row exists, `headings` is `[]`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_column_profile.py
"""M6 Task 5: nothing written in a file's text cells reaches the AI input (spec D6, section 5.2)."""
import csv
import io
import json
import secrets
from pathlib import Path

import pytest

from gambit.sales_import.column_profile import MAX_AI_COLUMNS, profile
from gambit.sales_import.reader import read_sales_grid
from gambit.sales_import.values import read_date, read_money

FIX = Path(__file__).parent / "fixtures" / "sales"
ALL_FIXTURES = sorted(FIX.glob("*.csv"))


def tokenise(data: bytes) -> tuple[bytes, dict[str, int]]:
    """Replace EVERY text cell with a unique random token; return token -> 1-based record number."""
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    tokens: dict[str, int] = {}
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            text = cell.strip()
            if not text or read_money(text).kind == "number" or read_date(text, "MDY", True).kind == "date":
                continue
            token = "zq" + secrets.token_hex(6)
            tokens[token] = r + 1
            row[c] = token
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue().encode(), tokens


@pytest.mark.parametrize("path", ALL_FIXTURES, ids=lambda p: p.name)
def test_only_the_one_heading_row_reaches_the_profile(path):
    data, tokens = tokenise(path.read_bytes())
    p = profile(read_sales_grid(data))
    sent = json.dumps(p)
    leaked = [t for t, row in tokens.items() if t in sent and row != p["headings_row"]]
    assert leaked == [], f"{len(leaked)} text cells outside the heading row leaked from {path.name}"
    if p["headings_row"] is not None:   # the chosen heading row comes before every data row
        grid = read_sales_grid(path.read_bytes())
        first_number_row = next((i + 1 for i, row in enumerate(grid.rows)
                                 if any(read_money(c.strip()).kind == "number" for c in row if c.strip())), None)
        assert first_number_row is None or p["headings_row"] < first_number_row


def test_samples_come_only_from_date_and_number_columns():
    p = profile(read_sales_grid((FIX / "generic_detail.csv").read_bytes()))
    for stat in p["column_stats"]:
        if stat["type"] in ("text", "empty"):
            assert stat["samples"] == []
        assert len(stat["samples"]) <= 5


def test_names_never_appear_even_as_samples():
    sent = json.dumps(profile(read_sales_grid((FIX / "generic_detail.csv").read_bytes())))
    for name in ("Jane Doe", "Ann Lee", "Bo Kim", "jane@example.test"):
        assert name not in sent


def test_a_file_wider_than_forty_columns_gets_no_profile():
    wide = (",".join(f"h{i}" for i in range(MAX_AI_COLUMNS + 1)) + "\n" + ",".join("1" for _ in range(MAX_AI_COLUMNS + 1)) + "\n")
    assert profile(read_sales_grid(wide.encode())) is None


def test_the_profile_has_no_filename_business_or_owner():
    sent = json.dumps(profile(read_sales_grid((FIX / "generic_detail.csv").read_bytes())))
    assert "generic_detail" not in sent
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_column_profile.py -q`
Expected: FAIL, `ModuleNotFoundError`.

- [ ] **Step 3: Implement**

```python
# src/gambit/sales_import/column_profile.py
"""The ONLY builder of anything sent to AI about an uploaded file (spec D6, section 5.2).

It sends row shapes, one heading row, samples from columns whose every non-blank value is a date or a number, and
statistics for every other column. It never sends any other text cell, the filename, the business or the owner."""

from __future__ import annotations

from gambit.books_import.grid import Grid
from gambit.sales_import.values import read_date, read_money

MAX_AI_COLUMNS = 40
SHAPE_HEAD = 40
SHAPE_TAIL = 10
MAX_SAMPLES = 5


def _type(text: str) -> str:
    t = text.strip()
    if not t:
        return "empty"
    if read_money(t).kind == "number":
        return "number"
    if read_date(t, "MDY", True).kind == "date" or read_date(t, "DMY", True).kind == "date":
        return "date"
    return "text"


def _heading_row(grid: Grid) -> int | None:
    widest = max((sum(1 for c in row if c.strip()) for row in grid.rows[:30]), default=0)
    for index, row in enumerate(grid.rows[:30]):
        filled = [c for c in row if c.strip()]
        if filled and len(filled) * 2 >= widest and all(_type(c) == "text" for c in filled):
            return index
    return None


def profile(grid: Grid) -> dict | None:
    if grid.width > MAX_AI_COLUMNS:
        return None
    heading_index = _heading_row(grid)
    rows = grid.rows
    shown = list(range(min(SHAPE_HEAD, len(rows)))) + list(range(max(SHAPE_HEAD, len(rows) - SHAPE_TAIL), len(rows)))
    shapes = [{"row": i + 1, "cells": [_type(c) for c in rows[i]]} for i in shown]
    body = rows[heading_index + 1:] if heading_index is not None else rows
    stats = []
    for col in range(grid.width):
        values = [row[col].strip() for row in body if col < len(row)]
        filled = [v for v in values if v]
        types = {_type(v) for v in filled}
        kind = "empty" if not filled else (types.pop() if len(types) == 1 and types <= {"date", "number"} else
                                           ("text" if "text" in types else "number"))
        samples = filled[:MAX_SAMPLES] if kind in ("date", "number") and all(_type(v) == kind for v in filled) else []
        stats.append({
            "index": col, "type": kind, "samples": samples, "distinct": len(set(filled)),
            "blank": len(values) - len(filled),
            "mean_length": round(sum(len(v) for v in filled) / len(filled), 1) if filled else 0.0,
        })
    return {
        "columns": grid.width, "records": len(rows),
        "headings_row": heading_index + 1 if heading_index is not None else None,
        "headings": list(rows[heading_index]) if heading_index is not None else [],
        "row_shapes": shapes, "column_stats": stats,
    }
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_sales_column_profile.py -q`
Expected: all pass. A failure of the "heading row comes before every data row" assertion means `_heading_row` picked
a title row or a data row (for example a summary row of text-only cells): fix `_heading_row`, not the test. A summary
fixture's heading row starts with a blank cell (`,Total`); blank cells do not count against "all filled cells are
text", so it still qualifies.

- [ ] **Step 5: Mutation check M1** — in `profile`, change `samples = filled[:MAX_SAMPLES] if kind in (...) ... else []`
  to `samples = filled[:MAX_SAMPLES]`. Run `python -m pytest tests/test_sales_column_profile.py -q`; the
  parametrized leak test must FAIL. Restore exactly; re-run; PASS.

- [ ] **Step 6: Record** — append `Task 5: complete (...; M1 caught)`.

---

### Task 6: `sales.db` store

**Files:**
- Create: `src/gambit/sales_store/__init__.py`, `src/gambit/sales_store/schema_v1.sql`,
  `src/gambit/sales_store/store.py`
- Modify: `tests/conftest.py` (add `GAMBIT_SALES_DB_PATH`)
- Test: `tests/test_sales_store.py`

**Interfaces:**
- Consumes: `SalesLine`, `SalesKind`; `gambit.db.connection.connect`, `resolve_db_path`, `default_db_path`.
- Produces:
  - `SALES_DB_PATH_ENV_VAR = "GAMBIT_SALES_DB_PATH"`, `MAX_UPLOADS_PER_OWNER = 50`
  - `SavedUpload` (frozen): `upload_id, owner_id, business_ref, kind, layout, layout_label, matching_source,
    source_sha256, matching_json, date_from, date_to, rows_read, rows_left_out, created_at`
  - `StoredLine` (frozen): every `SalesLine` field plus `customer_code: int | None`, `customer_name: str | None`
  - `class SalesStore(path: str | None = None, *, clock: Callable[[], str] = utc_now_text)` with:
    - `save_upload(owner_id, business_ref, *, kind, layout, layout_label, matching_source, source_sha256,
      matching_json, rows_left_out, lines: Sequence[SalesLine], replace_upload_id: str | None = None) -> str`
    - `find_duplicate(owner_id, business_ref, source_sha256, kind, matching_json) -> str | None`
    - `overlapping(owner_id, business_ref, date_from, date_to) -> list[SavedUpload]`
    - `get_upload(owner_id, upload_id) -> SavedUpload | None`
    - `list_uploads(owner_id) -> list[SavedUpload]`
    - `lines(owner_id, upload_id) -> list[StoredLine]`
    - `delete_upload(owner_id, upload_id) -> bool`
    - `delete_customer_names(owner_id, business_ref) -> int` (names blanked)
  - `class SalesStoreError(Exception)`, `class UploadLimitReached(SalesStoreError)`

- [ ] **Step 1: Add the conftest line**

In `tests/conftest.py`, inside `isolate_private_databases`, add:

```python
    monkeypatch.setenv("GAMBIT_SALES_DB_PATH", str(folder / "sales.db"))
```

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_sales_store.py
"""M6 Task 6: sales.db keeps owner-scoped uploads, lines and customers; names can be deleted for real."""
from datetime import date
from decimal import Decimal

import pytest

from gambit.sales_import import SalesKind, SalesLine
from gambit.sales_store import MAX_UPLOADS_PER_OWNER, SalesStore, UploadLimitReached


def lines(*rows):
    return [SalesLine(source_row=r, amount=Decimal(a), sale_date=d, customer_name=n, item="Latte")
            for r, a, d, n in rows]


JAN = lines((2, "9.00", date(2024, 1, 5), "Jane Doe"), (3, "3.25", date(2024, 1, 6), None))
FEB = lines((2, "4.50", date(2024, 2, 11), "Jane Doe"), (3, "18.00", date(2024, 2, 12), "Ann Lee"))


@pytest.fixture
def store(tmp_path):
    return SalesStore(str(tmp_path / "sales.db"))


def save(store, owner="alice", business="b1", data=JAN, sha="a" * 64, **kw):
    return store.save_upload(owner, business, kind=SalesKind.DETAIL, layout="square_item_sales",
                             layout_label="Square item sales", matching_source="layout", source_sha256=sha,
                             matching_json="{}", rows_left_out=0, lines=data, **kw)


def test_save_and_read_back_exact_amounts_and_source_rows(store):
    upload_id = save(store)
    saved = store.get_upload("alice", upload_id)
    assert saved.date_from == date(2024, 1, 5) and saved.date_to == date(2024, 1, 6) and saved.rows_read == 2
    got = store.lines("alice", upload_id)
    assert [(l.source_row, l.amount, l.customer_name) for l in got] == [(2, Decimal("9.00"), "Jane Doe"),
                                                                        (3, Decimal("3.25"), None)]


def test_another_owner_sees_nothing(store):
    upload_id = save(store)
    assert store.get_upload("bob", upload_id) is None
    assert store.lines("bob", upload_id) == []
    assert store.delete_upload("bob", upload_id) is False
    assert store.get_upload("alice", upload_id) is not None


def test_a_returning_customer_keeps_one_code_across_uploads(store):
    a, b = save(store), save(store, data=FEB, sha="b" * 64)
    jane = {l.customer_code for u in (a, b) for l in store.lines("alice", u) if l.customer_name == "Jane Doe"}
    assert len(jane) == 1


def test_duplicate_and_overlap(store):
    upload_id = save(store)
    assert store.find_duplicate("alice", "b1", "a" * 64, SalesKind.DETAIL, "{}") == upload_id
    assert store.find_duplicate("alice", "b1", "a" * 64, SalesKind.DETAIL, '{"x":1}') is None
    assert [u.upload_id for u in store.overlapping("alice", "b1", date(2024, 1, 6), date(2024, 2, 1))] == [upload_id]
    assert store.overlapping("alice", "b1", date(2024, 2, 1), date(2024, 2, 28)) == []
    assert store.overlapping("alice", "b2", date(2024, 1, 1), date(2024, 12, 31)) == []


def test_replace_removes_the_earlier_upload_in_the_same_transaction(store):
    first = save(store)
    second = save(store, data=JAN, sha="c" * 64, replace_upload_id=first)
    assert store.get_upload("alice", first) is None and store.get_upload("alice", second) is not None


def test_delete_customer_names_removes_them_from_the_file_bytes(store, tmp_path):
    upload_id = save(store)
    assert store.delete_customer_names("alice", "b1") == 1
    assert [l.customer_name for l in store.lines("alice", upload_id)] == [None, None]
    assert all(l.customer_code is not None for l in store.lines("alice", upload_id) if l.source_row == 2)
    assert b"Jane Doe" not in (tmp_path / "sales.db").read_bytes()


def test_delete_upload_removes_rows_and_orphan_customers(store, tmp_path):
    upload_id = save(store)
    assert store.delete_upload("alice", upload_id) is True
    assert store.lines("alice", upload_id) == []
    assert b"Jane Doe" not in (tmp_path / "sales.db").read_bytes()


def test_the_upload_limit(store):
    for i in range(MAX_UPLOADS_PER_OWNER):
        save(store, sha=f"{i:064x}")
    with pytest.raises(UploadLimitReached):
        save(store, sha="f" * 64)
```

- [ ] **Step 3: Run to verify they fail**

Run: `python -m pytest tests/test_sales_store.py -q`
Expected: FAIL, `ModuleNotFoundError: No module named 'gambit.sales_store'`.

- [ ] **Step 4: Write the schema**

```sql
-- src/gambit/sales_store/schema_v1.sql
-- sales.db version 1 (M6). Owner-scoped sales uploads. Never holds emails, phones, addresses or card digits.
PRAGMA user_version = 1;

CREATE TABLE sales_uploads (
  upload_id       TEXT PRIMARY KEY,
  owner_id        TEXT NOT NULL,
  business_ref    TEXT,
  kind            TEXT NOT NULL CHECK (kind IN ('detail', 'summary')),
  layout          TEXT,
  layout_label    TEXT,
  matching_source TEXT NOT NULL CHECK (matching_source IN ('layout', 'owner', 'ai_confirmed')),
  source_sha256   TEXT NOT NULL,
  matching_json   TEXT NOT NULL,
  date_from       TEXT NOT NULL,
  date_to         TEXT NOT NULL,
  rows_read       INTEGER NOT NULL,
  rows_left_out   INTEGER NOT NULL,
  created_at      TEXT NOT NULL
);
CREATE INDEX sales_uploads_owner ON sales_uploads (owner_id, business_ref);

CREATE TABLE customers (
  customer_id   INTEGER PRIMARY KEY,
  owner_id      TEXT NOT NULL,
  business_ref  TEXT,
  code          INTEGER NOT NULL,
  display_name  TEXT,
  UNIQUE (owner_id, business_ref, code)
);
CREATE UNIQUE INDEX customers_name ON customers (owner_id, business_ref, display_name) WHERE display_name IS NOT NULL;

CREATE TABLE sales_lines (
  upload_id     TEXT NOT NULL REFERENCES sales_uploads (upload_id) ON DELETE CASCADE,
  line_no       INTEGER NOT NULL,
  source_row    INTEGER NOT NULL,
  sale_date     TEXT,
  period_start  TEXT,
  period_end    TEXT,
  amount        TEXT NOT NULL,
  gross_amount  TEXT,
  discount      TEXT,
  tax           TEXT,
  tip           TEXT,
  refund        INTEGER NOT NULL DEFAULT 0,
  quantity      TEXT,
  unit_price    TEXT,
  item          TEXT,
  item_category TEXT,
  order_id      TEXT,
  channel       TEXT,
  location      TEXT,
  customer_id   INTEGER REFERENCES customers (customer_id),
  PRIMARY KEY (upload_id, line_no)
);
CREATE INDEX sales_lines_customer ON sales_lines (customer_id);
```

- [ ] **Step 5: Implement the store**

```python
# src/gambit/sales_store/store.py
"""Owner-scoped SQLite store for sales uploads (M6, spec section 4.2). Standard library only.

Every read and write is scoped to ``owner_id``: another owner's id gives ``None``, an empty list or ``False``.
``secure_delete`` is on, so deleted names are overwritten in the file's freed pages (not a guarantee for copies in
journals, backups or the disk's remapped blocks)."""

from __future__ import annotations

import os
import secrets
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal
from pathlib import Path

from gambit.books.report import utc_now_text
from gambit.db.connection import connect, default_db_path, resolve_db_path
from gambit.sales_import.contracts import SalesKind, SalesLine

SALES_DB_PATH_ENV_VAR = "GAMBIT_SALES_DB_PATH"
SCHEMA_VERSION = 1
MAX_UPLOADS_PER_OWNER = 50
_SCHEMA = Path(__file__).with_name("schema_v1.sql").read_text(encoding="utf-8")
_LINE_FIELDS = [f.name for f in fields(SalesLine)]


class SalesStoreError(Exception):
    pass


class UploadLimitReached(SalesStoreError):
    pass


@dataclass(frozen=True, slots=True)
class SavedUpload:
    upload_id: str
    owner_id: str
    business_ref: str | None
    kind: SalesKind
    layout: str | None
    layout_label: str | None
    matching_source: str
    source_sha256: str
    matching_json: str
    date_from: date
    date_to: date
    rows_read: int
    rows_left_out: int
    created_at: str


@dataclass(frozen=True, slots=True)
class StoredLine:
    source_row: int
    amount: Decimal
    sale_date: date | None
    period_start: date | None
    period_end: date | None
    gross_amount: Decimal | None
    discount: Decimal | None
    tax: Decimal | None
    tip: Decimal | None
    refund: bool
    quantity: Decimal | None
    unit_price: Decimal | None
    item: str | None
    item_category: str | None
    order_id: str | None
    channel: str | None
    location: str | None
    customer_code: int | None
    customer_name: str | None


def _d(text: str | None) -> Decimal | None:
    return Decimal(text) if text is not None else None


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def _upload(row: sqlite3.Row) -> SavedUpload:
    return SavedUpload(row["upload_id"], row["owner_id"], row["business_ref"], SalesKind(row["kind"]), row["layout"],
                       row["layout_label"], row["matching_source"], row["source_sha256"], row["matching_json"],
                       date.fromisoformat(row["date_from"]), date.fromisoformat(row["date_to"]), row["rows_read"],
                       row["rows_left_out"], row["created_at"])


class SalesStore:
    def __init__(self, path: str | os.PathLike[str] | None = None, *, clock: Callable[[], str] = utc_now_text):
        chosen = path or os.environ.get(SALES_DB_PATH_ENV_VAR)
        self.path = resolve_db_path(chosen) if chosen else resolve_db_path(default_db_path().with_name("sales.db"))
        self._clock = clock
        with self._open() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
            if version == 0 and tables == 0:
                conn.executescript(_SCHEMA)
            elif version != SCHEMA_VERSION:
                raise SalesStoreError(f"This file is not a Solwise sales database (version {version}). It was not changed.")

    def _open(self) -> sqlite3.Connection:
        conn = connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA secure_delete = ON")
        return conn

    # NOTE for the implementer: every `with self._open() as conn:` below must also CLOSE the connection.
    # sqlite3's own context manager only commits. Wrap it: `with closing(self._open()) as conn:` and
    # `from contextlib import closing`, so Windows can delete test databases and no handle leaks.

    def _customer(self, conn, owner_id: str, business_ref: str | None, name: str) -> int:
        row = conn.execute("SELECT customer_id FROM customers WHERE owner_id = ? AND business_ref IS ? AND display_name = ?",
                           (owner_id, business_ref, name)).fetchone()
        if row:
            return row["customer_id"]
        code = conn.execute("SELECT COALESCE(MAX(code), 0) + 1 FROM customers WHERE owner_id = ? AND business_ref IS ?",
                            (owner_id, business_ref)).fetchone()[0]
        return conn.execute("INSERT INTO customers (owner_id, business_ref, code, display_name) VALUES (?, ?, ?, ?)",
                            (owner_id, business_ref, code, name)).lastrowid

    def save_upload(self, owner_id: str, business_ref: str | None, *, kind: SalesKind, layout: str | None,
                    layout_label: str | None, matching_source: str, source_sha256: str, matching_json: str,
                    rows_left_out: int, lines: Sequence[SalesLine], replace_upload_id: str | None = None) -> str:
        if not owner_id or not lines:
            raise SalesStoreError("An upload needs an owner and at least one line.")
        days = [d for l in lines for d in (l.sale_date, l.period_start, l.period_end) if d]
        upload_id = secrets.token_urlsafe(16)
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if replace_upload_id:
                self._delete(conn, owner_id, replace_upload_id)
            count = conn.execute("SELECT COUNT(*) FROM sales_uploads WHERE owner_id = ?", (owner_id,)).fetchone()[0]
            if count >= MAX_UPLOADS_PER_OWNER:
                raise UploadLimitReached(f"You have {MAX_UPLOADS_PER_OWNER} saved sales uploads. Delete one to add another.")
            conn.execute(
                "INSERT INTO sales_uploads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (upload_id, owner_id, business_ref, str(kind), layout, layout_label, matching_source, source_sha256,
                 matching_json, min(days).isoformat(), max(days).isoformat(), len(lines), rows_left_out, self._clock()))
            for number, l in enumerate(lines, 1):
                customer = self._customer(conn, owner_id, business_ref, l.customer_name) if l.customer_name else None
                conn.execute(
                    "INSERT INTO sales_lines VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (upload_id, number, l.source_row, *(d.isoformat() if d else None for d in (l.sale_date, l.period_start, l.period_end)),
                     str(l.amount), *(str(v) if v is not None else None for v in (l.gross_amount, l.discount, l.tax, l.tip)),
                     int(l.refund), *(str(v) if v is not None else None for v in (l.quantity, l.unit_price)),
                     l.item, l.item_category, l.order_id, l.channel, l.location, customer))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return upload_id

    def find_duplicate(self, owner_id, business_ref, source_sha256, kind, matching_json) -> str | None:
        with self._open() as conn:
            row = conn.execute("SELECT upload_id FROM sales_uploads WHERE owner_id = ? AND business_ref IS ? AND "
                               "source_sha256 = ? AND kind = ? AND matching_json = ?",
                               (owner_id, business_ref, source_sha256, str(kind), matching_json)).fetchone()
        return row["upload_id"] if row else None

    def overlapping(self, owner_id, business_ref, date_from: date, date_to: date) -> list[SavedUpload]:
        with self._open() as conn:
            rows = conn.execute("SELECT * FROM sales_uploads WHERE owner_id = ? AND business_ref IS ? AND "
                                "date_from <= ? AND date_to >= ? ORDER BY created_at",
                                (owner_id, business_ref, date_to.isoformat(), date_from.isoformat())).fetchall()
        return [_upload(r) for r in rows]

    def get_upload(self, owner_id: str, upload_id: str) -> SavedUpload | None:
        with self._open() as conn:
            row = conn.execute("SELECT * FROM sales_uploads WHERE owner_id = ? AND upload_id = ?",
                               (owner_id, upload_id)).fetchone()
        return _upload(row) if row else None

    def list_uploads(self, owner_id: str) -> list[SavedUpload]:
        with self._open() as conn:
            rows = conn.execute("SELECT * FROM sales_uploads WHERE owner_id = ? ORDER BY created_at DESC, upload_id",
                                (owner_id,)).fetchall()
        return [_upload(r) for r in rows]

    def lines(self, owner_id: str, upload_id: str) -> list[StoredLine]:
        with self._open() as conn:
            rows = conn.execute(
                "SELECT l.*, c.code, c.display_name FROM sales_lines l JOIN sales_uploads u USING (upload_id) "
                "LEFT JOIN customers c ON c.customer_id = l.customer_id WHERE u.owner_id = ? AND l.upload_id = ? "
                "ORDER BY l.line_no", (owner_id, upload_id)).fetchall()
        return [StoredLine(r["source_row"], Decimal(r["amount"]), _day(r["sale_date"]), _day(r["period_start"]),
                           _day(r["period_end"]), _d(r["gross_amount"]), _d(r["discount"]), _d(r["tax"]), _d(r["tip"]),
                           bool(r["refund"]), _d(r["quantity"]), _d(r["unit_price"]), r["item"], r["item_category"],
                           r["order_id"], r["channel"], r["location"], r["code"], r["display_name"]) for r in rows]

    def _delete(self, conn, owner_id: str, upload_id: str) -> bool:
        owned = conn.execute("SELECT business_ref FROM sales_uploads WHERE owner_id = ? AND upload_id = ?",
                             (owner_id, upload_id)).fetchone()
        if not owned:
            return False
        conn.execute("DELETE FROM sales_uploads WHERE upload_id = ?", (upload_id,))
        conn.execute("DELETE FROM customers WHERE owner_id = ? AND business_ref IS ? AND customer_id NOT IN "
                     "(SELECT DISTINCT customer_id FROM sales_lines WHERE customer_id IS NOT NULL)",
                     (owner_id, owned["business_ref"]))
        return True

    def delete_upload(self, owner_id: str, upload_id: str) -> bool:
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            done = self._delete(conn, owner_id, upload_id)
            conn.execute("COMMIT")
            return done
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def delete_customer_names(self, owner_id: str, business_ref: str | None) -> int:
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            changed = conn.execute("UPDATE customers SET display_name = NULL WHERE owner_id = ? AND business_ref IS ? "
                                   "AND display_name IS NOT NULL", (owner_id, business_ref)).rowcount
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        with self._open() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return changed
```

```python
# src/gambit/sales_store/__init__.py
"""Owner-scoped sales.db (M6)."""

from gambit.sales_store.store import (
    MAX_UPLOADS_PER_OWNER, SALES_DB_PATH_ENV_VAR, SalesStore, SalesStoreError, SavedUpload, StoredLine,
    UploadLimitReached,
)

__all__ = ["MAX_UPLOADS_PER_OWNER", "SALES_DB_PATH_ENV_VAR", "SalesStore", "SalesStoreError", "SavedUpload",
           "StoredLine", "UploadLimitReached"]
```

- [ ] **Step 6: Run to verify they pass**

Run: `python -m pytest tests/test_sales_store.py -q`
Expected: all pass. Check first that `gambit.db.connection.connect` does not open in autocommit-off mode that
conflicts with explicit `BEGIN IMMEDIATE`; `books_store/sqlite_repository.py` uses the same `connect` with explicit
`BEGIN IMMEDIATE`, so copy its transaction helper if `BEGIN` raises "cannot start a transaction within a transaction".
If the name is still found in the file bytes after deletion, confirm `secure_delete` is set on that same connection
and that no `-wal`/`-journal` file is left (check `tmp_path` listing).

- [ ] **Step 7: Mutation checks M2 and M4**
  - M4: delete the `PRAGMA secure_delete = ON` line. Run `test_delete_customer_names_removes_them_from_the_file_bytes`;
    it must FAIL. Restore; PASS.
  - M2 is checked in Task 11 (end to end: a contact column must never reach `sales.db`).

- [ ] **Step 8: Record** — append `Task 6: complete (...; M4 caught)`.

---

### Task 7: The sales overview

**Files:**
- Create: `src/gambit/insights/sales_overview.py`
- Test: `tests/test_sales_overview.py`

**Interfaces:**
- Consumes: `SavedUpload`, `StoredLine`.
- Produces:
  - `MAX_EVIDENCE_ROWS = 20`
  - `Figure(figure_id: str, label: str, value: Decimal | int, formula: str, source_rows: tuple[int, ...],
    rows_total: int)` — `source_rows` is at most 20; `rows_total` is the full count (shown as "20 of 312 rows").
  - `Ranked(label: str, amount: Decimal, source_rows: tuple[int, ...], rows_total: int)`
  - `Overview(totals: tuple[Figure, ...], by_month: tuple[Ranked, ...], top_items: tuple[Ranked, ...],
    top_customers: tuple[Ranked, ...], repeat_customers: Figure | None, no_customer_share: Figure | None,
    cannot_support: tuple[str, ...])`
  - `build_overview(upload: SavedUpload, lines: Sequence[StoredLine]) -> Overview`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_overview.py
"""M6 Task 7: the overview's figures, each with its formula and source rows; truncation is disclosed."""
from datetime import date
from decimal import Decimal

from gambit.insights.sales_overview import MAX_EVIDENCE_ROWS, build_overview
from gambit.sales_import import SalesKind
from gambit.sales_store import SavedUpload, StoredLine


def line(row, amount, day=None, name=None, code=None, item="Latte", refund=False, tax=None, tip=None, start=None, end=None):
    return StoredLine(row, Decimal(amount), day, start, end, None, None, Decimal(tax) if tax else None,
                      Decimal(tip) if tip else None, refund, None, None, item, None, None, None, None, code, name)


def upload(kind=SalesKind.DETAIL):
    return SavedUpload("u1", "alice", "b1", kind, "square_item_sales", "Square item sales", "layout", "a" * 64, "{}",
                       date(2024, 1, 1), date(2024, 2, 28), 5, 0, "2026-10-11T00:00:00Z")


LINES = [
    line(2, "9.00", date(2024, 1, 5), "Jane Doe", 1, tax="0.72", tip="1.00"),
    line(3, "3.25", date(2024, 1, 6), None, None, item="Muffin"),
    line(4, "4.50", date(2024, 2, 11), "Jane Doe", 1),
    line(5, "18.00", date(2024, 2, 12), "Ann Lee", 2, item="Beans"),
    line(6, "-4.50", date(2024, 2, 12), "Jane Doe", 1, refund=True),
]


def figure(overview, figure_id):
    return next(f for f in overview.totals if f.figure_id == figure_id)


def test_totals_keep_refunds_tax_and_tips_apart():
    o = build_overview(upload(), LINES)
    assert figure(o, "gross_sales").value == Decimal("34.75")
    assert figure(o, "refunds").value == Decimal("-4.50")
    assert figure(o, "net_sales").value == Decimal("30.25")
    assert figure(o, "tax").value == Decimal("0.72") and figure(o, "tips").value == Decimal("1.00")
    assert figure(o, "net_sales").source_rows == (2, 3, 4, 5, 6)


def test_by_month_top_items_and_top_customers():
    o = build_overview(upload(), LINES)
    assert [(m.label, m.amount) for m in o.by_month] == [("2024-01", Decimal("12.25")), ("2024-02", Decimal("18.00"))]
    assert o.top_items[0].label == "Beans"
    assert [(c.label, c.amount) for c in o.top_customers] == [("Ann Lee", Decimal("18.00")), ("Jane Doe", Decimal("9.00"))]


def test_repeat_customers_count_distinct_purchase_dates():
    o = build_overview(upload(), LINES)
    assert o.repeat_customers.value == 1          # Jane Doe bought on 2024-01-05 and 2024-02-11


def test_codes_are_shown_when_names_were_deleted():
    nameless = [line(2, "9.00", date(2024, 1, 5), None, 7)]
    o = build_overview(upload(), nameless)
    assert o.top_customers[0].label == "Customer 0007"


def test_a_summary_says_what_it_cannot_support():
    summary = [line(2, "135.00", None, "Jane Doe", 1, start=date(2024, 1, 1), end=date(2024, 3, 31))]
    o = build_overview(upload(SalesKind.SUMMARY), summary)
    assert o.repeat_customers is None
    assert any("retention" in text for text in o.cannot_support)


def test_evidence_is_cut_at_twenty_rows_and_says_so():
    many = [line(i, "1.00", date(2024, 1, 1)) for i in range(2, 2 + 30)]
    net = figure(build_overview(upload(), many), "net_sales")
    assert len(net.source_rows) == MAX_EVIDENCE_ROWS and net.rows_total == 30
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_overview.py -q`
Expected: FAIL, `ModuleNotFoundError`.

- [ ] **Step 3: Implement**

```python
# src/gambit/insights/sales_overview.py
"""The sales overview (M6, spec section 6): fixed calculations over one saved upload. Every figure carries its formula
and its source rows (at most 20, with the full count, so a cut-short list is never presented as complete)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from gambit.sales_import.contracts import SalesKind
from gambit.sales_store.store import SavedUpload, StoredLine

MAX_EVIDENCE_ROWS = 20
TOP = 10
ZERO = Decimal("0")


@dataclass(frozen=True, slots=True)
class Figure:
    figure_id: str
    label: str
    value: Decimal | int
    formula: str
    source_rows: tuple[int, ...]
    rows_total: int


@dataclass(frozen=True, slots=True)
class Ranked:
    label: str
    amount: Decimal
    source_rows: tuple[int, ...]
    rows_total: int


@dataclass(frozen=True, slots=True)
class Overview:
    totals: tuple[Figure, ...]
    by_month: tuple[Ranked, ...]
    top_items: tuple[Ranked, ...]
    top_customers: tuple[Ranked, ...]
    repeat_customers: Figure | None
    no_customer_share: Figure | None
    cannot_support: tuple[str, ...]


def _rows(lines: Sequence[StoredLine]) -> tuple[tuple[int, ...], int]:
    rows = [l.source_row for l in lines]
    return tuple(rows[:MAX_EVIDENCE_ROWS]), len(rows)


def _figure(figure_id, label, value, formula, lines) -> Figure:
    shown, total = _rows(lines)
    return Figure(figure_id, label, value, formula, shown, total)


def _customer(l: StoredLine) -> str | None:
    if l.customer_name:
        return l.customer_name
    return f"Customer {l.customer_code:04d}" if l.customer_code is not None else None


def _ranked(groups: dict[str, list[StoredLine]], limit: int | None, by_label: bool = False) -> tuple[Ranked, ...]:
    items = [(label, sum((l.amount for l in group), ZERO), group) for label, group in groups.items()]
    items.sort(key=(lambda t: t[0]) if by_label else (lambda t: (-t[1], t[0])))
    out = []
    for label, amount, group in items[:limit] if limit else items:
        shown, total = _rows(group)
        out.append(Ranked(label, amount, shown, total))
    return tuple(out)


def build_overview(upload: SavedUpload, lines: Sequence[StoredLine]) -> Overview:
    sales = [l for l in lines if not l.refund]
    refunds = [l for l in lines if l.refund]
    taxed = [l for l in lines if l.tax is not None]
    tipped = [l for l in lines if l.tip is not None]
    totals = [
        _figure("gross_sales", "Sales before refunds", sum((l.amount for l in sales), ZERO),
                "sum of amount on rows that are not refunds", sales),
        _figure("refunds", "Refunds", sum((l.amount for l in refunds), ZERO), "sum of amount on refund rows", refunds),
        _figure("net_sales", "Net sales", sum((l.amount for l in lines), ZERO),
                "sales before refunds + refunds (tax and tips not included)", lines),
    ]
    if taxed:
        totals.append(_figure("tax", "Sales tax (kept separate)", sum((l.tax for l in taxed), ZERO), "sum of tax", taxed))
    if tipped:
        totals.append(_figure("tips", "Tips (kept separate)", sum((l.tip for l in tipped), ZERO), "sum of tips", tipped))

    months: dict[str, list[StoredLine]] = defaultdict(list)
    for l in lines:
        key = l.sale_date.strftime("%Y-%m") if l.sale_date else (
            f"{l.period_start.isoformat()} to {l.period_end.isoformat()}" if l.period_start and l.period_end else None)
        if key:
            months[key].append(l)
    items: dict[str, list[StoredLine]] = defaultdict(list)
    customers: dict[str, list[StoredLine]] = defaultdict(list)
    for l in lines:
        if l.item:
            items[l.item].append(l)
        if (name := _customer(l)) is not None:
            customers[name].append(l)

    repeat = None
    cannot: list[str] = []
    if upload.kind is SalesKind.DETAIL and customers:
        repeaters = [group for group in customers.values() if len({l.sale_date for l in group if l.sale_date}) > 1]
        repeat = _figure("repeat_customers", "Customers who bought on more than one day", len(repeaters),
                         "count of customers with purchases on 2 or more different dates",
                         [l for group in repeaters for l in group])
    elif upload.kind is SalesKind.SUMMARY:
        cannot.append("This is a summary report (one row per period), so it cannot show retention or monthly demand. "
                      "A detail export (one row per sale) can.")
    elif not customers:
        cannot.append("This file has no customer names or codes, so it cannot show retention.")

    no_customer = [l for l in lines if _customer(l) is None]
    share = None
    net = sum((l.amount for l in lines), ZERO)
    if lines and net:
        share = _figure("no_customer_share", "Share of net sales with no customer",
                        (sum((l.amount for l in no_customer), ZERO) / net * 100).quantize(Decimal("0.1")),
                        "net sales on rows with no customer / net sales x 100", no_customer)
    return Overview(tuple(totals), _ranked(months, None, by_label=True), _ranked(items, TOP), _ranked(customers, TOP),
                    repeat, share, tuple(cannot))
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_sales_overview.py -q`
Expected: all pass. (Jane Doe's top-customer amount is `9.00 + 4.50 - 4.50 = 9.00`.)

- [ ] **Step 5: Record** — append `Task 7: complete (...)`.

---

### Task 8: The AI column suggestion (pure + ledger)

**Files:**
- Create: `src/gambit/sales_import/ai_suggest.py`
- Test: `tests/test_sales_ai_suggest.py`

**Interfaces:**
- Consumes: `profile(grid)`; `gambit.insights.ledger.AiLedger`, `BudgetExceeded`, `Pricing`, `Limits`;
  `gambit.research.groq.GroqError`, `MODEL_ID`; a provider with
  `generate_json(system: str, prompt: str, *, schema: dict, schema_name: str, max_completion_tokens: int) -> str` and
  attribute `usage: dict | None` (the existing `GroqClient` shape).
- Produces:
  - `PURPOSE = "sales_column_suggestion"`, `MAX_INPUT_TOKENS = 12_000`, `MAX_OUTPUT_TOKENS = 3_000`
  - `Suggestion(header_row: int | None, skip_rows: frozenset[int], columns: Mapping[int, Field],
    date_order: str | None, unsure: bool)`
  - `Outcome(state: str, suggestion: Suggestion | None, message: str)`; states exactly:
    `unavailable`, `limit`, `rejected`, `no_reply`, `unsure`, `suggested`, `too_large`
  - `request_body(grid_profile: dict) -> str` (the exact prompt, for "See exactly what will be sent")
  - `suggest(grid_profile: dict | None, *, owner_id: str, client: Any | None, ledger: AiLedger, pricing: Pricing,
    limits: Limits) -> Outcome`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_ai_suggest.py
"""M6 Task 8: one metered request per call, a strict reply, and a safe outcome for every failure (spec section 5)."""
import json
import sqlite3
from pathlib import Path

import pytest

from gambit.insights.ledger import AiLedger, Limits, Pricing
from gambit.research.groq import GroqError
from gambit.sales_import import Field
from gambit.sales_import.ai_suggest import PURPOSE, request_body, suggest
from gambit.sales_import.column_profile import profile
from gambit.sales_import.reader import read_sales_grid

FIX = Path(__file__).parent / "fixtures" / "sales"
PROFILE = profile(read_sales_grid((FIX / "generic_detail.csv").read_bytes()))
PRICING = Pricing(75_000, 300_000)
LIMITS = Limits(user_daily_micro=100_000, user_total_micro=1_000_000, user_credits=20, app_daily_micro=2_000_000,
                app_monthly_micro=20_000_000)
GOOD = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False,
                   "columns": [{"index": 0, "field": "sale_date"}, {"index": 4, "field": "amount"},
                               {"index": 5, "field": "customer_name"}, {"index": 6, "field": "email"},
                               {"index": 99, "field": "item"}]})


class Fake:
    def __init__(self, reply=GOOD, error=None, usage=None):
        self.reply, self.error, self.usage, self.calls = reply, error, usage, []

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.calls.append(prompt)
        if self.error:
            raise self.error
        self.usage = self.usage or {"prompt_tokens": 1200, "completion_tokens": 200}
        return self.reply


@pytest.fixture
def ledger(tmp_path):
    return AiLedger(str(tmp_path / "ai.db"))


def rows(ledger):
    conn = sqlite3.connect(ledger.path)
    conn.row_factory = sqlite3.Row
    return [dict(r) for r in conn.execute("SELECT * FROM ai_usage")]


def run(ledger, client, p=PROFILE, owner="alice", limits=LIMITS):
    return suggest(p, owner_id=owner, client=client, ledger=ledger, pricing=PRICING, limits=limits)


def test_a_good_reply_becomes_a_suggestion_without_contact_or_out_of_range_columns(ledger):
    fake = Fake()
    outcome = run(ledger, fake)
    assert outcome.state == "suggested"
    assert dict(outcome.suggestion.columns) == {0: Field.SALE_DATE, 4: Field.AMOUNT, 5: Field.CUSTOMER_NAME}
    assert len(fake.calls) == 1
    [row] = rows(ledger)
    assert row["purpose"] == PURPOSE and row["status"] == "settled"


def test_the_request_is_exactly_the_profile(ledger):
    fake = Fake()
    run(ledger, fake)
    assert fake.calls[0] == request_body(PROFILE)
    assert "Jane Doe" not in fake.calls[0]


def test_no_client_is_unavailable_and_records_nothing(ledger):
    assert run(ledger, None).state == "unavailable" and rows(ledger) == []


def test_no_profile_is_too_large_and_records_nothing(ledger):
    assert run(ledger, Fake(), p=None).state == "too_large" and rows(ledger) == []


def test_a_limit_stops_the_call_and_records_nothing(ledger):
    tiny = Limits(user_daily_micro=1, user_total_micro=1, user_credits=20, app_daily_micro=1, app_monthly_micro=1)
    fake = Fake()
    assert run(ledger, fake, limits=tiny).state == "limit" and fake.calls == [] and rows(ledger) == []


@pytest.mark.parametrize("code, state, charged", [
    ("request_failed", "rejected", False), ("timeout", "no_reply", True), ("network", "no_reply", True),
    ("malformed", "no_reply", True),
])
def test_provider_failures(ledger, code, state, charged):
    outcome = run(ledger, Fake(error=GroqError(code, "x")))
    assert outcome.state == state and outcome.suggestion is None
    [row] = rows(ledger)
    assert (row["cost_micro"] > 0) is charged


def test_an_unparseable_reply_keeps_the_reserved_cost(ledger):
    outcome = run(ledger, Fake(reply="not json"))
    assert outcome.state == "no_reply"


def test_unsure_reply(ledger):
    reply = json.dumps({"header_row": None, "skip_rows": [], "date_order": "unknown", "unsure": True, "columns": []})
    assert run(ledger, Fake(reply=reply)).state == "unsure"
```

Before running: open `src/gambit/insights/ledger.py` and confirm the table name and the column names used above
(`ai_usage`, `purpose`, `status`, `cost_micro`). If they differ, change **the test's** column names to the real ones;
do not change the ledger.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_ai_suggest.py -q`
Expected: FAIL, `ModuleNotFoundError`.

- [ ] **Step 3: Implement**

```python
# src/gambit/sales_import/ai_suggest.py
"""AI column suggestion (spec section 5). One metered request per call, no retry. The prompt is built only from
``column_profile.profile`` output, so no text cell of the file is ever sent. The reply is only a suggestion: the
reader's checks run on it and the owner confirms it."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from gambit.insights.ledger import AiLedger, BudgetExceeded, Limits, Pricing
from gambit.research.groq import MODEL_ID, GroqError
from gambit.sales_import.contracts import Field

PURPOSE = "sales_column_suggestion"
MAX_INPUT_TOKENS = 12_000
MAX_OUTPUT_TOKENS = 3_000
_UNKNOWN_COST = frozenset({"timeout", "network", "malformed", "truncated"})

SYSTEM = (
    "You help read a business's sales export. You see only its shape: one heading row, the type of each cell in some "
    "rows, sample dates and numbers, and statistics for text columns. Say which row holds the headings, which rows "
    "to skip (titles, footers, totals), which column is which field, and the date order. Use only the field names "
    "given. If you cannot tell, set unsure to true. Never invent a column."
)
FIELDS = [f.value for f in Field]


def _schema() -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False,
            "required": ["header_row", "skip_rows", "columns", "date_order", "unsure"],
            "properties": {
                "header_row": {"type": ["integer", "null"]},
                "skip_rows": {"type": "array", "items": {"type": "integer"}},
                "columns": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["index", "field"],
                    "properties": {"index": {"type": "integer"}, "field": {"type": "string"}}}},
                "date_order": {"type": "string", "enum": ["MDY", "DMY", "YMD", "unknown"]},
                "unsure": {"type": "boolean"}}}


@dataclass(frozen=True, slots=True)
class Suggestion:
    header_row: int | None
    skip_rows: frozenset[int]
    columns: Mapping[int, Field]
    date_order: str | None
    unsure: bool


@dataclass(frozen=True, slots=True)
class Outcome:
    state: str
    suggestion: Suggestion | None
    message: str


MESSAGES = {
    "unavailable": "AI suggestions are not available.",
    "too_large": "This file is too wide to describe to AI safely. Match the columns yourself.",
    "limit": "You've reached today's AI limit. Match the columns yourself.",
    "rejected": "The AI service refused the request. Match the columns yourself.",
    "no_reply": "The AI suggestion didn't arrive. Match the columns yourself.",
    "unsure": "AI couldn't work this file out either. Match the columns yourself.",
    "suggested": "AI suggested how to read this file. Check each column below, then confirm.",
}


def request_body(grid_profile: dict) -> str:
    return json.dumps({"fields": FIELDS, "file": grid_profile}, sort_keys=True, separators=(",", ":"))


def _parse(raw: str, width: int) -> Suggestion | None:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    columns: dict[int, Field] = {}
    for entry in data.get("columns") or []:
        if not isinstance(entry, dict):
            continue
        index, name = entry.get("index"), entry.get("field")
        if isinstance(index, int) and 0 <= index < width and name in FIELDS and index not in columns:
            columns[index] = Field(name)
    header = data.get("header_row")
    order = data.get("date_order")
    return Suggestion(header if isinstance(header, int) and header > 0 else None,
                      frozenset(r for r in data.get("skip_rows") or [] if isinstance(r, int) and r > 0),
                      MappingProxyType(columns), order if order in ("MDY", "DMY") else None,
                      bool(data.get("unsure")))


def suggest(grid_profile: dict | None, *, owner_id: str, client: Any | None, ledger: AiLedger, pricing: Pricing,
            limits: Limits) -> Outcome:
    if client is None:
        return Outcome("unavailable", None, MESSAGES["unavailable"])
    if grid_profile is None:
        return Outcome("too_large", None, MESSAGES["too_large"])
    prompt = request_body(grid_profile)
    estimated_input = (len(SYSTEM) + len(prompt)) // 3 + 300
    if estimated_input > MAX_INPUT_TOKENS:
        return Outcome("too_large", None, MESSAGES["too_large"])
    worst = pricing.cost_micro(estimated_input, MAX_OUTPUT_TOKENS)
    try:
        reservation = ledger.reserve(owner_id, provider="groq", model=MODEL_ID, purpose=PURPOSE,
                                     max_cost_micro=worst, limits=limits, credits=0)
    except BudgetExceeded:
        return Outcome("limit", None, MESSAGES["limit"])
    try:
        raw = client.generate_json(SYSTEM, prompt, schema=_schema(), schema_name="sales_columns",
                                   max_completion_tokens=MAX_OUTPUT_TOKENS)
    except GroqError as error:
        charge = worst if error.code in _UNKNOWN_COST else 0
        ledger.fail(reservation, error_code=error.code, charge_micro=charge)
        return Outcome("rejected" if charge == 0 else "no_reply", None,
                       MESSAGES["rejected" if charge == 0 else "no_reply"])
    except Exception:
        ledger.fail(reservation, error_code="interrupted", charge_micro=worst)
        return Outcome("no_reply", None, MESSAGES["no_reply"])
    usage = getattr(client, "usage", None)
    parsed = _parse(raw, int(grid_profile["columns"]))
    if parsed is None:
        ledger.fail(reservation, error_code="malformed", charge_micro=worst)
        return Outcome("no_reply", None, MESSAGES["no_reply"])
    if isinstance(usage, dict) and isinstance(usage.get("prompt_tokens"), int) and isinstance(usage.get("completion_tokens"), int):
        ledger.settle(reservation, input_tokens=usage["prompt_tokens"], output_tokens=usage["completion_tokens"],
                      tokens_reported=True, cost_micro=pricing.cost_micro(usage["prompt_tokens"], usage["completion_tokens"]))
    else:
        ledger.settle(reservation, input_tokens=estimated_input, output_tokens=MAX_OUTPUT_TOKENS, tokens_reported=False,
                      cost_micro=worst)
    if parsed.unsure or not parsed.columns:
        return Outcome("unsure", None, MESSAGES["unsure"])
    return Outcome("suggested", parsed, MESSAGES["suggested"])
```

Contact fields cannot be suggested because they are not in `Field`; `"email"` is dropped by `name in FIELDS`.

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_sales_ai_suggest.py -q`
Expected: all pass. If `GroqError("request_failed", ...)` is the wrong code for a rejected request in
`research/groq.py` `_classify`, use the code `_classify` returns for HTTP 400/401/403 in the parametrize row.

- [ ] **Step 5: Record** — append `Task 8: complete (...)`.

---

### Task 9: Web — upload any file, file kind, sales check page, manual matching

**Files:**
- Modify: `src/gambit/web/financials.py` (limits; upload reads up to 20 MB)
- Modify: `src/gambit/web/held_uploads.py` (sales fields, `MAX_HELD_BYTES`, `update_sales`)
- Modify: `src/gambit/web/check_view.py` (sales branch)
- Create: `src/gambit/web/sales_routes.py`, `src/gambit/web/templates/check_sales.html`
- Modify: `src/gambit/web/app.py` (`sales_db_path`, lazy `SalesStore`, register routes, `PRIVATE_ENDPOINTS`)
- Test: `tests/test_sales_upload_web.py`

**Read first:** the finished M5.2 `held_uploads.py`, `check_view.py`, `check.html`, the M5.2 upload and check routes
in `financials.py`, and `tests/test_upload_check_web.py` (its `FinEnv`, `upload`, `check_path`, `post` helpers).
Use the same helpers here.

**Interfaces:**
- Consumes: Tasks 1–6.
- Produces:
  - `financials.SALES_UPLOAD_LIMIT = 20 * 1024 * 1024`; `financials.REQUEST_LIMIT = SALES_UPLOAD_LIMIT + 64 * 1024`
  - `held_uploads.MAX_HELD_BYTES = 200 * 1024 * 1024`; `HeldUpload` gains `kind: str | None = None`
    (`"pl"`, `"detail"`, `"summary"`), `sales_options: SalesOptions | None = None`,
    `ai_suggestion: Suggestion | None = None`; `HeldUploads.update_sales(owner_id, upload_id, *, kind=_KEEP,
    sales_options=_KEEP, ai_suggestion=_KEEP) -> HeldUpload | None`; `HeldUploadsFull` also raised when the new
    file would take the total held bytes over `MAX_HELD_BYTES` (replacing one's own file exempt).
  - `sales_routes.detect_kind(data: bytes) -> str | None` (`"pl"` if `books_import.import_statement` recognises a
    layout; `"sales"` if `layouts.recognise` does; `None` if neither or both)
  - `sales_routes.register_sales_routes(app, *, auth_on, disabled_page, ensure_csrf, check_csrf,
    require_same_origin, sales_store: Callable[[], SalesStore], held: Callable[[], HeldUploads],
    ledger, client_factory, environ, pricing, limits, show_error, today: Callable[[], date])`
  - Endpoints: `sales_kind` (POST `/financials/check/<upload_id>/kind`), `sales_columns`
    (POST `/financials/check/<upload_id>/columns`)

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_upload_web.py
"""M6 Task 9: a sales file goes through the M5.2 upload and check page; the owner can match columns by hand."""
import io
import re
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text
from test_upload_check_web import Clock, check_path, post, upload

from gambit.web.held_uploads import HeldUploads

FIX = Path(__file__).parent / "fixtures" / "sales"
SQUARE = (FIX / "square_item_sales.csv").read_bytes()
GENERIC = (FIX / "generic_detail.csv").read_bytes()


@pytest.fixture
def env(tmp_path):
    env = FinEnv(tmp_path)
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    return env


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def test_a_known_sales_export_is_named_on_the_check_page(env, alice):
    page = text(alice.get(check_path(upload(env, alice, SQUARE, name="items.csv"))))
    assert "This looks like a Square item sales export" in page
    pan_row = page.split("PAN Suffix", 1)[1].split("</tr>", 1)[0]
    assert "Dropped: contact details are never stored" in pan_row and "<select" not in pan_row


def test_a_file_over_twenty_megabytes_is_refused_and_nothing_is_held(env, alice):
    response = upload(env, alice, SQUARE + b"x" * (20 * 1024 * 1024), name="huge.csv")
    assert response.status_code in (400, 413)
    assert len(env.app.extensions["gambit"].held_uploads) == 0


def test_a_twelve_megabyte_sales_file_is_accepted(env, alice):
    row = SQUARE.splitlines()[1] + b"\n"
    big = SQUARE + row * (12 * 1024 * 1024 // len(row))
    response = upload(env, alice, big, name="big.csv")
    assert response.status_code == 302, response.status_code


def test_a_pl_over_five_megabytes_is_still_refused(env, alice):
    pl = (Path(__file__).parent / "fixtures" / "books_import" / "accounting_export_single.csv").read_bytes()
    padded = pl + b"\n" * (6 * 1024 * 1024)
    response = upload(env, alice, padded, name="pl.csv")
    assert response.status_code in (400, 413) or "larger than 5 MB" in text(response)


def test_an_unknown_file_offers_both_ways_to_match(env, alice):
    page = text(alice.get(check_path(upload(env, alice, GENERIC, name="mine.csv"))))
    assert "Match the columns myself" in page and "Ask AI to suggest" in page


def test_matching_by_hand_makes_the_file_ready(env, alice):
    path = check_path(upload(env, alice, GENERIC, name="mine.csv"))
    post(env, alice, path + "/kind", {"kind": "detail"})
    form = {"header_row": "1", "col_0": "sale_date", "col_1": "item", "col_2": "quantity", "col_3": "unit_price",
            "col_4": "amount", "col_5": "customer_name", "col_6": "email"}
    response = post(env, alice, path + "/columns", form)
    assert response.status_code == 303
    page = text(alice.get(path))
    assert "Looks right, analyse" in page and "Buyer Email" in page
    assert "jane@example.test" not in page.split("How each column was read", 1)[1].split("</table>", 1)[0]


def test_another_owner_gets_not_found_on_every_sales_check_route(env, alice):
    path = check_path(upload(env, alice, GENERIC, name="mine.csv"))
    bob = env.signed_in("bob@test.co")
    for suffix in ("/kind", "/columns"):
        assert post(env, bob, path + suffix, {"kind": "detail"}).status_code == 404


@pytest.mark.parametrize("suffix", ["/kind", "/columns"])
def test_sales_check_actions_need_csrf(env, alice, suffix):
    path = check_path(upload(env, alice, GENERIC, name="mine.csv"))
    assert post(env, alice, path + suffix, {"kind": "detail"}, csrf=False).status_code in (400, 403)


def test_held_bytes_cap_refuses_and_holds_nothing(env, alice, monkeypatch):
    monkeypatch.setattr("gambit.web.held_uploads.MAX_HELD_BYTES", len(GENERIC) + 10)
    check_path(upload(env, alice, GENERIC, name="a.csv"))
    bob = env.signed_in("bob@test.co")
    response = upload(env, bob, GENERIC, name="b.csv")
    assert response.status_code != 302 and "try again in a few minutes" in text(response)
    assert len(env.app.extensions["gambit"].held_uploads) == 1
```

Adapt helper names to the finished M5.2 tests (for example if `upload()` posts to a different path); keep every
assertion's meaning.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_upload_web.py -q`
Expected: FAIL (no sales branch; 413 for the 12 MB file).

- [ ] **Step 3: Raise the request limit and the upload read**

In `src/gambit/web/financials.py` next to `UPLOAD_LIMIT`:

```python
SALES_UPLOAD_LIMIT = 20 * 1024 * 1024  # M6: sales detail exports are larger than a P&L
REQUEST_LIMIT = SALES_UPLOAD_LIMIT + 64 * 1024  # the file plus the form fields
```

(Replace the existing `REQUEST_LIMIT` definition; keep `UPLOAD_LIMIT` at 5 MB for P&L.) In the M5.2 upload route,
read `upload.stream.read(SALES_UPLOAD_LIMIT + 1)`; run `check_upload` with the larger limit for the type and size
checks (add a `limit: int = UPLOAD_LIMIT` keyword to `check_upload` and pass `SALES_UPLOAD_LIMIT`); then call
`sales_routes.detect_kind(data)`. If the kind is `"pl"` (or `None`) and `len(data) > UPLOAD_LIMIT`, return the
existing "larger than 5 MB" problem. Hold the file with `kind="pl"` or `kind=None` (sales kind is chosen on the check
page: `detail`/`summary` from the recognised layout).

- [ ] **Step 4: Extend `held_uploads.py`**

Add the three fields to `HeldUpload` (frozen dataclass defaults as in Interfaces), `MAX_HELD_BYTES`, the bytes cap in
`hold()` (after replacement, before the count cap):

```python
            held_bytes = sum(len(r.data) for r in self._records.values())
            if held_bytes + len(data) > MAX_HELD_BYTES:
                raise HeldUploadsFull()
```

(Use the store's actual record dict name.) Read `MAX_HELD_BYTES` through the module at call time
(`import gambit.web.held_uploads as _self` is not needed: refer to the module global inside the method) so the test's
`monkeypatch.setattr` takes effect. Add `update_sales` using `dataclasses.replace` under the lock, owner-checked and
expiry-checked like `update`. In the M5.2 upload route, the `HeldUploadsFull` message must read
"Solwise is busy, try again in a few minutes." Keep M5.2's existing tests green.

- [ ] **Step 5: Sales check view and routes**

`check_view.py`: add `build_sales_check(record: HeldUpload, result: SalesImportResult, *, ai_available: bool,
held_until: str) -> dict` returning: `title`, `layout_sentence` ("This looks like a {label} export." or "Solwise
did not recognise this layout."), `columns` (one entry per column: index, heading, chosen field value or `""`,
`is_contact`, `options` = `FIELD_LABELS` pairs plus `("", "Not used")`; contact columns get no options and the note
"Contact details are dropped and never stored"), `preview` (first 10 data rows, owner-only display, contact columns
shown as "dropped"), `counts`, `problems`, `questions`, `checks`, `hard_to_read` (plain sentences:
`layout_not_recognised` "Solwise did not recognise this file's layout.", `no_date` "Solwise could not find the date
of each sale.", `no_amount` "Solwise could not find the amount of each sale.", `many_unreadable_rows` "More than 1 row
in 20 could not be read."), `can_analyse` (`result.status is READY`), `ai_available`, `ai_suggestion` (when set:
per column field plus check results).

`sales_routes.py`: implement `detect_kind`, `_options(record, today)` (the held `sales_options` with `today`),
`_result(record, today)` (`import_sales(record.data, options)`), and the two POST routes:

```python
    @app.post("/financials/check/<upload_id>/kind", endpoint="sales_kind")
    def sales_kind(upload_id: str):
        record = owned(upload_id)          # auth_on, same origin, CSRF, id shape, held().get(user, id) else 404
        kind = request.form.get("kind", "")
        if kind not in ("pl", "detail", "summary"):
            abort(400)
        options = record.sales_options or SalesOptions()
        if kind != "pl":
            options = replace(options, kind=SalesKind(kind))
        held().update_sales(g.user.id, upload_id, kind=kind, sales_options=options)
        return redirect(url_for("financials_check", upload_id=upload_id), 303)

    @app.post("/financials/check/<upload_id>/columns", endpoint="sales_columns")
    def sales_columns(upload_id: str):
        record = owned(upload_id)
        width = read_sales_grid(record.data).width
        columns: dict[int, Field] = {}
        for index in range(width):
            value = request.form.get(f"col_{index}", "")
            if value in {f.value for f in Field}:
                columns[index] = Field(value)
            elif value not in ("", "email", "phone"):
                abort(400)
        header = request.form.get("header_row", "")
        if not header.isdigit() or not 1 <= int(header) <= 30:
            abort(400)
        options = replace(record.sales_options or SalesOptions(), header_row=int(header),
                          columns=MappingProxyType(columns))
        held().update_sales(g.user.id, upload_id, sales_options=options)
        return redirect(url_for("financials_check", upload_id=upload_id), 303)
```

The M5.2 GET check route (`financials_check`) renders `check_sales.html` with `build_sales_check(...)` when the held
record's kind is not `"pl"` and `detect_kind` did not say `"pl"`. Answers to sales questions (`kind`, `date_order`,
`two_digit_years`, `placeholders`, `negatives`, `period`) go through M5.2's `/answers` route: add a sales branch that
validates each answer against `result.questions` on the page (a question id not on the page is a 400, the M4 rule)
and stores it in `sales_options` via `update_sales`.

`check_sales.html`: extends M5.2's check layout; sections in order: layout sentence and kind selector; "How each
column was read" (a table: heading, a `<select name="col_N">` per non-contact column, contact rows saying "Dropped:
contact details are never stored"); the header-row number input; totals; problems; questions (forms posting to
`/answers`); checks; the hard-to-read panel with the two buttons ("Match the columns myself" scrolls to the table;
"Ask AI to suggest" is Task 10's form — render it now as a disabled button with the text, Task 10 enables it);
"Looks right, analyse" (enabled only when `can_analyse`); Cancel (M5.2). Privacy notice under the heading:
"Customer names stay in your account only and you can delete them. Emails, phone numbers, addresses and card digits
are dropped when you upload. No names or other text from your file are sent to AI."

`app.py`: add `sales_db_path: str | None = None` to `create_app`; a lazy `sales_store()` like `books_service()`;
call `sales_routes.register_sales_routes(...)` after `financials.register_financial_routes(...)`; add
`"sales_kind"`, `"sales_columns"` to `PRIVATE_ENDPOINTS`; pass `today=lambda: date.today()`.

- [ ] **Step 6: Run to verify they pass, then the M5.2 suite**

Run: `python -m pytest tests/test_sales_upload_web.py tests/test_upload_check_web.py tests/test_held_uploads.py -q`
Expected: all pass.

- [ ] **Step 7: Record** — append `Task 9: complete (...)`.

---

### Task 10: Web — "Ask AI to suggest"

**Files:**
- Modify: `src/gambit/web/sales_routes.py`, `src/gambit/web/templates/check_sales.html`,
  `src/gambit/web/check_view.py`, `src/gambit/web/app.py` (`PRIVATE_ENDPOINTS` += `"sales_ai_suggest"`)
- Modify: `tests/test_paid_endpoints_closed.py` (the new POST route is gated)
- Test: `tests/test_sales_ai_web.py`

**Interfaces:**
- Consumes: Task 8 `suggest`, `request_body`, `Outcome`; Task 5 `profile`; `groq.api_key_from`.
- Produces: endpoint `sales_ai_suggest` (POST `/financials/check/<upload_id>/ai-suggest`); the check page's
  "See exactly what will be sent" `<details>` block containing `request_body(profile(grid))` HTML-escaped.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_ai_web.py
"""M6 Task 10: the AI suggestion runs only on a click, sends only the profile, and never applies itself."""
import json
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text
from test_upload_check_web import Clock, check_path, post, upload

from gambit.web.held_uploads import HeldUploads

FIX = Path(__file__).parent / "fixtures" / "sales"
GENERIC = (FIX / "generic_detail.csv").read_bytes()
REPLY = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False,
                    "columns": [{"index": 0, "field": "sale_date"}, {"index": 4, "field": "amount"}]})


class FakeClient:
    instances: list["FakeClient"] = []

    def __init__(self, api_key):
        self.prompts, self.usage = [], None
        FakeClient.instances.append(self)

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.prompts.append(prompt)
        self.usage = {"prompt_tokens": 900, "completion_tokens": 100}
        return REPLY


@pytest.fixture
def env(tmp_path):
    FakeClient.instances = []
    env = FinEnv(tmp_path, client_factory=FakeClient, environ={"GROQ_API_KEY": "test-key"})
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    return env


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def calls():
    return sum(len(c.prompts) for c in FakeClient.instances)


def test_viewing_and_refreshing_the_check_page_never_calls_ai(env, alice):
    path = check_path(upload(env, alice, GENERIC, name="mine.csv"))
    alice.get(path), alice.get(path)
    assert calls() == 0
    page = text(alice.get(path))
    assert "See exactly what will be sent" in page and "Jane Doe" not in page.split("See exactly what will be sent", 1)[1].split("</details>", 1)[0]


def test_one_click_one_call_and_the_suggestion_is_prefilled_not_applied(env, alice):
    path = check_path(upload(env, alice, GENERIC, name="mine.csv"))
    response = post(env, alice, path + "/ai-suggest")
    assert response.status_code == 303 and calls() == 1
    page = text(alice.get(path))
    assert "AI suggested how to read this file" in page
    assert "Suggested by AI" in page
    assert "Looks right, analyse" in page and 'disabled' in page.split("Looks right, analyse", 1)[0][-200:]
    assert "Jane Doe" not in FakeClient.instances[0].prompts[0]


def test_no_key_hides_the_button(env, alice, tmp_path):
    env2 = FinEnv(tmp_path / "nokey", client_factory=FakeClient, environ={})
    env2.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    bob = env2.signed_in("bob@test.co")
    page = text(bob.get(check_path(upload(env2, bob, GENERIC, name="mine.csv"))))
    assert "AI suggestions are not available" in page and "Ask AI to suggest" not in page


def test_another_owner_cannot_trigger_a_suggestion(env, alice):
    path = check_path(upload(env, alice, GENERIC, name="mine.csv"))
    bob = env.signed_in("bob@test.co")
    assert post(env, bob, path + "/ai-suggest").status_code == 404 and calls() == 0


def test_csrf_is_required(env, alice):
    path = check_path(upload(env, alice, GENERIC, name="mine.csv"))
    assert post(env, alice, path + "/ai-suggest", csrf=False).status_code in (400, 403) and calls() == 0
```

Check `FinEnv`'s real constructor for how it injects `client_factory` and `environ`; adapt the fixture calls only.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_ai_web.py -q`
Expected: FAIL (404 for `/ai-suggest`; no "See exactly what will be sent").

- [ ] **Step 3: Implement the route and the page parts**

```python
    @app.post("/financials/check/<upload_id>/ai-suggest", endpoint="sales_ai_suggest")
    def sales_ai_suggest(upload_id: str):
        record = owned(upload_id)
        key = groq.api_key_from(environ())
        client = client_factory()(key) if key else None
        outcome = suggest(profile(read_sales_grid(record.data)), owner_id=g.user.id, client=client, ledger=ledger(),
                          pricing=pricing, limits=limits)
        held().update_sales(g.user.id, upload_id, ai_suggestion=outcome.suggestion)
        set_check_notice(upload_id, outcome.message)   # M5.2's per-check notice; one line, no file content
        return redirect(url_for("financials_check", upload_id=upload_id), 303)
```

In `build_sales_check`, when `record.ai_suggestion` is set and the owner has not submitted columns since, pre-select
each `<select>` from the suggestion, label those rows "Suggested by AI", and compute the checks by running
`import_sales` with `replace(options, columns=suggestion.columns, header_row=suggestion.header_row,
skip_rows=suggestion.skip_rows, date_order=options.date_order or suggestion.date_order)`; show each check passed or
failed. `can_analyse` stays False until the owner submits the table (Task 9 `/columns`), which records
`matching_source="ai_confirmed"` in the held options (add `matching_source: str = "layout"` to the held record's
sales state and set it to `"ai_confirmed"` when the submitted columns equal the suggestion's, else `"owner"`).

The "Ask AI to suggest" form (enabled when `ai_available` and the file is hard to read) shows, above the button:
"Solwise will send the column headings, the shape of each row, and sample numbers and dates. No names or other
text from your file. Most this can cost: about $0.002." and a `<details><summary>See exactly what will be
sent</summary><pre>{{ ai_request }}</pre></details>` where `ai_request = request_body(profile(grid))` or
"This file is too wide to describe to AI safely." when the profile is `None`.

Add `"sales_ai_suggest"` to `PRIVATE_ENDPOINTS` and to the gated POST list in `tests/test_paid_endpoints_closed.py`.

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_sales_ai_web.py tests/test_paid_endpoints_closed.py -q`
Expected: all pass.

- [ ] **Step 5: Mutation check M3** — in `build_sales_check`, set `can_analyse = True` whenever an AI suggestion
  exists. Run `test_one_click_one_call_and_the_suggestion_is_prefilled_not_applied`; it must FAIL. Restore; PASS.

- [ ] **Step 6: Record** — append `Task 10: complete (...; M3 caught)`.

---

### Task 11: Web — analyse, overlap, overview, deletes

**Files:**
- Modify: `src/gambit/web/sales_routes.py`, the M5.2 `/analyse` route (sales branch), `src/gambit/web/app.py`
  (`PRIVATE_ENDPOINTS` += `"sales_overview"`, `"sales_delete"`, `"sales_delete_names"`)
- Create: `src/gambit/web/templates/sales_overview.html`
- Test: `tests/test_sales_flow_web.py`

**Interfaces:**
- Consumes: Tasks 6, 7, 9, 10.
- Produces: endpoints `sales_overview` (GET `/sales/<sales_id>`), `sales_delete` (POST `/sales/<sales_id>/delete`),
  `sales_delete_names` (POST `/sales/<sales_id>/delete-names`); the overlap question id `overlap` with options
  `replace` / `keep_both`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sales_flow_web.py
"""M6 Task 11: confirm -> saved -> overview; overlap asked; same file shows the saved overview; deletes are real."""
import re
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text
from test_upload_check_web import Clock, check_path, post, upload

from gambit.web.held_uploads import HeldUploads

FIX = Path(__file__).parent / "fixtures" / "sales"
SQUARE = (FIX / "square_item_sales.csv").read_bytes()
GENERIC = (FIX / "generic_detail.csv").read_bytes()


@pytest.fixture
def env(tmp_path):
    env = FinEnv(tmp_path)
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    return env


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def analyse_square(env, client, data=SQUARE):
    path = check_path(upload(env, client, data, name="items.csv"))
    page = text(client.get(path))
    if "placeholders" in page:
        post(env, client, path + "/answers", {"placeholders": "yes"})
    response = post(env, client, path + "/analyse")
    return path, response


def overview_id(response) -> str:
    assert response.status_code == 303, response.status_code
    match = re.fullmatch(r".*/sales/([A-Za-z0-9_-]{16,32})", response.headers["Location"])
    assert match, response.headers["Location"]
    return match.group(1)


def test_analyse_saves_discards_the_held_file_and_shows_the_overview(env, alice):
    path, response = analyse_square(env, alice)
    sales_id = overview_id(response)
    assert alice.get(path).status_code != 200               # the held file is gone (M5.2's "gone" answer)
    assert len(env.app.extensions["gambit"].held_uploads) == 0
    page = alice.get(f"/sales/{sales_id}")
    assert page.headers["Cache-Control"].startswith("no-store")
    body = text(page)
    for words in ("Net sales", "$7.75", "Square item sales", "How calculated", "Delete customer names for this business"):
        assert words in body, words


def test_the_same_file_again_shows_the_saved_overview(env, alice):
    first = overview_id(analyse_square(env, alice)[1])
    second = overview_id(analyse_square(env, alice)[1])
    assert first == second


def test_an_overlapping_upload_is_asked_replace_or_keep_both(env, alice):
    overview_id(analyse_square(env, alice)[1])
    changed = SQUARE.replace(b"$9.00,$0.00,$9.00", b"$8.00,$0.00,$8.00")
    path = check_path(upload(env, alice, changed, name="items2.csv"))
    blocked = post(env, alice, path + "/analyse")
    assert blocked.status_code in (400, 409, 422) and "overlap" in text(alice.get(path)).lower()
    post(env, alice, path + "/answers", {"overlap": "replace"})
    new_id = overview_id(post(env, alice, path + "/analyse"))
    store = env.app.extensions["gambit"].sales_store()
    assert [u.upload_id for u in store.list_uploads(env.user_id("alice@test.co"))] == [new_id]


def test_contact_details_never_reach_sales_db(env, alice, tmp_path):
    overview_id(analyse_square(env, alice)[1])
    store = env.app.extensions["gambit"].sales_store()
    raw = Path(store.path).read_bytes()
    for secret in (b"4242", b"1111", b"tok1"):
        assert secret not in raw, secret


def test_delete_names_keeps_figures_and_shows_codes(env, alice):
    sales_id = overview_id(analyse_square(env, alice)[1])
    response = post(env, alice, f"/sales/{sales_id}/delete-names")
    assert response.status_code == 303
    body = text(alice.get(f"/sales/{sales_id}"))
    assert "Jane Doe" not in body and "Customer 0001" in body and "$7.75" in body


def test_delete_upload(env, alice):
    sales_id = overview_id(analyse_square(env, alice)[1])
    assert post(env, alice, f"/sales/{sales_id}/delete").status_code == 303
    assert alice.get(f"/sales/{sales_id}").status_code == 404


def test_another_owner_gets_not_found_everywhere(env, alice):
    sales_id = overview_id(analyse_square(env, alice)[1])
    bob = env.signed_in("bob@test.co")
    assert bob.get(f"/sales/{sales_id}").status_code == 404
    for suffix in ("/delete", "/delete-names"):
        assert post(env, bob, f"/sales/{sales_id}{suffix}").status_code == 404
    assert "Jane Doe" in text(alice.get(f"/sales/{sales_id}"))


def test_signed_out_goes_to_sign_in(env):
    visitor = env.app.test_client()
    assert visitor.get("/sales/" + "a" * 22).status_code == 302
```

`env.user_id(...)`: if `FinEnv` has no such helper, read the owner id the fake auth assigns (see `FinEnv`) and use it.
`$7.75` is the Square fixture's net sales: `9.00 + 3.25 - 4.50`.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_sales_flow_web.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement**

Sales branch of `/analyse` (M5.2 route), in this exact order:

```python
        result = _result(record, today())
        if result.status is not ImportStatus.READY:
            return render_check(record, result, status=422)          # the check page with its blockers
        options = record.sales_options
        matching_json = json.dumps({"layout": result.layout, "header_row": result.header_row,
                                    "columns": {str(i): f.value for i, f in sorted(result.columns.items())},
                                    "skip_rows": sorted(options.skip_rows), "date_order": options.date_order,
                                    "two_digit_years": options.two_digit_years,
                                    "negatives_are_refunds": options.negatives_are_refunds,
                                    "placeholders": sorted(options.placeholders or ())}, sort_keys=True)
        sha = hashlib.sha256(record.data).hexdigest()
        store = sales_store()
        duplicate = store.find_duplicate(g.user.id, record.business_id, sha, result.kind, matching_json)
        if duplicate:
            held().discard(g.user.id, upload_id)
            set_sales_notice(duplicate, "You have already analysed this exact file, so the saved overview is shown.")
            return redirect(url_for("sales_overview", sales_id=duplicate), 303)
        overlaps = store.overlapping(g.user.id, record.business_id, result.counts.date_from, result.counts.date_to)
        choice = record.overlap_choice                                # "replace" | "keep_both" | None
        if overlaps and choice is None:
            return render_check(record, result, status=409, overlap=overlaps)
        try:
            sales_id = store.save_upload(
                g.user.id, record.business_id, kind=result.kind, layout=result.layout, layout_label=result.layout_label,
                matching_source=record.matching_source, source_sha256=sha, matching_json=matching_json,
                rows_left_out=result.counts.rows_left_out, lines=result.lines,
                replace_upload_id=overlaps[-1].upload_id if overlaps and choice == "replace" else None)
        except UploadLimitReached as full:
            return render_check(record, result, status=400, problem=str(full))
        held().discard(g.user.id, upload_id)
        return redirect(url_for("sales_overview", sales_id=sales_id), 303)
```

Add `overlap_choice: str | None = None` and `matching_source: str = "layout"` to the held record (via
`update_sales`); the `/answers` sales branch accepts `overlap` = `replace` | `keep_both` only when the check page is
showing the overlap question (validate against the page, as with every answer). "Replace" with several overlapping
uploads replaces the most recent one only and the question text says which upload (date range and date saved).

Overview and deletes:

```python
    @app.get("/sales/<sales_id>", endpoint="sales_overview")
    def sales_overview(sales_id: str):
        if not auth_on():
            return disabled_page()
        if not _ID.fullmatch(sales_id):
            abort(404)
        upload = sales_store().get_upload(g.user.id, sales_id)
        if upload is None:
            abort(404)
        overview = build_overview(upload, sales_store().lines(g.user.id, sales_id))
        response = make_response(render_template("sales_overview.html", page="financials", upload=upload,
                                                 overview=overview, csrf=ensure_csrf(), notice=pop_sales_notice(sales_id)))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/sales/<sales_id>/delete", endpoint="sales_delete")
    def sales_delete(sales_id: str):
        require_same_origin(); check_csrf()
        if not _ID.fullmatch(sales_id) or not sales_store().delete_upload(g.user.id, sales_id):
            abort(404)
        return redirect(url_for("workspace"), 303)

    @app.post("/sales/<sales_id>/delete-names", endpoint="sales_delete_names")
    def sales_delete_names(sales_id: str):
        require_same_origin(); check_csrf()
        upload = sales_store().get_upload(g.user.id, sales_id) if _ID.fullmatch(sales_id) else None
        if upload is None:
            abort(404)
        sales_store().delete_customer_names(g.user.id, upload.business_ref)
        set_sales_notice(sales_id, "Customer names for this business were deleted. Customers now show as codes.")
        return redirect(url_for("sales_overview", sales_id=sales_id), 303)
```

`_ID = re.compile(r"[A-Za-z0-9_-]{16,32}")`. Both delete forms use a confirm step (a `<details>` with a second
submit button, as M5.2's cancel does; no JavaScript required).

`sales_overview.html` (extends the signed-in base): header (business label or "Standalone", "Detail report" /
"Summary report", the layout line: `upload.layout_label` or "Matched by you" or "Suggested by AI, confirmed by you",
date range, rows read and left out); totals as KPI tiles, each with a `<details><summary>How calculated</summary>`
showing the formula and "Rows 2, 3, 4 … (20 of 312 rows shown)"; "Sales by month" table; "Top items" and "Top
customers" tables; repeat customers; share with no customer; each `cannot_support` line; "More help in six areas
(retention, revenue, marketing, efficiency, demand, pricing) is on the way."; the privacy notice; the two delete
forms; a link back to the dashboard. Use existing `gambit.css` classes (`.kpi`, `.card`, `.table`, `.chip`);
verify the class names in `financial_report.html` and reuse them. Format every amount with the existing
`gambit.insights.patterns.money_text(Decimal)` (it gives `$7.75`; negatives as that function writes them) and pass
the formatted strings from the route, so the template never formats money itself.

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_sales_flow_web.py -q`
Expected: all pass.

- [ ] **Step 5: Mutation checks M2 and M5**
  - M2: in `reader.import_sales`, comment out the `for index in contacts: by_column.pop(index, None)` loop *and* map
    `PAN Suffix` to `Field.ORDER_ID` in the Square layout. Run `test_contact_details_never_reach_sales_db`; it must
    FAIL. Restore both exactly; PASS.
  - M5: in the `/analyse` sales branch, replace `overlaps = store.overlapping(...)` with `overlaps = []`. Run
    `test_an_overlapping_upload_is_asked_replace_or_keep_both`; FAIL. Restore; PASS.

- [ ] **Step 6: Record** — append `Task 11: complete (...; M2, M5 caught)`.

---

### Task 12: Verification, docs, report

**Files:**
- Modify: `docs/brain/02 Decisions.md` (D1–D8 from the spec, dated 2026-10-11, one line each with why),
  `docs/brain/03 Status.md` (an M6 entry at the top, under 10 lines), `docs/brain/00 Overview.md` (add
  `sales_import`, `sales_store` to the module table; `/sales/<id>` to routes; `GAMBIT_SALES_DB_PATH` to environment)
- Modify: `HANDOFF.md` open items (add: Clover/Xero layouts await real samples; real Groq run for the suggestion not
  done; AI prices unverified)

- [ ] **Step 1: Engine untouched**

Run: `python -m pytest tests/test_books*.py tests/test_financial*.py -q` and confirm no file under
`src/gambit/books/`, `src/gambit/books_import/`, `src/gambit/books_store/` changed (compare against
`C:\Users\ajorg\eta` plus the M5.2 baseline: `diff -rq` on those three folders must print nothing beyond
`__pycache__`).

- [ ] **Step 2: Full suites, sequentially**

Run: `python -m pytest -q` then `node --test tests/js/public.test.cjs`.
Expected: everything passes except tests already failing at the M6 baseline (name them in the report; there should
be none if M5.2 is finished).

- [ ] **Step 3: Browser run** (stand-in sign-in, synthetic fixtures, fake Groq client; a scratchpad launcher that
  builds `create_app(...)` with the test `FakeAuthClient` and a fake client factory, outside the product code)

At 1280 and 375 widths: upload `generic_detail.csv` → kind → check page (hard to read) → "See exactly what will be
sent" shows no names → "Ask AI to suggest" → pre-filled table with checks → confirm → answer placeholders and
negatives → analyse → overview (net sales `$29.25`, refund shown) → delete names (codes shown, figures unchanged) →
delete upload. Then upload `square_item_sales.csv` (recognised, no AI) → overview `$7.75`. Measure no horizontal
overflow at 375 (`document.documentElement.scrollWidth <= innerWidth`). Use page text, not screenshots, if
screenshots time out.

- [ ] **Step 4: Secrets and diff check**

Search the changed files for `GROQ_API_KEY` values, tokens, real names or real file content. There must be none.

- [ ] **Step 5: Report and stop**

Report: files created and changed; test counts (new, full suite, Node); the mutation table M1–M6 with the test that
caught each; the browser run; limitations (Clover and Xero layouts not yet built; real Groq not run; prices
unverified; overview only, six-area help is next). Then **stop** and wait for the owner.
