"""Phase 3 financial engine: the bounded CSV reader. Offline; synthetic data only."""

from __future__ import annotations

import pytest

from books_support import HEADER, build, load, row
from gambit.books.csv_reader import CsvReadError, Limits, normalize_header, read_csv


def read_error(data: bytes, limits: Limits = Limits()) -> CsvReadError:
    with pytest.raises(CsvReadError) as caught:
        read_csv(data, limits)
    return caught.value


def sample_rows(count: int = 3) -> list[list[str]]:
    return [row(f"Line {i}", "Revenue", "10.00") for i in range(count)]


def test_reads_a_valid_fixture():
    table = read_csv(load("valid_period_a.csv"))
    assert table.delimiter == ","
    assert len(table.rows) == 22
    assert table.rows[0].record == 2  # the header is record 1, like a spreadsheet row
    assert table.rows[0].values["account"] == "Product sales"
    assert table.rows[0].values["amount"] == "80,000.00"  # raw text, parsed later
    assert table.unrecognized_headers == ()


def test_utf8_bom_and_crlf_do_not_change_the_result():
    plain = read_csv(build(sample_rows()))
    assert read_csv(build(sample_rows(), bom=True)) == plain
    assert read_csv(build(sample_rows(), newline="\r\n")) == plain


@pytest.mark.parametrize("delimiter", [";", "\t", "|"])
def test_detects_other_delimiters_from_the_header_line(delimiter):
    table = read_csv(build(sample_rows(), delimiter=delimiter))
    assert table.delimiter == delimiter
    assert table.rows[1].values["account"] == "Line 1"


def test_quoted_commas_and_newlines_are_kept_as_text():
    data = build([row('Rent, "main" office\nsecond line', "Operating expenses", "5.00")])
    table = read_csv(data)
    assert table.rows[0].values["account"] == 'Rent, "main" office\nsecond line'


def test_blank_lines_are_skipped_but_still_counted_in_row_numbers():
    lines = build(sample_rows(2)).decode().split("\n")
    lines.insert(2, "")  # blank line after the first data row
    table = read_csv("\n".join(lines).encode())
    assert [r.record for r in table.rows] == [2, 4]


def test_cell_content_is_never_evaluated():
    table = read_csv(build([row("=HYPERLINK(\"http://example.invalid\")", "Revenue", "=1+1")]))
    assert table.rows[0].values["account"].startswith("=HYPERLINK")
    assert table.rows[0].values["amount"] == "=1+1"


def test_unused_columns_are_reported_by_name_and_not_carried():
    header = HEADER + ["customer notes"]
    table = read_csv(build([row("A", "Revenue", "1.00") + ["secret note"]], header=header))
    assert table.unrecognized_headers == ("customer_notes",)
    assert all("customer_notes" not in r.values for r in table.rows)


@pytest.mark.parametrize("raw, expected", [("Period Start", "period_start"), (" AMOUNT ", "amount"),
                                           ("Line-Role", "line_role")])
def test_header_names_are_normalised(raw, expected):
    assert normalize_header(raw) == expected


# ---------------------------------------------------------------- rejected inputs


def test_empty_and_whitespace_files_are_rejected():
    assert read_error(b"").code == "EMPTY_FILE"
    assert read_error(b"  \n\n \r\n").code == "EMPTY_FILE"
    assert read_error("\ufeff".encode()).code == "EMPTY_FILE"


def test_header_only_file_has_no_data():
    assert read_error(build([])).code == "NO_DATA_ROWS"


def test_utf16_and_utf32_are_unsupported_and_invalid_utf8_is_rejected():
    text = build(sample_rows()).decode()
    assert read_error(text.encode("utf-16")).code == "UNSUPPORTED_ENCODING"
    assert read_error(text.encode("utf-32")).code == "UNSUPPORTED_ENCODING"
    assert read_error(b"period_start,amount\n2024-01-01,\xc3(\n").code == "INVALID_ENCODING"
    assert read_error(build(sample_rows()) + b"\x00").code == "INVALID_ENCODING"


def test_size_limit_boundary():
    data = build(sample_rows())
    read_csv(data, Limits(max_bytes=len(data)))  # exactly at the limit is accepted
    assert read_error(data, Limits(max_bytes=len(data) - 1)).code == "INPUT_TOO_LARGE"


def test_default_size_budget_is_five_megabytes():
    assert Limits().max_bytes == 5 * 1024 * 1024
    assert read_error(b"x" * (5 * 1024 * 1024 + 1)).code == "INPUT_TOO_LARGE"


def test_row_limit_boundary():
    data = build(sample_rows(5))
    assert len(read_csv(data, Limits(max_rows=5)).rows) == 5
    error = read_error(data, Limits(max_rows=4))
    assert error.code == "TOO_MANY_ROWS" and error.record == 6


def test_column_limit_boundary():
    data = build(sample_rows())
    read_csv(data, Limits(max_columns=len(HEADER)))
    assert read_error(data, Limits(max_columns=len(HEADER) - 1)).code == "TOO_MANY_COLUMNS"


def test_field_length_boundary():
    limits = Limits(max_field_chars=20)
    read_csv(build([row("a" * 20, "Revenue", "1.00")]), limits)
    error = read_error(build([row("a" * 21, "Revenue", "1.00")]), limits)
    assert error.code == "FIELD_TOO_LONG" and error.record == 2


def test_a_field_beyond_the_csv_module_limit_is_rejected_cleanly():
    data = build([row("a" * 200_000, "Revenue", "1.00")])
    assert read_error(data).code == "FIELD_TOO_LONG"


def test_header_problems():
    missing = read_error(build([], header=[h for h in HEADER if h != "amount"]))
    assert missing.code == "MISSING_REQUIRED_HEADER" and "amount" in missing.message
    assert read_error(build([], header=HEADER + ["Amount "])).code == "DUPLICATE_HEADER"
    assert read_error(build([], header=HEADER + [""])).code == "INVALID_HEADER"


def test_ragged_rows_are_malformed_and_name_the_record_only():
    canary = "ZZ-CANARY-ZZ"
    short = read_error(build([row("A", "Revenue", "1.00")[:-3] + [canary]]))
    assert short.code == "MALFORMED_ROW" and short.record == 2
    long_row = read_error(build([row("A", "Revenue", "1.00") + [canary, canary]]))
    assert long_row.code == "MALFORMED_ROW"
    assert canary not in short.message and canary not in long_row.message


def test_unterminated_quote_is_malformed_csv():
    error = read_error(load("malformed.csv"))
    assert error.code == "MALFORMED_CSV"
    assert "Product sales" not in error.message  # never echoes the row
