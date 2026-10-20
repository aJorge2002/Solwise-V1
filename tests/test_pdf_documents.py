"""PDFs read offline into validated tables (2026-10-19). Real PDF files throughout (built by pdf_layout_support or committed under
tests/fixtures/pdf); expected figures are written by hand from the fixture rows, never computed by the code under test.

OCR: this machine has no OCR engine. Tests marked MOCKED OCR use a fake engine that returns words with positions, to test the
integration around an engine (line building, budgets, low confidence, failures). They do NOT show that scans are read; the real path
without an engine is tested as it is."""
from decimal import Decimal

import pytest
from pdf_layout_support import (AR_COLUMNS, AR_ROWS, BALANCE_ROWS, CASHFLOW_ROWS, FIXTURES, PL_ROWS, Page, build_pdf, cells_for,
                                encrypted, scan_jpeg)

from gambit.balance.api import analyze_balance_sheet, to_dict
from gambit.crm_import.aging import analyze_aging, read_aging
from gambit.crm_import.cashflow import analyze_cashflow, read_cashflow
from gambit.pdf_import import ocr as ocr_module
from gambit.pdf_import.document import read_document, text_quality
from gambit.pdf_import.extract import PdfRefused
from gambit.pdf_import.ocr import OcrUnavailable, Word, engine_from, parse_tsv


def only(document, kind):
    found = [s for s in document.sections if s.kind == kind]
    assert len(found) == 1, [(s.title, s.kind) for s in document.sections]
    return found[0]


def balance_dates(section):
    view = to_dict(analyze_balance_sheet(section.data))
    assert view["status"] == "ready", view
    return {d["as_at"]: d for d in view["dates"]}


# ---------------------------------------------------------------- text PDFs, one statement each

def test_a_text_balance_sheet_is_read_with_positions_and_validated_by_its_own_arithmetic():
    doc = read_document(build_pdf([Page(cells_for(BALANCE_ROWS))]))
    section = only(doc, "balance")
    assert section.table.method == "layout" and section.validated
    assert "assets equal liabilities plus equity" in section.validation
    dates = balance_dates(section)
    # hand: 42,000 + 28,000 + 35,000 + 80,000 - 20,000 = 165,000 = 70,000 + 95,000
    assert dates["2026-09-30"]["metrics"]["total_assets"]["value"] == "165000.00"
    assert dates["2026-09-30"]["metrics"]["total_liabilities"]["value"] == "70000.00"
    assert dates["2025-09-30"]["metrics"]["total_assets"]["value"] == "154500.00"
    assert all(d["balance_check"] == "balanced" for d in dates.values())


def test_every_figure_keeps_its_page_and_line():
    doc = read_document(build_pdf([Page(cells_for(BALANCE_ROWS))]))
    cells = {(c.text, c.column): (c.page, c.line) for c in only(doc, "balance").table.cell_sources()}
    # "Business Checking" is the 8th line printed on page 1 (title rows count); its two figures sit under their own dates
    assert cells[("42,000", "30 Sep 2026")] == (1, 8)
    assert cells[("30,500", "30 Sep 2025")] == (1, 8)
    assert cells[("(20,000)", "30 Sep 2026")] == (1, 14)


def test_a_text_cash_flow_statement_is_read_and_reconciled():
    section = only(read_document(build_pdf([Page(cells_for(CASHFLOW_ROWS))])), "cashflow")
    assert section.validated
    months = {m["period"]: m for m in analyze_cashflow(read_cashflow(section.data))["months"]}
    # hand: 75,000 + 110,000 - 40,000 - 20,000 = 125,000
    assert months["2025"]["status"] == "balanced" and Decimal(months["2025"]["closing"]) == Decimal("125000")


def test_a_text_receivables_aging_report_is_read_and_its_total_row_checked():
    section = only(read_document(build_pdf([Page(cells_for(AR_ROWS, columns=AR_COLUMNS))])), "receivables")
    assert section.validated
    analysis = analyze_aging(read_aging(section.data))
    # hand: 1,500 + 250 + 1,400 = 3,150 owed; past due by the report's buckets 300 + 250 + 1,000 = 1,550
    assert analysis["outstanding"] == "3150.00" and analysis["overdue"]["amount"] == "1550.00"


def test_a_profit_and_loss_pdf_keeps_negatives_dashes_and_every_printed_figure_exactly():
    section = only(read_document(build_pdf([Page(cells_for(PL_ROWS))])), "pl")
    rows = {r[0]: r[1:] for r in section.table.rows}
    assert rows["Cost of goods sold"] == ("(168,000)", "(182,400)")
    assert rows["Marketing"] == ("(12,000)", "-")                 # a printed dash stays a dash; the P&L reader asks what it means
    assert rows["Account"] == ("FY2024", "FY2025")
    assert not section.validated   # the P&L reader still has questions (fiscal year end, the dash): it is never saved unasked


# ---------------------------------------------------------------- several statements, several pages

def test_several_statements_in_one_pdf_become_separate_tables_routed_by_content():
    doc = read_document(build_pdf([Page(cells_for(PL_ROWS)), Page(cells_for(BALANCE_ROWS)), Page(cells_for(CASHFLOW_ROWS))]))
    assert [(s.kind, s.pages) for s in doc.sections] == [("pl", (1,)), ("balance", (2,)), ("cashflow", (3,))]
    balance = only(doc, "balance")
    assert balance.table.rows[0][0] == "Harbor Supply LLC"   # the company name above a title goes with that title's statement
    assert balance.validated and only(doc, "cashflow").validated


def multipage_balance() -> bytes:
    header = [(40, 770, "Harbor Supply LLC  -  Confidential", "l")]
    first = cells_for(BALANCE_ROWS[:18]) + header + [(280, 30, "Page 1 of 2", "l")]
    columns = [("Account", "30 Sep 2026", "30 Sep 2025")]
    second = (cells_for([("Balance Sheet (continued)",)] + columns + BALANCE_ROWS[18:], top=740) + header
              + [(280, 30, "Page 2 of 2", "l")])
    return build_pdf([Page(first), Page(second)])


def test_a_table_split_across_pages_is_stitched_with_running_headers_footers_and_the_repeated_header_dropped():
    doc = read_document(multipage_balance())
    section = only(doc, "balance")
    assert section.pages == (1, 2) and section.validated
    texts = [r[0] for r in section.table.rows]
    assert texts.count("Account") == 1                    # the column headings printed again on page 2 are read once
    assert not any("Page" in t and "of 2" in t for t in texts)
    assert texts.count("Harbor Supply LLC - Confidential") <= 1
    assert doc.dropped_lines >= 3
    assert balance_dates(section)["2026-09-30"]["metrics"]["total_liabilities"]["value"] == "70000.00"


# ---------------------------------------------------------------- awkward PDFs

def test_a_page_with_rotated_text_is_read_without_positions_and_only_used_because_it_balances():
    doc = read_document(build_pdf([Page(cells_for(BALANCE_ROWS), rotated_text=True)]))
    assert doc.pages[0].status == "rotated"
    section = only(doc, "balance")
    assert section.table.method == "figures" and section.validated
    assert balance_dates(section)["2026-09-30"]["metrics"]["equity"]["value"] == "95000.00"


def test_rotated_text_that_does_not_add_up_is_not_used_at_all():
    rows = [r if r[0] != "TOTAL EQUITY" else ("TOTAL EQUITY", "96,000", "78,000") for r in BALANCE_ROWS]
    doc = read_document(build_pdf([Page(cells_for(rows), rotated_text=True)]))
    assert doc.sections == []      # without positions, only a reading the statement's own totals confirm is used


def test_a_garbled_text_layer_is_not_taken_for_text():
    doc = read_document(build_pdf([Page(cells_for(PL_ROWS), garbled=True)]))
    assert doc.sections == [] and doc.pages[0].status == "garbled"
    assert "not readable text" in doc.notes[0]
    assert text_quality("  " * 10) == "garbled" and text_quality("Sales 100 200 " * 5) == "good"


def test_an_encrypted_pdf_opens_only_when_it_has_no_password():
    plain = build_pdf([Page(cells_for(BALANCE_ROWS))])
    assert only(read_document(encrypted(plain, "")), "balance").validated
    with pytest.raises(PdfRefused) as refused:
        read_document(encrypted(plain, "secret"))
    assert refused.value.code == "encrypted"


@pytest.mark.parametrize("data, code", [(b"%PDF-1.4\n%garbage with no objects", "unreadable"), (b"not a pdf", "not_pdf"),
                                        (build_pdf([])[:200], "unreadable")])
def test_malformed_and_empty_pdfs_are_refused_in_plain_words(data, code):
    with pytest.raises(PdfRefused) as refused:
        read_document(data)
    assert refused.value.code in (code, "empty")


def test_a_pdf_with_figures_out_of_line_is_not_validated():
    rows = [r if r[0] != " Inventory" else (" Inventory", "35,000", "31,000") for r in BALANCE_ROWS]
    cells = [(x + (45 if text == "35,000" else 0), y, text, a) for x, y, text, a in cells_for(rows)]
    doc = read_document(build_pdf([Page(cells)]))
    for section in doc.sections:
        assert not section.validated   # a figure that drifted between columns breaks the arithmetic; nothing is repaired


# ---------------------------------------------------------------- scans: the real path on this server (no OCR engine)

def test_a_scanned_pdf_is_not_read_without_an_ocr_engine_and_says_so():
    doc = read_document((FIXTURES / "scanned_balance_sheet.pdf").read_bytes(), ocr=None)
    assert doc.sections == [] and doc.pages[0].status == "scan"
    assert "no OCR reader is installed" in doc.notes[0]


def test_a_mixed_pdf_reads_its_text_page_and_names_the_scanned_page_it_could_not_read():
    doc = read_document((FIXTURES / "mixed_text_and_scan.pdf").read_bytes(), ocr=None)
    assert [s.kind for s in doc.sections] == ["pl"] and doc.sections[0].pages == (1,)
    assert [p.number for p in doc.unread_pages] == [2]


def test_the_engine_is_off_when_not_installed_or_switched_off(tmp_path):
    assert engine_from({"GAMBIT_OCR": "off", "GAMBIT_TESSERACT_CMD": "tesseract"}) is None
    assert engine_from({"GAMBIT_TESSERACT_CMD": str(tmp_path / "no-such-program.exe"), "PATH": ""}) is None


def test_tesseract_tsv_output_is_parsed_into_words_with_boxes_and_confidence():
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
           "5\t1\t1\t1\t1\t1\t60\t100\t90\t20\t96.5\tCash\n5\t1\t1\t1\t1\t2\t700\t100\t60\t20\t71.0\t42,O00\n"
           "4\t1\t1\t1\t1\t0\t60\t100\t700\t20\t-1\t\n")
    words = parse_tsv(tsv)
    assert [(w.text, w.left, w.confidence) for w in words] == [("Cash", 60, 96.5), ("42,O00", 700, 71.0)]


# ---------------------------------------------------------------- MOCKED OCR: the integration around an engine

class FakeEngine:
    """MOCKED OCR. Returns the words a reader would see on the balance sheet scan, at pixel positions; nothing is recognised."""

    name = "fake"

    def __init__(self, rows, low=(), fail=False):
        self.rows, self.low, self.fail, self.calls = rows, set(low), fail, 0

    def words(self, image, timeout):
        self.calls += 1
        assert image.startswith(b"\xff\xd8")          # the page's JPEG, handed over as stored
        if self.fail:
            raise OcrUnavailable("reading the scan took too long")
        out = []
        for n, row in enumerate(self.rows, 1):
            label, values = row[0], row[1:]
            depth = len(label) - len(label.lstrip(" "))
            x = 60 + 30 * depth
            for word in label.split():
                out.append(Word(word, x, 40 * n, 12 * len(word), 20, 95.0, (1, 1, n)))
                x += 12 * len(word) + 12
            for right, value in zip((760, 960), values):
                if value:
                    out.append(Word(value, right - 12 * len(value), 40 * n, 12 * len(value), 20,
                                    60.0 if value in self.low else 95.0, (1, 1, n)))
        return out


def test_mocked_ocr_words_go_through_the_same_table_reading_and_checks():
    engine = FakeEngine(BALANCE_ROWS)
    doc = read_document((FIXTURES / "scanned_balance_sheet.pdf").read_bytes(), ocr=engine)
    section = only(doc, "balance")
    assert engine.calls == 1 and doc.pages[0].method == "ocr" and section.validated
    assert balance_dates(section)["2026-09-30"]["metrics"]["total_assets"]["value"] == "165000.00"
    boxes = dict(section.table.sources[7].boxes)   # every OCR word keeps its box on the page image
    assert "42,000" in boxes


def test_mocked_ocr_figures_read_with_low_confidence_are_listed_and_stop_automatic_saving():
    engine = FakeEngine(BALANCE_ROWS, low=("28,000",))
    section = only(read_document((FIXTURES / "low_quality_scan.pdf").read_bytes(), ocr=engine), "balance")
    assert not section.validated and section.low_confidence == ("28,000",)
    assert "low confidence" in section.validation


def test_mocked_ocr_failure_leaves_the_page_unread_with_the_reason():
    doc = read_document((FIXTURES / "scanned_balance_sheet.pdf").read_bytes(), ocr=FakeEngine(BALANCE_ROWS, fail=True))
    assert doc.sections == [] and "took too long" in doc.notes[0]


def test_mocked_ocr_reads_at_most_the_page_budget_and_names_the_rest(monkeypatch):
    monkeypatch.setattr("gambit.pdf_import.document.MAX_OCR_PAGES", 2)
    engine = FakeEngine(BALANCE_ROWS)
    pdf = build_pdf([Page(image=scan_jpeg()) for _ in range(4)])
    doc = read_document(pdf, ocr=engine)
    assert engine.calls == 2
    assert [p.status for p in doc.pages].count("skipped") == 2
    assert any("only 2 scanned pages" in n for n in doc.notes)


def test_a_page_with_both_a_text_layer_and_a_scan_is_read_once_from_its_text():
    engine = FakeEngine(BALANCE_ROWS)
    doc = read_document(build_pdf([Page(cells_for(BALANCE_ROWS))]), ocr=engine)
    assert engine.calls == 0 and doc.pages[0].method == "positions"


def test_ocr_module_never_shells_out_without_a_configured_engine(monkeypatch):
    calls = []
    monkeypatch.setattr(ocr_module.subprocess, "run", lambda *a, **k: calls.append(a))
    read_document((FIXTURES / "scanned_balance_sheet.pdf").read_bytes(), ocr=None)
    assert calls == []


# ---------------------------------------------------------------- sales and stock tables in PDFs

def _cells(rows, xs):
    import re as _re
    out, y = [], 740
    for row in rows:
        for x, value in zip(xs, row):
            if value:
                numeric = bool(_re.fullmatch(r"[\d,.]+", value))
                out.append((x + (60 if numeric else 0), y, value, "r" if numeric else "l"))
        y -= 14
    return out


SALES = [("Sales by Transaction",), ("Date", "Order", "Customer", "Product", "Qty", "Amount")] + [
    (f"2026-09-{d:02d}", f"#10{d:02d}", f"Customer {d % 4}", ["Latte", "Mocha", "Tea"][d % 3], str(1 + d % 3), f"{(1 + d % 3) * 4.5:.2f}")
    for d in range(1, 21)]


def test_a_sales_transaction_list_in_a_pdf_is_read_as_sales_with_names_kept_whole():
    section = only(read_document(build_pdf([Page(_cells(SALES, (40, 120, 180, 280, 390, 470)))])), "sales")
    assert section.table.rows[2] == ("2026-09-01", "#1001", "Customer 1", "Mocha", "2", "9.00")
    assert not section.validated   # a sales list has no printed totals to check it against: the owner sees it first


def test_a_stock_report_in_a_pdf_is_read_as_stock():
    rows = [("Stock on hand report",), ("SKU", "Description", "Qty on hand", "Unit cost")] + [
        (f"SKU-{n}", f"Item {n}", str(10 * n), f"{2.5 * n:.2f}") for n in range(1, 7)]
    section = only(read_document(build_pdf([Page(_cells(rows, (40, 120, 260, 360)))])), "stock")
    assert section.table.rows[2] == ("SKU-1", "Item 1", "10", "2.50")
