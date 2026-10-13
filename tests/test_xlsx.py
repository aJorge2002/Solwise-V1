"""M11: reading .xlsx workbooks with the standard library. Each sheet becomes CSV text the existing readers already
understand. Values are Excel's own stored values: formulas are never evaluated (their cached result is used, and a
formula with no cached result is blank, never zero), dates become ISO dates, and hostile files are refused safely."""

from __future__ import annotations

import csv
import io
import zipfile

import pytest
from xlsx_support import make_xlsx

from gambit.spreadsheet.xlsx import XlsxError, is_xlsx, sheet_names, sheet_to_csv


def rows(data: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(data.decode("utf-8"))))


def test_text_numbers_and_shared_or_inline_strings_become_csv():
    for inline in (False, True):
        book = make_xlsx({"P&L": [["Account", "Amount"], ["Sales", 40000], ["Rent", 6000.5], ["Café", -12.25]]}, inline=inline)
        assert is_xlsx(book)
        assert rows(sheet_to_csv(book, 0)) == [["Account", "Amount"], ["Sales", "40000"], ["Rent", "6000.5"], ["Café", "-12.25"]]


def test_stored_float_noise_is_shown_as_excel_shows_it():
    book = make_xlsx({"S": [["Amount"], [4.4999999999999996], [0.1 + 0.2], [1234567.89]]})
    assert rows(sheet_to_csv(book, 0))[1:] == [["4.5"], ["0.3"], ["1234567.89"]]


def test_dates_become_iso_dates_in_both_date_systems():
    book = make_xlsx({"S": [["Date"], [("date", 45296)], [("date", 45296.5)], [("date", 45296, "custom")]]})
    assert rows(sheet_to_csv(book, 0))[1:] == [["2024-01-05"], ["2024-01-05 12:00:00"], ["2024-01-05"]]
    book1904 = make_xlsx({"S": [["Date"], [("date", 43834)]]}, date1904=True)
    assert rows(sheet_to_csv(book1904, 0))[1:] == [["2024-01-05"]]


def test_formulas_are_never_evaluated_and_a_missing_result_is_blank_not_zero():
    book = make_xlsx({"S": [["A", "B"], [("formula", 15.5), ("formula", None)], [("formula", "Total"), 1]]})
    assert rows(sheet_to_csv(book, 0)) == [["A", "B"], ["15.5", ""], ["Total", "1"]]


def test_gaps_keep_their_columns():
    book = make_xlsx({"S": [["A", None, "C"], [None, None, 3]]})
    assert rows(sheet_to_csv(book, 0)) == [["A", "", "C"], ["", "", "3"]]


def test_sheet_names_in_order_with_hidden_ones_marked():
    book = make_xlsx({"Summary": [["x"]], "Data": [["y"]], "Old": [["z"]]}, hidden=("Old",))
    assert sheet_names(book) == [("Summary", False), ("Data", False), ("Old", True)]
    assert rows(sheet_to_csv(book, 1)) == [["y"]]


@pytest.mark.parametrize("data, code", [
    (b"PK\x03\x04" + b"0" * 200, "not_a_workbook"),
    (b"not a zip at all", "not_a_workbook"),
])
def test_broken_files_are_refused(data, code):
    with pytest.raises(XlsxError) as error:
        sheet_names(data)
    assert error.value.code == code and "Excel" in error.value.message


def test_a_macro_workbook_is_refused():
    with pytest.raises(XlsxError) as error:
        sheet_names(make_xlsx({"S": [["x"]]}, macro=True))
    assert error.value.code == "macros"


def test_a_zip_bomb_is_refused_before_it_is_expanded():
    huge = b"<x>" + b"a" * (60 * 1024 * 1024) + b"</x>"
    book = make_xlsx({"S": [["x"]]}, extra={"xl/worksheets/sheet1.xml": huge})
    with pytest.raises(XlsxError) as error:
        sheet_to_csv(book, 0)
    assert error.value.code == "too_large"


def test_entity_expansion_is_refused():
    bomb = (b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;">]>'
            b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>&lol2;</t></si></sst>')
    book = make_xlsx({"S": [["x"]]}, extra={"xl/sharedStrings.xml": bomb})
    with pytest.raises(XlsxError) as error:
        sheet_to_csv(book, 0)
    assert error.value.code == "unsafe"


def test_too_many_rows_or_columns_are_refused():
    wide = make_xlsx({"S": [[f"c{i}" for i in range(300)]]})
    with pytest.raises(XlsxError) as error:
        sheet_to_csv(wide, 0)
    assert error.value.code == "too_large"


def test_a_sheet_index_out_of_range_is_refused():
    with pytest.raises(XlsxError):
        sheet_to_csv(make_xlsx({"S": [["x"]]}), 3)


def test_a_csv_is_not_taken_for_a_workbook():
    assert not is_xlsx(b"a,b\n1,2\n") and not is_xlsx(b"PK\x03\x04junk")


def test_a_path_outside_the_workbook_is_never_read():
    book = make_xlsx({"S": [["x"]]})
    buffer = io.BytesIO(book)
    with zipfile.ZipFile(buffer, "a") as z:
        z.writestr("../../evil.xml", b"<x/>")
    assert rows(sheet_to_csv(buffer.getvalue(), 0)) == [["x"]]  # only the workbook's own parts are opened
