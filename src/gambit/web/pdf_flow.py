"""PDF upload (design: .kiro/specs/solwise-pdf-upload/design.md; offline reading added 2026-10-19).

First, offline (``gambit.pdf_import.document``): every page's text is read with its position (or by OCR when a page is a scan and an OCR
engine is installed), each statement in the PDF becomes its own table, and each table goes to the same classifier and readers as a
spreadsheet. A table is saved with no question only when the statement's own arithmetic checks the reading; otherwise its check page
shows every figure with its page and line.

Only when nothing in the PDF can be read offline does the AI path apply: the PDF is held as its masked text, nothing is sent until the
owner ticks the box, the AI proposes rows, ``verify`` keeps only those found word for word at the place they cite, and the verified
rows go through the same readers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from flask import g, make_response, redirect, render_template, url_for

from gambit.assumptions import Assumption
from gambit.pdf_import import ai_read
from gambit.pdf_import.document import PdfDocument, PdfSection, read_document as read_pdf_document
from gambit.pdf_import.extract import PdfRefused, PdfText, extract
from gambit.pdf_import.ocr import engine_from as ocr_engine
from gambit.pdf_import.grid import Source, build_balance, build_pl
from gambit.pdf_import.mask import mask
from gambit.pdf_import.verify import verify_rows
from gambit.research import groq

PREVIEW_CHARS = 12_000
KIND_NAMES = {"profit_and_loss": "profit and loss", "balance_sheet": "balance sheet"}


@dataclass(frozen=True)
class PdfHeld:
    """What the held upload remembers about its PDF: the masked text (never the PDF) and, once read, where each figure came from."""

    text: PdfText | None
    sources: tuple[Source, ...] = ()
    dropped: int = 0
    kind: str = ""
    method: str = "ai"            # "ai" | "text" (read offline from the text layer) | "ocr" (read offline from a scan)
    validated: bool = False       # the statement's own arithmetic checks the offline reading (may be saved with no question)
    validation: str = ""          # what was checked, or why it could not be, in plain words
    pages: tuple[int, ...] = ()
    unread: tuple[str, ...] = ()  # "Page 2: it is a scanned image and no OCR reader is installed on this server"


@dataclass(frozen=True)
class PdfPart:
    """One statement read offline from an uploaded PDF, handed to upload intake like one sheet of a workbook."""

    document: PdfDocument
    section: PdfSection
    index: int

    @property
    def label(self) -> str:
        pages = ", ".join(str(p) for p in self.section.pages)
        return f"{self.section.title or 'table'}, page{'s' if len(self.section.pages) != 1 else ''} {pages}"


def scanned_message() -> str:
    """What to say about a PDF whose pages are pictures, depending on whether this server can read scans at all."""
    if ocr_engine() is None:
        return ("That PDF is a scan (a picture of the page, with no text to copy). Reading scans needs an OCR reader, which is not "
                "installed on this server, so nothing was read. Export a CSV or Excel file, or a PDF saved from your accounting software.")
    return ("That PDF is a scan. Solwise read it with OCR but could not find a statement it can check in it, so nothing was used. "
            "Export a CSV or Excel file, or a PDF saved from your accounting software.")


def unreadable_message(raw: bytes) -> str | None:
    """When no page of the PDF has usable text (scans with no OCR, or text layers that are not real text), what to tell the owner;
    None when some page has text (the AI path may then be offered)."""
    try:
        document = read_document(raw)
    except PdfRefused:
        return None   # extract() explains it in its own words
    pages = document.pages
    if not pages or any(p.method != "none" for p in pages):
        return None
    if all(p.status == "scan" for p in pages):
        return scanned_message()
    reasons = " ".join(f"Page {p.number}: {p.note}." for p in pages[:6])
    return ("Solwise could not find readable text in that PDF, so nothing was read and nothing was sent anywhere. " + reasons +
            " Export a CSV or Excel file, or save the PDF again from your accounting software.")


def read_document(raw: bytes, filename: str | None = None) -> PdfDocument:
    """The PDF read offline (raises PdfRefused when it cannot be opened). OCR is used only when an engine is installed."""
    return read_pdf_document(raw, ocr=ocr_engine(), filename=filename)


def section_sources(section: PdfSection) -> tuple[Source, ...]:
    """Every figure of an offline-read table with the page and line it was copied from."""
    labels = {(s.page, s.line): row[0] for row, s in zip(section.table.rows, section.table.sources)}
    return tuple(Source(labels.get((c.page, c.line), ""), c.column, c.text, f"page {c.page}, line {c.line}")
                 for c in section.table.cell_sources())


def row_map(section: PdfSection) -> str:
    """'rows 1-16: page 1, lines 1-16; rows 17-40: page 2, lines 3-26': where every row of the table came from, in ranges."""
    parts: list[list[int]] = []   # [first row, last row, page, first line, last line]
    for number, source in enumerate(section.table.sources, 1):
        if parts and parts[-1][2] == source.page and parts[-1][4] + 1 == source.line and parts[-1][1] + 1 == number:
            parts[-1][1], parts[-1][4] = number, source.line
        else:
            parts.append([number, number, source.page, source.line, source.line])
    def span(a: int, b: int, word: str) -> str:
        return f"{word} {a}" if a == b else f"{word}s {a}-{b}"
    return "; ".join(f"{span(a, b, 'row')}: page {p}, {span(c, d, 'line')}" for a, b, p, c, d in parts)


def section_notes(document: PdfDocument, section: PdfSection) -> tuple[Assumption, ...]:
    """What the report says about how this PDF table was read: the method and its check, where every row came from, and any pages
    of the PDF that were not read (a partial reading is never shown as complete)."""
    how = "from the scanned page by OCR" if section.table.sources and section.table.sources[0].method == "ocr" else \
          "from the PDF's text, with no AI"
    pages = ", ".join(str(p) for p in section.pages)
    checked = (f"Checked: {section.validation}." if section.validated else
               f"Not checked against the statement's own totals ({section.validation}); compare the figures with your PDF.")
    notes = [Assumption("note:pdf", "Read from your PDF", "read", f"Page{'s' if len(section.pages) != 1 else ''} {pages}, read {how}. "
                        f"{checked} Where each row came from: {row_map(section)}.", ())]
    if section.low_confidence:
        notes.append(Assumption("note:ocr", "Figures read with low confidence", "read",
                                "These figures were read from the scan with low confidence and were not corrected: "
                                + ", ".join(section.low_confidence[:12]) + ". Check them against the page.", ()))
    skipped = [p for p in document.pages if p.method == "none"]
    if skipped:
        notes.append(Assumption("note:pdf_pages", "Pages not read", "read", " ".join(
            f"Page {p.number}: {p.note}." for p in skipped[:10]) + " Anything on those pages is not in this report.", ()))
    return tuple(notes)


def prepare(raw: bytes) -> PdfText:
    """Extract and mask. Raises PdfRefused with a plain message."""
    return mask(extract(raw))


class PdfFlow:
    def __init__(self, *, held: Callable[[], Any], ledger: Callable[[], Any], client_factory: Callable[[], Any],
                 environ: Callable[[], Any], pricing: Any, limits: Any, ensure_csrf: Callable[[], str], balance: Any) -> None:
        self.held, self.ledger, self.client_factory, self.environ = held, ledger, client_factory, environ
        self.pricing, self.limits, self.ensure_csrf, self.balance = pricing, limits, ensure_csrf, balance

    def hold(self, owner_id: str, upload_id: str, text: PdfText) -> None:
        self.held().update_fields(owner_id, upload_id, kind="pdf", pdf=PdfHeld(text))

    def available(self) -> bool:
        return bool(groq.api_key_from(self.environ()))

    def render_check(self, record: Any, status: int = 200, error: str | None = None) -> Any:
        self.ensure_csrf()
        held = record.pdf
        preview = held.text.numbered()
        worst = self.pricing.cost_micro((len(ai_read.SYSTEM) + len(preview)) // 3 + 1500, ai_read.MAX_OUTPUT_TOKENS)
        html = render_template(
            "check_pdf.html", page="financials", record=record, pages=len(held.text.pages), chars=held.text.chars,
            preview=preview[:PREVIEW_CHARS], truncated=len(preview) > PREVIEW_CHARS, available=self.available(),
            credits=ai_read.CREDITS, max_cost=f"{worst / 1_000_000:.3f}", error=error,
            held_until=self.held().remaining_seconds(record))
        return make_response(html, status)

    def read(self, record: Any, consent: bool) -> Any:
        if not consent:
            return self.render_check(record, 400, "Tick the box to send this text to Groq, an AI provider. Nothing was sent.")
        key = groq.api_key_from(self.environ())
        factory = self.client_factory()
        client = factory(key) if key and factory is not None else (groq.GroqClient(key) if key else None)
        held: PdfHeld = record.pdf
        outcome = ai_read.read(held.text, owner_id=g.user.id, client=client, ledger=self.ledger(), pricing=self.pricing,
                               limits=self.limits)
        if outcome.state != "read":
            return self.render_check(record, 400 if outcome.state == "wrong_kind" else 200, outcome.message)
        kept, dropped = verify_rows(outcome.rows, held.text)
        if not any(row.amount for row in kept):
            return self.render_check(record, 422, "None of the figures the AI found could be confirmed in the PDF text, so "
                                                   "nothing was used. Upload a CSV or Excel file instead.")
        build = build_balance if outcome.kind == "balance_sheet" else build_pl
        data, sources = build(kept)
        new_kind = "balance" if outcome.kind == "balance_sheet" else "pl"
        self.held().switch_sheet(g.user.id, record.upload_id, data=data, sheet_index=0, kind=new_kind)
        self.held().update_fields(g.user.id, record.upload_id,
                                  pdf=PdfHeld(held.text, tuple(sources), len(dropped), outcome.kind))
        if new_kind == "balance":
            self.balance.hold_options(g.user.id, record.upload_id)
        return redirect(url_for("financial_check", upload_id=record.upload_id))
