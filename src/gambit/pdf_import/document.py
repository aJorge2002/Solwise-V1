"""A PDF read offline into validated tables (2026-10-19). The PDF is a container: its pages are read, each statement in it becomes a
section, and each section goes through the same classifier and readers as a spreadsheet.

Per page, one source of text, never two (so nothing is read twice):
- the text layer in layout mode, when it is usable (enough characters, mostly real words and figures);
- the text layer without positions, when layout mode loses it (text drawn rotated on the page);
- OCR of the page's scanned image, when the page has no usable text and an OCR engine is installed (bounded: pages, seconds);
- otherwise the page is not read, and the owner is told which pages and why.

A section is accepted only through its reader; it is "validated" (may be saved with no question) only when the statement's own
arithmetic checks the reading: a balance sheet balances and its printed totals match, a cash flow adds up, a profit and loss's printed
totals match its lines, an aging report's total row matches its rows, a sales file passes its arithmetic proof. Text being extracted
is never enough. Nothing is logged about the content."""

from __future__ import annotations

import io
import re
from decimal import Decimal
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field

from gambit.pdf_import.extract import MAX_BYTES, PdfRefused
from gambit.pdf_import.ocr import LOW_CONFIDENCE, MAX_OCR_PAGES, PAGE_TIMEOUT_SECONDS, TOTAL_SECONDS, OcrEngine, OcrUnavailable, Word, page_image
from gambit.pdf_import.positions import lines_of, oriented
from gambit.pdf_import.tables import SourceLine, Table, drop_running_lines, figures_table, layout_table, sections

MAX_PAGES = 40
MIN_PAGE_CHARS = 20
GOOD_WORD_SHARE = 0.6
ALIGNED_ENOUGH = 0.9
_WORDLIKE = re.compile(r"^[\"'(\[]*[A-Za-z][A-Za-z'&.,:;/\-]*[)\]\"'.,:;]*$|^[-+(]?[$£€]?\d[\d,.]*\)?%?[.,;:]?$|^[-–—&/%$£€#:()*.,]+$")


@dataclass(slots=True)
class PageRead:
    number: int
    lines: list[SourceLine]
    method: str            # "layout" | "plain" | "ocr" | "none"
    status: str            # "text" | "rotated" | "ocr" | "scan" | "garbled" | "skipped"
    note: str = ""


@dataclass(slots=True)
class PdfSection:
    title: str
    kind: str | None
    table: Table
    pages: tuple[int, ...]
    validated: bool
    validation: str                 # plain words: what was checked, or why it could not be
    low_confidence: tuple[str, ...] = ()
    reason: str = ""                # how the kind was decided (gambit.classify reason)

    @property
    def data(self) -> bytes:
        return self.table.csv_bytes()


@dataclass(slots=True)
class PdfDocument:
    pages: list[PageRead]
    sections: list[PdfSection] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    dropped_lines: int = 0

    @property
    def unread_pages(self) -> list[PageRead]:
        return [p for p in self.pages if p.method == "none"]

    @property
    def readable(self) -> list[PdfSection]:
        return [s for s in self.sections if s.kind is not None]


def word_share(text: str) -> float:
    words = text.split()
    if not words:
        return 0.0
    return sum(1 for w in words if _WORDLIKE.match(w)) / len(words)


def text_quality(text: str) -> str:
    """'good', 'empty' (a scan, or nothing on the page) or 'garbled' (a text layer that is not real text: missing font maps,
    private-use glyphs, replacement characters)."""
    visible = [c for c in text if not c.isspace()]
    if len(visible) < MIN_PAGE_CHARS:
        return "empty"
    odd = sum(1 for c in visible if c == "�" or unicodedata.category(c) in ("Co", "Cc", "Cs", "Cn"))
    if odd / len(visible) > 0.05 or "(cid:" in text or word_share(text) < GOOD_WORD_SHARE:
        return "garbled"
    return "good"


def _lines(page: int, text: str, method: str) -> list[SourceLine]:
    out, number = [], 0
    for raw in text.splitlines():
        if not raw.strip():
            continue
        number += 1
        out.append(SourceLine(page, number, raw.rstrip(), method))
    return out


def ocr_lines(page: int, words: list[Word]) -> list[SourceLine]:
    """Engine words -> lines with their words placed by position (so the layout method finds the columns), keeping each word's box
    and listing figures read below the confidence floor."""
    if not words:
        return []
    widths = sorted(w.width / max(len(w.text), 1) for w in words if w.text)
    char = max(widths[len(widths) // 2], 1.0)
    grouped: dict[tuple[int, int, int], list[Word]] = {}
    for w in words:
        grouped.setdefault(w.line_key, []).append(w)
    ordered = sorted(grouped.values(), key=lambda ws: (min(w.top for w in ws), min(w.left for w in ws)))
    out = []
    for number, ws in enumerate(ordered, 1):
        ws.sort(key=lambda w: w.left)
        phrases: list[list] = []   # [left, right, text]: words closer than about one and a half characters are one phrase
        for w in ws:
            if phrases and w.left - phrases[-1][1] < 1.5 * char:
                phrases[-1][1] = w.left + w.width
                phrases[-1][2] += " " + w.text
            else:
                phrases.append([w.left, w.left + w.width, w.text])
        low = tuple(w.text for w in ws if w.confidence < LOW_CONFIDENCE and re.search(r"\d", w.text))
        out.append(SourceLine(page, number, "   ".join(p[2] for p in phrases), "ocr",
                              tuple((w.text, (w.left, w.top, w.width, w.height)) for w in ws), low,
                              tuple((float(a), float(b), t, True) for a, b, t in phrases)))
    return out


def _open(data: bytes):
    if not data.startswith(b"%PDF"):
        raise PdfRefused("not_pdf", "That file is not a PDF.")
    if len(data) > MAX_BYTES:
        raise PdfRefused("too_large", f"That PDF is larger than {MAX_BYTES // (1024 * 1024)} MB. Upload only the pages you need.")
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError:
        raise PdfRefused("unavailable", "Reading PDFs is not available on this server. Export a CSV or Excel file instead.") from None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                opened = reader.decrypt("")    # many exported PDFs are encrypted with an empty password (printing allowed, editing not)
            except Exception:
                opened = 0
            if not opened:
                raise PdfRefused("encrypted", "That PDF is password protected. Save an unprotected copy and upload that.")
        count = len(reader.pages)
    except PdfRefused:
        raise
    except (PyPdfError, ValueError, OSError, KeyError, TypeError, RecursionError, AttributeError):
        raise PdfRefused("unreadable", "That PDF could not be read. Save it again, or export a CSV or Excel file instead.") from None
    if count == 0:
        raise PdfRefused("empty", "That PDF has no pages.")
    if count > MAX_PAGES:
        raise PdfRefused("too_many_pages", f"That PDF has more than {MAX_PAGES} pages. Upload only the pages with the statement.")
    return reader


def _safe_text(page, **kwargs) -> str:
    try:
        return page.extract_text(**kwargs) or ""
    except Exception:   # a damaged content stream on one page never stops the others
        return ""


def read_pages(data: bytes, *, ocr: OcrEngine | None = None, clock: Callable[[], float] = time.monotonic) -> list[PageRead]:
    reader = _open(data)
    started = clock()
    ocr_used = 0
    pages: list[PageRead] = []
    for number, page in enumerate(reader.pages, 1):
        found = oriented(page)
        if found is not None and found[0]:
            phrase_lines = lines_of(found[0])
            text = "\n".join("   ".join(p.text for p in line) for line in phrase_lines)
            if text_quality(text) == "good":
                lines = [SourceLine(number, i, "   ".join(p.text for p in line), "positions",
                                    cells=tuple((p.x0, p.x1, p.text, p.measured) for p in line)) for i, line in enumerate(phrase_lines, 1)]
                if found[1] == "right":
                    pages.append(PageRead(number, lines, "positions", "text"))
                else:
                    pages.append(PageRead(number, lines, "positions", "rotated", "the text on this page is rotated; it was turned upright"))
                continue
        layout = _safe_text(page, extraction_mode="layout", layout_mode_space_vertically=False)
        quality = text_quality(layout)
        if quality == "good":
            pages.append(PageRead(number, _lines(number, layout, "layout"), "layout", "text"))
            continue
        plain = _safe_text(page)
        if text_quality(plain) == "good":
            pages.append(PageRead(number, _lines(number, plain, "plain"), "plain", "rotated",
                                  "the text on this page is rotated, so it was read without column positions"))
            continue
        status = "garbled" if "garbled" in (quality, text_quality(plain)) else "scan"
        if ocr is None:
            why = ("its text layer is not readable text" if status == "garbled" else "it is a scanned image") + \
                  " and no OCR reader is installed on this server"
            pages.append(PageRead(number, [], "none", status, why))
            continue
        if ocr_used >= MAX_OCR_PAGES or clock() - started > TOTAL_SECONDS:
            pages.append(PageRead(number, [], "none", "skipped", f"only {MAX_OCR_PAGES} scanned pages are read per upload"))
            continue
        try:
            ocr_used += 1
            words = ocr.words(page_image(page), PAGE_TIMEOUT_SECONDS)
        except OcrUnavailable as failed:
            pages.append(PageRead(number, [], "none", status, failed.reason))
            continue
        lines = ocr_lines(number, words)
        if not lines:
            pages.append(PageRead(number, [], "none", status, "OCR found no text on this page"))
            continue
        pages.append(PageRead(number, lines, "ocr", "ocr", "read from the scanned image (OCR)"))
    return pages


def validate(kind: str, data: bytes) -> tuple[bool, str]:
    """Whether the statement's own arithmetic checks this reading, in plain words. Never changes a figure."""
    try:
        if kind == "balance":
            from gambit.balance.api import analyze_balance_sheet
            from gambit.balance.model import BalanceOptions
            # the currency never changes the arithmetic: a file that does not name one is still checked (and asked about later)
            result = analyze_balance_sheet(data, BalanceOptions(currency="USD"))
            if result.currency is None or result.status == "needs_clarification":
                result = analyze_balance_sheet(data)
            if result.status != "ready" or not result.dates:
                return False, "the balance sheet could not be read completely"
            if any(d.balance_check != "balanced" for d in result.dates):
                return False, "it does not balance on every date, or a line is unknown"
            if any(i.code == "TOTAL_MISMATCH" for i in result.issues):
                return False, "a printed total does not match its lines"
            return True, "assets equal liabilities plus equity on every date"
        if kind == "cashflow":
            from gambit.crm_import.cashflow import analyze_cashflow, read_cashflow
            result = read_cashflow(data)
            months = analyze_cashflow(result)["months"] if result.status == "ready" else []
            if months and all(m["status"] in ("balanced", "partial_check") for m in months):
                return True, "every period adds up"
            return False, "not every period adds up, or a figure is missing"
        if kind in ("receivables", "payables"):
            from gambit.crm_import.aging import analyze_aging, read_aging
            result = read_aging(data)
            if result.status != "ready":
                return False, "the aging report could not be read completely"
            analysis = analyze_aging(result)
            if analysis["total_row"]["status"] == "agrees" and not [f for f in analysis["flags"] if "mismatch" in f["code"]]:
                return True, "its total row matches its rows"
            return False, "its total row is missing or does not match its rows"
        if kind == "pl":
            from gambit.books.report import analyze_csv
            from gambit.books_import import ImportOptions, import_statement
            imported = import_statement(data, ImportOptions(currency="USD", unit_scale=1))
            if not imported.ready or imported.canonical_csv is None:
                return False, "the profit and loss needs answers before it can be checked"
            checks = [m for m in analyze_csv(imported.canonical_csv).metrics if m.formula_id.startswith("reconciliation_check")]
            if checks and all(m.status.value == "ok" and m.value is True for m in checks):
                return True, "its printed totals match its lines"
            if checks:
                return False, "a printed total does not match its lines"
            return False, "it has no printed totals to check the reading against"
        if kind == "sales":
            from gambit.sales_import import SalesOptions
            from gambit.sales_import.proof import ARITHMETIC
            from gambit.sales_import.reader import import_sales
            result = import_sales(data, SalesOptions())
            sums = [c for c in result.checks if c.name in ARITHMETIC]
            if result.status.value == "ready" and sums and all(c.passed for c in sums):
                return True, "its figures pass the sales arithmetic checks"
            return False, "its figures could not be checked against each other"
        if kind == "stock":
            from datetime import date as _date
            from gambit.crm_import.stock import analyze_stock, read_stock
            result = read_stock(data)
            check = analyze_stock(result, _date.today()).get("total_row") if result.status == "ready" else None
            if check and check.get("difference") is not None and Decimal(check["difference"]) == 0:
                return True, "its printed total matches its lines"
            return False, "it has no printed total that matches its lines"
    except Exception:   # a reader failing on an odd table is "not validated", never a crash
        return False, "the reading could not be checked"
    return False, "this kind of document has no arithmetic to check it against"


def read_document(data: bytes, *, ocr: OcrEngine | None = None, filename: str | None = None,
                  clock: Callable[[], float] = time.monotonic) -> PdfDocument:
    """Read every page, cut the statements apart and route each through the shared classifier. Raises PdfRefused for a file that
    cannot be opened at all; a document with no readable section comes back with ``readable == []`` and its page notes."""
    from gambit.classify import classify_table
    pages = read_pages(data, ocr=ocr, clock=clock)
    document = PdfDocument(pages)
    for page in pages:
        if page.method == "none":
            document.notes.append(f"Page {page.number} was not read: {page.note}.")
        elif page.method in ("plain", "ocr") or page.status == "rotated":
            document.notes.append(f"Page {page.number}: {page.note}.")
    kept, dropped = drop_running_lines([p.lines for p in pages])
    document.dropped_lines = len(dropped)
    if dropped:
        document.notes.append(f"{len(dropped)} repeated page header, footer or page-number line{'s were' if len(dropped) != 1 else ' was'} left out.")
    for section in sections(kept):
        rotated = any(x.method == "plain" for x in section.lines)
        table = None if rotated else layout_table(section)
        if table is None or table.aligned < ALIGNED_ENOUGH:
            fallback = figures_table(section)
            if fallback is not None:
                table = fallback
        if table is None:
            continue
        found = classify_table(table.csv_bytes(), filename=section.title or filename)
        kind = found.kind
        low = tuple(w for x in table.sources for w in x.low_confidence)
        validated, why = validate(kind, table.csv_bytes()) if kind else (False, "Solwise could not tell what this table is")
        if low:
            validated, why = False, f"{len(low)} figure{'s' if len(low) != 1 else ''} read from the scan with low confidence"
        if table.method == "figures" and not validated:
            continue   # the second method is only used when the statement's own arithmetic proves it
        pages_of = tuple(sorted({x.page for x in table.sources}))
        document.sections.append(PdfSection(section.title, kind, table, pages_of, validated, why, low, found.reason))
    return document
