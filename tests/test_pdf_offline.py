"""P1: extraction, masking and verification of PDF text are offline and deterministic."""

import pytest
from pdf_support import BALANCE_LINES, PNL_LINES, make_pdf

from gambit.pdf_import.extract import MAX_PAGES, PdfRefused, PdfText, extract
from gambit.pdf_import.mask import mask, mask_line
from gambit.pdf_import.verify import verify_rows


def test_text_pages_become_numbered_lines_in_order():
    text = extract(make_pdf([PNL_LINES, ["Page two line"]]))
    assert text.line(1, 4) == "Sales 100,000 90,000" and text.line(2, 1) == "Page two line"
    assert text.line(1, 99) is None and text.line(3, 1) is None and text.line(0, 1) is None
    assert text.numbered().splitlines()[3] == "p1:l4 Sales 100,000 90,000"


@pytest.mark.parametrize("data, code", [
    (b"hello", "not_pdf"),
    (b"%PDF-1.4\nthis is not a real pdf", "unreadable"),
    (make_pdf([["x"]]), "scanned"),                                   # almost no text: looks like a scan
    (make_pdf([["a line of text"]] * (MAX_PAGES + 1)), "too_many_pages"),
])
def test_what_cannot_be_read_is_refused_in_plain_words(data, code):
    with pytest.raises(PdfRefused) as refused:
        extract(data)
    assert refused.value.code == code and refused.value.message.endswith(".")


def test_a_pdf_over_the_size_limit_is_refused_before_it_is_opened():
    with pytest.raises(PdfRefused) as refused:
        extract(b"%PDF-1.4\n" + b"0" * (10 * 1024 * 1024 + 1))
    assert refused.value.code == "too_large"


@pytest.mark.parametrize("raw, masked", [
    ("Contact jane.roe@example.co.uk now", "Contact [email] now"),
    ("Call +44 20 7946 0958 today", "Call [phone] today"),
    ("Call 555-123-4567 today", "Call [phone] today"),
    ("Card 4111 1111 1111 1111 on file", "Card [card] on file"),
    ("Unit at 12 High Street, Leeds", "Unit at [address], Leeds"),
])
def test_contact_details_are_masked(raw, masked):
    assert mask_line(raw) == masked


@pytest.mark.parametrize("line", ["Sales 1,234,567.89 -45,000.00", "Total 100000 90000", "Payroll (20,000) 30,000",
                                  "Revenue 12 345 678 2024", "Cash 4111 22"])
def test_amounts_are_never_masked(line):
    assert mask_line(line) == line


def test_masking_keeps_the_page_and_line_numbers():
    masked = mask(PdfText((("a@b.co", "x"), ("y",))))
    assert masked.pages == (("[email]", "x"), ("y",))


TEXT = extract(make_pdf([PNL_LINES]))


def row(**over):
    base = {"label": "Sales", "period_or_date": "FY2023", "amount_text": "100,000", "page": 1, "line": 4}
    return {**base, **over}


def test_a_row_found_on_its_cited_line_is_kept_exactly_as_printed():
    kept, dropped = verify_rows([row(), row(period_or_date="FY2024", amount_text="90,000")], TEXT)
    assert [(r.label, r.column, r.amount, r.page, r.line) for r in kept] == [
        ("Sales", "FY2023", "100,000", 1, 4), ("Sales", "FY2024", "90,000", 1, 4)] and dropped == []


@pytest.mark.parametrize("bad, reason", [
    (row(amount_text="100,001"), "bad_amount"),            # an amount that is not on that line
    (row(amount_text="1e9"), "bad_amount"),                # not an amount at all
    (row(line=5), "not_found"),                            # the label is not on the cited line
    (row(page=2), "bad_place"), (row(line=0), "bad_place"), (row(page="1"), "bad_place"),
    (row(label=""), "bad_place"),
    (row(period_or_date="FY1999"), "not_found"),           # the column heading is not in the document
    (row(period_or_date=""), "not_found"),
])
def test_a_row_that_is_not_in_the_text_is_dropped_and_counted(bad, reason):
    kept, dropped = verify_rows([bad], TEXT)
    assert kept == [] and [d.reason for d in dropped] == [reason]


@pytest.mark.parametrize("amount", ["1", "100", "0", "10,000", "000", ",000", "100,00", "90"])
def test_an_amount_must_be_a_whole_figure_on_the_line_not_a_piece_of_one(amount):
    kept, dropped = verify_rows([row(amount_text=amount)], TEXT)       # the line is "Sales 100,000 90,000"
    assert kept == [] and [d.reason for d in dropped] == ["bad_amount"]


def test_a_label_must_be_whole_words_on_the_line_not_a_piece_of_a_word():
    text = extract(make_pdf([["Account FY2024", "Payroll costs 30,000", "A further line of the statement text"]]))
    assert verify_rows([{"label": "Pay", "period_or_date": "FY2024", "amount_text": "30,000", "page": 1, "line": 2}], text)[0] == []
    assert verify_rows([{"label": "Payroll costs", "period_or_date": "FY2024", "amount_text": "30,000", "page": 1, "line": 2}], text)[0]


def test_a_whole_figure_next_to_other_figures_is_found():
    assert verify_rows([row(amount_text="90,000", period_or_date="FY2024")], TEXT)[0]


def test_a_section_heading_needs_only_its_label_and_a_blank_amount_is_never_filled_in():
    text = extract(make_pdf([BALANCE_LINES]))
    kept, _ = verify_rows([{"label": "ASSETS", "period_or_date": "", "amount_text": "", "page": 1, "line": 6}], text)
    assert [(r.label, r.amount) for r in kept] == [("ASSETS", "")]


def test_garbage_replies_are_handled_and_the_row_count_is_capped():
    assert verify_rows("nope", TEXT) == ([], []) and verify_rows(None, TEXT) == ([], [])
    kept, dropped = verify_rows([1, None, "x"], TEXT)
    assert kept == [] and len(dropped) == 3
    many = [row()] * 1000
    assert len(verify_rows(many, TEXT)[0]) == 400


# ---------------------------------------------------------------- accuracy milestone (2026-10-13): the amount must sit under its column

def test_an_amount_placed_under_the_other_period_on_its_line_is_dropped():
    """Found by the accuracy benchmark (PDF-period): the AI swapped the two years on "Payroll 20,000 30,000" and both
    figures are on the line, so the old check kept FY2024 = 20,000. The header line "Account FY2023 FY2024" fixes the order."""
    swapped = [row(label="Payroll", line=6, period_or_date="FY2023", amount_text="30,000"),
               row(label="Payroll", line=6, period_or_date="FY2024", amount_text="20,000")]
    kept, dropped = verify_rows(swapped, TEXT)
    assert kept == [] and [d.reason for d in dropped] == ["bad_column", "bad_column"]


def test_the_same_amount_in_both_columns_is_kept_for_either():
    text = extract(make_pdf([["Account FY2023 FY2024", "Rent 9,600 9,600", "A further line of the statement text"]]))
    rows = [{"label": "Rent", "period_or_date": p, "amount_text": "9,600", "page": 1, "line": 2} for p in ("FY2023", "FY2024")]
    assert len(verify_rows(rows, text)[0]) == 2


def test_when_the_column_order_cannot_be_found_a_line_with_two_figures_is_not_trusted():
    text = extract(make_pdf([["FY2023", "FY2024", "Payroll 20,000 30,000", "A further line of the statement text"]]))  # order unknown
    kept, dropped = verify_rows([{"label": "Payroll", "period_or_date": "FY2024", "amount_text": "30,000", "page": 1, "line": 3}], text)
    assert kept == [] and [d.reason for d in dropped] == ["bad_column"]
    single = extract(make_pdf([["FY2024", "Payroll 30,000", "A further line of the statement text"]]))  # one figure: nothing to confuse
    assert verify_rows([{"label": "Payroll", "period_or_date": "FY2024", "amount_text": "30,000", "page": 1, "line": 2}], single)[0]
