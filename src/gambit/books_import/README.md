# gambit.books_import: financial statement importer (M4.1)

Turns common profit-and-loss CSV layouts into the canonical CSV that `gambit.books` already reads.
The engine, `books_store` and their semantics are unchanged.

The importer is offline and deterministic. It uses no network, no database and no AI, and writes
no files. Amounts are parsed straight to `Decimal`; binary floats are never used (a test enforces
this).

When something has more than one honest reading, the importer asks a question instead of guessing:
an ambiguous label, a fiscal period, a bare `$`, units, negative costs or a dash. A missing value is
never treated as zero.

## Public interface

```python
from gambit.books_import import ImportOptions, ImportStatus, import_statement, options_with_answers

result = import_statement(csv_bytes, ImportOptions(currency="USD", unit_scale=1))
if result.status is ImportStatus.READY:
    outcome = books_service.analyze_and_save(user.id, workspace_id, result.canonical_csv,
                                             business_label=label)
elif result.status is ImportStatus.NEEDS_CLARIFICATION:
    questions = result.blocking_clarifications          # show these, collect answers
    options = options_with_answers(options, result.clarifications, answers)  # {question.id: value}
    result = import_statement(csv_bytes, options)        # same bytes, new answers
else:  # REJECTED
    errors = [i for i in result.issues if i.blocking]
```

| Function | Purpose |
| --- | --- |
| `import_statement(bytes, options=None, *, limits=ImportLimits())` | Main entry point. Never raises for bad file content; raises `TypeError` only if `data` is not bytes. |
| `import_rows(rows, options=None, *, limits=...)` | The same for rows that are already parsed (every cell a `str` or `None`). |
| `options_with_answers(options, clarifications, answers)` | Applies answers keyed by `Clarification.id`. Raises `ValueError` for a bad answer. |
| `ImportOptions.from_dict(form_data)` | Builds options from JSON-like data. Raises `ValueError`. |

### `ImportResult`

| Field | Meaning |
| --- | --- |
| `status` | `ready`, `needs_clarification` or `rejected`. |
| `canonical_csv` | Engine input bytes (UTF-8, LF line endings). Set only when `ready`. |
| `passthrough` | `True` when `canonical_csv` is the upload byte for byte (an existing Gambit file). |
| `records` | One `CanonicalRecord` per engine line: `engine_line_id`, `canonical_row`, `period_id`, `account`, `category`, `line_role`, `amount` (`""` means no value), `value_state`, `source` (`SourceCell`: row, column, cell ref such as `B18`, original text), `original_label`, `section`, `mapping_basis`, `notes`. |
| `lineage()` | Maps engine line id to record, so an engine report (`provenance_summary.lines`) joins back to the uploaded cells. |
| `periods`, `columns` | What was detected and where it came from. |
| `mapping` | One decision per label, with the basis (`label`, `section`, `column_header`, `category_column`, `override`, `total_as_line`, `stated_total`) and status (`mapped`, `needs_answer`, `ignored`). |
| `excluded` | Rows, columns and cells read but deliberately not given to the engine, each with a reason. |
| `issues` | `code`, `severity`, `message`, row/column and `blocking`. Messages never quote a whole row. |
| `clarifications` | Each question has an `id`, `kind`, `question`, `subject`, `options`, `answer_field`, `answer_key`, cell `locations`, `blocking` and `free_text`. |
| `currency`, `unit_scale`, `accounting_basis` | Each is a value plus its source: `file`, `option`, `per_row` or `none`. |
| `to_dict()` | JSON-safe output with no floats. |

Non-blocking questions (`blocking=False`) do not stop a `ready` result:
- **Missing categories:** "no refunds lines: zero or missing?"
- **Accounting basis:** "cash or accrual?"

Show them anyway. The engine needs every category to compute profit, and a category with no lines
is *missing*, not zero. Answering `zero` adds a line labelled "(none, declared by owner)" with no
source cell.

## Supported layouts

1. **`gambit_long`**: the engine's own format.
   - It is passed through byte for byte, so the result and the report are identical to uploading the file directly.
   - The importer only asks about categories the engine would refuse, about categories with no lines, and about ambiguous "Total ..." rows (below).
   - **Ambiguous "Total ..." rows.** A row whose account is "Total …" or "Total" counts as ambiguous when both of these hold:
     - its line role is blank, missing or `detail`;
     - the same period has another detail line in the same category.
   - The engine would add such a row to the lines it totals, so it blocks passthrough with a `row_role:<row>` question.
     - Answer `subtotal` and it is written as `stated_subtotal`, so the engine reconciles it exactly.
     - Answer `detail` and it is written as `detail`.
     - Either way the role is explicit in `canonical_csv` and the question is not asked again.
   - Rows already marked `stated_subtotal` or `stated_total` are never questioned or changed.
   - A "Total …" account with no other line in its category (for example a lone `Total Wine purchases`) passes through, because there is nothing it could be totalling.
2. **`long_variant`**: one row per line with other headings.
   - Examples: `Start Date`, `End Date`, `Account Name`, `Account Type`, `Amount (USD)`, `Period`.
   - Dates can be ISO, `Jan 31, 2024`, `31 Jan 2024` or numeric. For numeric dates the day/month order is taken from a date that can only be read one way; otherwise it is asked.
   - Optional columns: currency, units, basis, role, subcategory and source id.
   - "Total …" accounts follow the same rule as the native format. One difference: when the file gives no line role and the label plainly names its own category (`Total revenue` with category `Revenue`), the row is read as a stated subtotal without a question. The engine then reconciles it exactly.
   - Anything else is asked about: an explicit `detail` role, or a label such as `Total Wine purchases` among other operating expenses.
3. **`accounts_by_period`**: accounts in rows, periods in columns. Accounting-software exports are covered:
   - Title rows; the period stated in the title for a single `Total` column.
   - Sections (`Income`, `Cost of Goods Sold`, `Expenses`, `Other Income`, `Other Expenses`, `Taxes`).
   - Nested groups closed by `Total <group>`, and account codes (`4000 Sales`).
   - Stated results (`Gross Profit`, `Net Operating Income`, `Net Income`), a cross-period `Total` column, ignored `%`/change/budget columns and footers (`Accrual Basis ...`).
   - Files with no header at all (`Revenue,100000` rows).
4. **`periods_by_category`**: one row per period, one column per category or result. An optional `Total` row is checked and not used.

Period labels read without a question:
- `Jan - Dec 2023`, `January 1 - December 31, 2023`, `Jul 1 - Jun 30, 2024`
- `2023-01-01 to 2023-12-31`
- `Year ended 31 December 2023`, `Three months ended March 31, 2024`
- `Jan 2024`, `Feb-24`, `2024-03`, `CY2023`

Bare years, quarters and halves (`2023`, `Q1 2024`, `H2 2024`) are calendar periods only after the
owner confirms (`calendar_periods`). These have no default and need dates (`period_overrides`):
- `FY2024`
- `YTD`
- a single date
- a year that does not end on a month end (a 52/53-week year)

## Normalisation rules

- **Amounts accepted:** `1234.50`, `1,234.50`, `$1,234.50`, `USD 1,234.50`, `1,234.50 USD`, `€1,234.50`.
- **Negatives accepted:** `(1,234.50)`, `-1,234.50`, `−1,234.50`, `-$1,234.50`, `$-1,234.50`, `1,234.50-`.
- **Rejected as invalid:** `1.234,56`, `1 234`, `1e3`, percentages, formulas (`=SUM(...)`) and spreadsheet errors (`#N/A`). Nothing is ever evaluated.
- **Blank cells** stay blank, meaning no value. `n/a` is also kept as no value. A lone dash is asked about (`dash_is_zero`).
- **Precision:** an amount must be exact in cents at the declared units. `10.005` is rejected, never rounded. Canonical amounts are plain decimal text (`-1234.50`). Thousands and millions are kept as written and declared through `unit_scale`, so the engine scales them exactly.
- **Currency:**
  - It is taken from a declaration ("amounts in USD", `Amount (USD)`), from an ISO code or `€`/`£` on the amounts, or from the owner.
  - A bare `$` is several currencies, so it is asked about.
  - Gambit analyses USD only. Other currencies are rejected and never converted, and mixed currencies are rejected.
- **Units:** taken from a declaration ("in thousands", `($000)`, "in millions") or from the owner. Never inferred from the size of the numbers. A conflict between the file and the owner's answer is rejected.
- **Costs written as negatives** (every cost negative) are reversed only after `costs_are_negative=True`. With that answer, a positive cost is a `SIGN_CONVENTION_MISMATCH`. The original text stays in `source.text`.

## Mapping

Labels go through the engine's own `map_category` first, so a label means the same thing as it does in a long-format file.

The importer adds:
- **Section headings:** for example, `Rent` under `Expenses` is operating expenses (basis `section`).
- **Account codes:** stripped before matching.
- **Parenthetical suffixes:** `Net Income (Loss)` matches `Net Income`.
- **Extra unambiguous names:** for example `Net Operating Income`, `Net Ordinary Income`, `Turnover`, `Income Tax Expense`.

Asked about (`category_overrides`, keyed by `answer_key`; `ignore` leaves a line out):
- a label the engine calls ambiguous (`Payroll`, `Other`) with no section to decide it;
- an unknown label with no section;
- a label that contradicts its section (`Sales` under `Expenses`).

Results the engine does not calculate (`EBITDA`, `Profit before tax`, `Net Other Income`) and percentage rows are left out and disclosed.

## Totals and validation

- **Repeated account rows** are legitimate and are kept and summed, with one exception (2026-10-14): a row identical to the row directly below its twin (same name, same amount in every period, no total between) is asked about (`duplicate_rows`: count it once, or count both), unless a printed total settles it (a total that adds up with both counts both; a category total that only adds up without the copy counts it once). Never counted twice in silence.
- **A cell that is not an amount** (`abc`, `see note 3`, `3k`, `15%`, `52.000,00`, a formula) is set aside (`CELL_SET_ASIDE`, a warning, not blocking): unknown, never zero, named on the check page under "Worth knowing", and the rest of the file is read. Formula-like text is never repeated in the message. A total whose cell is set aside is simply not checked.
- **Section totals:** a section total becomes an engine *stated* line only when it covers exactly one engine measure. Examples: income with refunds is `net_revenue`; COGS is `cogs`. The engine then reconciles it exactly.
- **Other totals** are checked here against their own lines and left out, so nothing is counted twice. This covers nested groups (`Total Payroll Expenses`) and sections that mix categories. A mismatch is `CONFLICTING_TOTAL` and rejects the file.
- **A category name repeated after its own section's lines** (for example `Revenue` again) is asked about (`row_roles`): another line, or the total.
- **Cross-period totals:** a `Total` column and a `Total` row must equal the cells they total, exactly. When a value is missing they are reported as not checked.
- **Rejected outright:**
  - Duplicate period columns or rows (`DUPLICATE_PERIOD`).
  - More than 12 periods.
  - More than 5,000 engine lines.
  - A title period that contradicts the column heading.
- **Left to the engine:** everything it already checks, such as a stated net income that does not reconcile. The importer is `ready` and the engine reports the mismatch.

## Limits and security

- **Defaults:** 5 MB, 5,000 rows, 64 columns, 256 characters per cell, 200,000 cells, 100 questions.
- **Columns** count only up to the last non-empty cell, so empty padding from spreadsheet exports is ignored; a row of more than 16 × the column limit raw fields is still refused.
- **Header search** reads each cell at most once per column, so detection time grows linearly with the file (about 0.7 s for the worst 1 MB case).
- **Invalid totals:** a total cell that is not an amount (`#REF!`) is an `INVALID_AMOUNT` error, not a missing value.
- **Refused as other file types:** ZIP/XLSX, XLS, PDF and RTF signatures (`UNSUPPORTED_FILE_TYPE`).
- **Encodings:** UTF-8 (with or without BOM) is read directly; Windows-1252 is read as a fallback and disclosed. UTF-16 with a byte-order mark is read (2026-10-18); UTF-32 is refused.
- **Refused content:** NUL bytes, malformed quoting, and control or invisible characters in labels.
- **Isolation:** the package imports only the standard library and `gambit.books`, never `books_store`, Flask or any network or AI module. Tests block sockets and check that nothing is written.

## Examples

Accepted, `ready` with `currency=USD`, `unit_scale=1`:

```
,Jan - Dec 2024
Income
Sales,"40,000.00"
Total Income,"40,000.00"
Expenses
Rent,"6,000.00"
Total Expenses,"6,000.00"
Net Income,"34,000.00"
```

Rejected (`CONFLICTING_TOTAL`, the group total does not match its lines):

```
,Jan - Dec 2024
Expenses
Payroll Expenses
Wages,"12,000.00"
Payroll taxes,"3,000.00"
Total Payroll Expenses,"15,500.00"
```

Needs clarification (`FY2024` dates, and what `Payroll` and `Sundry` are):

```
,FY2024
Sales,"60,000.00"
Payroll,"12,000.00"
Sundry,500.00
```

## Integration limitation

The double-counting protection for "Total …" rows only works when an upload goes through
`import_statement`. As of `feat/v1-integration` at `8bd165e`, the financial upload route sends the
CSV bytes straight to `BooksService.analyze_and_save`, which calls the engine directly. A native
file with blank-role "Total …" rows is still double counted on that path until the route calls the
importer first. The engine itself is unchanged.

## Not supported

- **Other formats:** PDF, XLSX and other non-CSV files.
- **Number formats:** European decimal commas (`1.234,56`), scientific notation and two-digit years in full dates.
- **Currencies:** anything other than USD, and currency conversion.
- **Blank as zero:** treating blank cells as zero (deliberately not offered).
- **Calendars:** 52/53-week fiscal years without explicit dates.
- **Structure:** consolidated or multi-entity statements, and balance sheets or cash-flow statements.
- **Sections:** sub-sections that need a different category from their parent (answer per label instead).
