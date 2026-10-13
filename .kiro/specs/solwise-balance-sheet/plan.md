# Balance sheet BS-1 Implementation Plan (pure engine and importer)

> **For agentic workers:** execute task by task, tests first (superpowers:test-driven-development). Steps use `- [ ]`.

**Goal:** `analyze_balance_sheet(bytes, options)` reads the three owner fixtures (and common layouts like them), checks them exactly, and returns verified figures, plain findings and targeted questions. No web, no storage, no AI.

**Architecture:** one new package `src/gambit/balance/` (pure, standard library, `Decimal`/`Fraction`, no floats, no I/O). It reuses `books_import.grid.read_grid` (BOM, delimiter sniffing, limits) and `books_import.values` (`parse_amount_cell`, `parse_date`, `infer_date_order`, `basis_signal`) read-only. `books`, `books_import`, `books_store` are not modified.

**Tech Stack:** Python 3.13, pytest. No new dependency.

**Spec:** `.kiro/specs/solwise-balance-sheet/design.md` (sections 3-6, 12).

## Global Constraints
- Evidence or nothing: a blank is unknown, never zero; `0.00` is a stated zero; "-"/"n/a" is not applicable (excluded, not zero).
- Exact arithmetic only (`Decimal`, `Fraction`); a test forbids `float` in the package.
- Printed totals are checked, never trusted and never added to detail lines.
- Never solve for an unknown from the balance equation.
- Locale, units, currency, basis are read only when the file states them; otherwise ask (basis: "not recorded").
- Synthetic fixtures only (`tests/fixtures/balance_sheet/`). No AI, no network, no new dependency, no git here.

## Review Focus (each has a test)
1. Hostile cells (`=cmd|...`, 5,000-character cell, control characters, formula-looking amounts) never crash and never become amounts.
2. Empty file, header-only file, a P&L uploaded as a balance sheet: rejected with a plain reason.
3. A single statement date and an ambiguous date such as `03/04/2026` (asks the date order).
4. A sheet that does not balance by one cent blocks that date; it is never plugged.
5. Same account label twice with different amounts (kept, summed, not collapsed).

## File structure
| File | Responsibility |
|---|---|
| `balance/__init__.py` | public exports |
| `balance/model.py` | dataclasses: `BalanceOptions`, `Question`, `Issue`, `Line`, `DateResult`, `BalanceResult`, constants |
| `balance/reader.py` | grid to `Statement` (preamble signals, header, rows, structure, memo, carry-forward) |
| `balance/engine.py` | per-date checks, sections, metrics, comparison |
| `balance/findings.py` | rule-based five-part findings |
| `balance/api.py` | `analyze_balance_sheet`, `to_dict` |
| `tests/test_balance_*.py` | one file per module, plus `test_balance_fixtures.py` |

Interfaces (fixed so tasks agree):
- `BalanceOptions(unit_scale: int | None = None, currency: str | None = None, date_order: str | None = None, row_sections: Mapping[int, str] = {})`
- `analyze_balance_sheet(data: bytes, options: BalanceOptions | None = None) -> BalanceResult`
- `BalanceResult`: `status` (`ready` | `needs_clarification` | `rejected`), `currency`, `unit_scale`, `basis` (`accrual` | `cash` | `not recorded`), `entity`, `dates: tuple[DateResult, ...]`, `questions`, `issues`, `ignored_rows`.
- `DateResult`: `as_at: str` (ISO), `state` (`analysed` | `partial` | `blocked`), `sections: dict[str, Decimal | None]`, `metrics: dict[str, Metric]`, `balance_check` (`balanced` | `not_balanced` | `cannot_be_confirmed`), `difference: Decimal | None`, `findings`.
- `Metric`: `value: Decimal | None`, `exact: str | None` (fraction text for ratios), `status` (`ok` | `missing` | `invalid`), `reason: str | None`, `evidence: tuple[int, ...]` (file row numbers).
- Section keys: `current_asset`, `non_current_asset`, `current_liability`, `non_current_liability`, `equity`.

---

### Task 1: model, header signals, header row, locale
Files: `balance/model.py`, `balance/reader.py` (preamble part), `tests/test_balance_reader.py`.
- [ ] Write failing tests: each fixture yields currency/unit/basis/locale (Xero USD x1 accrual; QuickBooks USD x1 accrual; Sage EUR x1000, basis `not recorded`, decimal comma); the two Sage/QuickBooks dates parse (30/09/2026 is day-first because 30>12); an input with no stated unit returns a `units` question; an ambiguous `03/04/2026` returns a `date_order` question; a currency in a data row (the USD memo) never becomes the statement currency.
- [ ] Run, see them fail. Implement signals (own regex for "EUR thousands", "whole/actual dollars", "decimal comma", standalone ISO code in preamble; reuse `basis_signal`). Pass.

### Task 2: rows, structure, memo, repeated headers, carry-forward
Files: `balance/reader.py` (body part), `tests/test_balance_reader.py`.
- [ ] Failing tests on the three fixtures: structure rows carry no amounts; "Total ..." rows are `role=total`; the Sage memo block is excluded (listed in `ignored_rows` with reason `memo`); page artifacts and repeated headers are skipped and listed; account 2500 repeated after a page break collapses with both rows kept as sources and a disclosed note; two identical-value different accounts are NOT collapsed; "-" (QuickBooks) is `not_applicable` and `0.00` is a stated zero; blank in Sage Sep 1390 is `unknown`; decimal-comma amounts `1.200,0` -> 1200.0, `(4,4)` -> -4.4; hostile cells never parse as numbers.
- [ ] Implement; pass.

### Task 3: sections and classification
Files: `balance/reader.py` (classify), tests.
- [ ] Failing tests: Xero/QuickBooks/Sage lines land in the right section by heading; QuickBooks "Long-term term loan" (no heading) is `non_current_liability` with an `inferred from label` note; an unclassifiable line returns a `section` question; `options.row_sections` answers it; equity components (Current Year Earnings, Net income, Dividends) are `equity`.
- [ ] Implement; pass.

### Task 4: engine (checks and metrics)
Files: `balance/engine.py`, `tests/test_balance_engine.py`.
- [ ] Failing tests with exact expectations from spec section 12 for every fixture date (sections, total assets/liabilities/equity, difference, working capital, current ratio `3.142857` and `2.1625`, quick ratio only when inventory is identified, cash position excludes restricted cash, debt-to-equity only with identified debt). Sage September: assets, working capital, current ratio, equity ratio, quick ratio `missing`; `balance_check == cannot_be_confirmed`; the question asks for the September "Other current assets" schedule. Sage December complete and balanced. One cent unbalanced synthetic sheet -> `not_balanced`, state `blocked`. A stated total that disagrees with its detail blocks that date and names the lines.
- [ ] Implement with `Decimal`/`Fraction`, ratios rounded half-even to 6 places; pass.

### Task 5: findings, public API, report dict
Files: `balance/findings.py`, `balance/api.py`, `balance/__init__.py`, `tests/test_balance_api.py`.
- [ ] Failing tests: negative working capital, current ratio below 1, ratio fell between two comparable dates, negative equity, unavailable metric with a next action; each finding has finding/evidence/impact/action/uncertainty and no causal claim; `to_dict` contains only str/int/bool/None/list/dict (money as decimal strings); no `float` in the package source; the whole package imports nothing from `web`, `books_store` or the network.
- [ ] Implement; pass.

### Task 6: review-focus tests, mutations, full suite, notes
- [ ] Review Focus tests (hostile cell, empty/header-only/P&L file, ambiguous date, one-cent imbalance, same label different amounts).
- [ ] Mutation checks, each must make a named test fail, then be reverted: M1 treat a blank as zero; M2 skip the balance check; M3 add a printed total to the detail; M4 solve the unknown from the equation; M5 collapse identical amounts on different accounts; M6 include restricted cash in cash position; M7 use the stated total for the metric when detail is incomplete.
- [ ] Full `python -m pytest -q` and `node --test tests/js/public.test.cjs`; update `docs/brain/03 Status.md` (under 10 lines) and `02 Decisions.md`; report; stop.

## Not in BS-1 (BS-2, needs the owner's go)
`balance.db`, upload kind on the check page, report page, glossary entries, privacy line, six-area text, browser pass at 1280 and 375.

## Self-review
Spec coverage: sections 3, 4, 5, 6, 12 map to Tasks 1-5; sections 7-8 (storage, routes) are deliberately BS-2. Types used in Tasks 4-5 match the Interfaces block. No placeholders.
