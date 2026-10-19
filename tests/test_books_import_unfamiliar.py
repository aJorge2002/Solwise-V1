"""Importer rules added for unfamiliar but readable statements (2026-10-18): ISO date cells in Excel, date headings
one month apart, "N-month total" columns, subtotals found by their own arithmetic, metrics blocks. Fictional figures."""

from __future__ import annotations

from decimal import Decimal

import pytest
from xlsx_support import make_xlsx

from gambit.books_import import ImportOptions, ImportStatus, import_statement
from gambit.books_import.labels import header_kind
from gambit.spreadsheet import xlsx

OPTIONS = ImportOptions(currency="USD", unit_scale=1)


def read(text: str):
    return import_statement(text.encode(), OPTIONS)


def body(header: str) -> str:
    return (f"Line,{header}\nRevenue\nSales,1000,1100,1200\nOperating expenses\nRent,100,100,100\n"
            "Total operating expenses,100,100,100\n")


@pytest.mark.parametrize("value, shown", [
    ("2026-04-01T00:00:00.000Z", "2026-04-01"), ("2026-04-01T00:00:00Z", "2026-04-01"), ("2026-04-01", "2026-04-01"),
    ("2026-04-01T13:30:00", "2026-04-01 13:30:00"), ("2026-02-30T00:00:00Z", "2026-02-30T00:00:00Z"),
    ("2026-04-01T00:00:00+05:00", "2026-04-01T00:00:00+05:00"), ("not a date", "not a date"),
])
def test_iso_date_cells_are_written_like_serial_dates_or_kept_as_written(value, shown):
    book = make_xlsx({"S": [["Line", "X"]]}, inline=True).replace(b"", b"")
    import io, zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(book)) as src, zipfile.ZipFile(out, "w") as z:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.startswith("xl/worksheets/"):
                data = data.replace(b'<c r="B1" t="inlineStr"><is><t>X</t></is></c>',
                                    f'<c r="B1" t="d"><v>{value}</v></c>'.encode())
            z.writestr(item, data)
    assert xlsx.sheet_to_csv(out.getvalue(), 0).decode().splitlines()[0] == f"Line,{shown}"


@pytest.mark.parametrize("header", ["2026-04-01,2026-05-01,2026-06-01", "2026-04-30,2026-05-31,2026-06-30",
                                    "2026-06-01,2026-05-01,2026-04-01", "2025-11-01,2025-12-01,2026-01-01"])
def test_dates_one_month_apart_are_read_as_their_months(header):
    result = read(body(header))
    assert result.status is ImportStatus.READY, [i.message for i in result.issues]
    assert any(i.code == "MONTHS_FROM_DATES" for i in result.issues)
    assert len(result.periods) == 3


@pytest.mark.parametrize("header", ["2026-04-01,2026-05-01,2026-07-01", "2026-04-15,2026-05-15,2026-06-15",
                                    "2026-04-01,2026-04-01,2026-05-01", "2026-04-01,2026-05-31,2026-06-30"])
def test_other_date_headings_are_still_asked_about(header):
    result = read(body(header))
    assert result.status is not ImportStatus.READY
    assert not any(i.code == "MONTHS_FROM_DATES" for i in result.issues)


def test_a_single_date_heading_is_still_asked_about():
    result = read("Line,2026-04-01\nRevenue\nSales,1000\n")
    assert result.status is not ImportStatus.READY and any(c.kind == "period" for c in result.clarifications)


@pytest.mark.parametrize("text, kind", [("6-month total", "total"), ("12 Months Total", "total"),
                                        ("Total (12 months)", "total"), ("Total 2025", "total"), ("FY2025 Total", "total"),
                                        ("6 months", "other"), ("Oct 2025", "other"), ("Total revenue", "other")])
def test_month_and_year_total_headings(text, kind):
    assert header_kind(text) == kind


def test_a_total_column_is_checked_not_added_as_a_period():
    result = read("Line,Jan 2025,Feb 2025,6-month total\nRevenue\nSales,1000,1100,2100\n"
                  "Operating expenses\nRent,100,100,200\n")
    assert result.status is ImportStatus.READY and len(result.periods) == 2


def test_an_unlabelled_subtotal_is_checked_and_not_added_again():
    result = read("Line,Jan 2025,Feb 2025\nRevenue\nGross sales,1000,1100\nDiscounts,-50,-60\nNet product sales,950,1040\n"
                  "Shipping income,30,40\nTotal revenue,980,1080\n")
    assert result.status is ImportStatus.READY, [i.message for i in result.issues]
    assert any(i.code == "SUBTOTAL_FROM_ARITHMETIC" for i in result.issues)
    jan = [r for r in result.records if r.period_id.startswith("P2025-01-01") and r.line_role == "detail"]
    assert sum((Decimal(r.amount) for r in jan), Decimal(0)) == Decimal("980")   # 1000 - 50 + 30, subtotal not added
    assert "Net product sales" not in {r.account for r in jan}


def test_a_line_that_equals_its_neighbours_in_one_month_only_stays_a_line():
    result = read("Line,Jan 2025,Feb 2025\nOperating expenses\nRent,100,100\nPower,50,60\nInsurance,150,170\n")
    assert not any(i.code == "SUBTOTAL_FROM_ARITHMETIC" for i in result.issues)


def test_the_owner_saying_detail_keeps_the_row_a_line():
    data = "Line,Jan 2025,Feb 2025\nOperating expenses\nRent,100,100\nPower,50,60\nCleaning,150,160\n"
    first = read(data)
    assert any(i.code == "SUBTOTAL_FROM_ARITHMETIC" for i in first.issues)
    again = import_statement(data.encode(), ImportOptions(currency="USD", unit_scale=1, row_roles={5: "detail"}))
    assert not any(i.code == "SUBTOTAL_FROM_ARITHMETIC" for i in again.issues)


def test_with_one_period_only_a_subtotal_like_label_is_read_as_a_subtotal():
    plain = read("Line,Year ended 31 Dec 2025\nOperating expenses\nRent,1000\nUtilities,200\nInsurance,1200\n")
    named = read("Line,Year ended 31 Dec 2025\nRevenue\nGross sales,1000\nReturns,-200\nNet product sales,800\n")
    assert not any(i.code == "SUBTOTAL_FROM_ARITHMETIC" for i in plain.issues)
    assert any(i.code == "SUBTOTAL_FROM_ARITHMETIC" for i in named.issues)


def test_rows_under_a_metrics_heading_are_left_out_not_asked_about():
    result = read("Line,Jan 2025,Feb 2025\nRevenue\nSales,1000,1100\nKey metrics\nWebsite visitors,7000,7100\n"
                  "Repeat buyers,12,14\n")
    assert not any(c.kind == "category" for c in result.clarifications)
    assert {e.label for e in result.excluded} >= {"Website visitors", "Repeat buyers"}


def test_an_unreadable_layout_says_what_was_found():
    result = read("Line item,Year one,Year two\nRevenue,100,120\nRent,10,12\n")
    found = [i.message for i in result.issues if i.code == "LAYOUT_FINDING"]
    assert result.status is ImportStatus.REJECTED
    assert any("Rows 2 to 3 hold numbers" in f for f in found)
    assert any("2 of 2 headings do not say which months" in f for f in found)
    assert all("Year one" not in f for f in found)   # cell references only, nothing quoted
