"""Zero-input import (2026-10-15, owner decision): save the report as soon as the file reads with no question left and the
Python check raises nothing, then open the report. Anything less opens today's check page. The AI second check is not run
here (it stays a button); the report is labelled "Python check only".

One switch: ``GAMBIT_AUTO_SAVE`` (default on). Off, every upload opens its check page as before, and the P&L units default
and the automatic AI column suggestion are off too."""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import fields, replace
from typing import Any

from flask import g, session

from gambit.assumptions import Assumption, to_json
from gambit.balance.api import analyze_balance_sheet
from gambit.crm_import import stock
from gambit.books_import.contracts import ImportLimits
from gambit.books_import.grid import read_grid
from gambit.sales_import.contacts import looks_like_contact
from gambit.sales_import.contracts import SalesLimits
from gambit.sales_import.reader import read_sales_grid
from gambit.review.model import label, open_concerns
from gambit.sales_import.ai_suggest import Suggestion

log = logging.getLogger(__name__)

AUTO_KINDS = frozenset({"sales", "pl", "balance", "cashflow", "pipeline", "targets", "stock", "receivables", "payables"})
DOC_AUTO_KINDS = frozenset({"cashflow", "pipeline", "targets", "stock", "receivables", "payables"})   # saved through DocsFlow
SAVED_NOTICE = "Saved. Solwise read this file on its own. “How we read your file” on this page shows what it assumed."
NOTICE_KEY = "fin_notice"   # the same session slot the P&L report's set_notice uses, so one mechanism serves every report


def auto_on(environ: Mapping[str, str] | None) -> bool:
    """On unless GAMBIT_AUTO_SAVE=off. A live server passes no mapping: the real environment is read."""
    source = environ if environ is not None else os.environ
    return str(source.get("GAMBIT_AUTO_SAVE", "on")).strip().lower() != "off"


def take_notice(report_id: str) -> dict[str, str] | None:
    """The one-time notice stored for this report (popped), or None. For report views that had no notice of their own."""
    stored = session.get(NOTICE_KEY)
    if isinstance(stored, dict) and stored.get("report_id") == report_id:
        session.pop(NOTICE_KEY, None)
        return stored
    return None


def blank_columns(data: bytes, columns: frozenset[int]) -> bytes:
    """The cells with every cell of ``columns`` (contact details) blank, on every row, headings included."""
    if not columns:
        return data
    # Use the same bounded parser as the sales reader: column numbers must mean the same thing
    # for comma, semicolon, tab and pipe files, including Windows-1252 exports.
    grid = read_sales_grid(data)
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(
        [["" if i in columns else c for i, c in enumerate(row)] for row in grid.rows])
    return out.getvalue().encode("utf-8")


# Full headings only: a company or address containing "Street" is not a column heading.
_SOURCE_CONTACT_HEADING = re.compile(
    r"(?:(?:billing|shipping|customer|contact|primary|secondary|work|home|business)\s+)*"
    r"(?:e-?mail(?:\s+address)?|(?:phone|mobile|telephone)(?:\s+(?:number|no\.?|#))?|"
    r"address(?:\s+[12])?|street(?:\s+address)?|zip(?:\s+code)?|postal\s+code|postcode|"
    r"(?:(?:credit|debit)\s+)?card\s+(?:number|last(?:\s+4)?)|last\s+4|pan)\s*:?",
    re.IGNORECASE,
)


def redact_source(data: bytes, columns: frozenset[int] = frozenset()) -> bytes:
    """Remove contact cells for every saved file kind without moving its financial columns.

    Unlabelled decimal strings stay numbers: a ten-digit amount cannot be distinguished from an
    unformatted phone. Explicit contact headings still remove those values with their whole column.
    """
    limits = SalesLimits()
    grid = read_grid(data, ImportLimits(max_bytes=limits.max_bytes, max_rows=limits.max_data_rows + 100,
                                     max_columns=128, max_field_chars=limits.max_field_chars,
                                     max_cells=(limits.max_data_rows + 100) * 128,
                                     header_scan_rows=limits.header_scan_rows))
    found = set(columns)
    for row in grid.rows[:limits.header_scan_rows]:
        # Financial labels occupy column zero; sales can explicitly identify a contact column there.
        found.update(i for i, cell in enumerate(row)
                     if i > 0 and _SOURCE_CONTACT_HEADING.fullmatch(cell.strip()))
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows([
        ["" if i in found or (not cell.strip().isdecimal() and looks_like_contact(cell)) else cell
         for i, cell in enumerate(row)] for row in grid.rows])
    return out.getvalue().encode("utf-8")


def source_cells(record: Any, columns: frozenset[int] = frozenset()) -> bytes:
    """The cells kept with a saved report. A stock report keeps only its headings and recognised columns (never title rows or Notes)."""
    data = stock.redact_cells(record.data) if record.kind == "stock" else record.data
    return redact_source(data, columns)


def _material_doubt(record: Any) -> bool:
    """A default requiring confirmation. Sales reports offer a card; other kinds still use the check page."""
    return any(getattr(a, "confirm", False) for a in record.assumptions)


def report_id_from(response: Any) -> str | None:
    """The report id a save path redirected to, or None when it did not redirect to a report (a check page re-rendered)."""
    if getattr(response, "status_code", 0) not in (302, 303):
        return None
    location = response.headers.get("Location", "")
    path = location.split("?")[0].split("#")[0].rstrip("/")
    if not path or "/check/" in path or "/" not in path:
        return None
    return path.rsplit("/", 1)[1] or None


class AutoSave:
    def __init__(self, *, environ: Callable[[], Mapping[str, str] | None], held: Callable[[], Any], sales: Any, balance: Any,
                 docs: Any, review: Any, save_pl: Callable[..., Any], pl_ready: Callable[[Any], bool], sources: Callable[[], Any],
                 set_notice: Callable[[str, str, str], None]) -> None:
        self.environ, self.held, self.sales, self.balance, self.docs, self.review = environ, held, sales, balance, docs, review
        self.save_pl, self.pl_ready, self.sources, self.set_notice = save_pl, pl_ready, sources, set_notice

    def run(self, record: Any) -> Any | None:
        """A redirect to the saved report, or None: show the check page as today."""
        if (not auto_on(self.environ()) or record.kind not in AUTO_KINDS
                or (record.pdf is not None and not getattr(record.pdf, "validated", False)) or self._flow(record.kind) is None):
            # 2026-10-19: a PDF reading saves on its own only when it was read offline AND the statement's own arithmetic checks
            # it (pdf_import.document.validate); an AI reading, or an unchecked one, always waits for the owner on the check page.
            return None
        contact: frozenset[int] = frozenset()
        duplicate = None
        if record.kind == "sales":
            original = record
            read = self.sales.auto_read(record)
            if not read.ready:
                return None
            if any(a.confirm and not a.choices for a in read.record.assumptions):
                self._restore(original, read.record)
                return None  # every saved doubt needs an actionable card
            record = read.record
            result = self.sales.result(record)
            duplicate, overlaps = self.sales.saved_state(record, result)
            if not duplicate and overlaps and record.overlap_choice is None:
                previous = overlaps[-1]
                overlap = Assumption("overlap", "These dates overlap an earlier upload. What should we keep?", "keep_both",
                                     "Each report uses its own upload. Your dashboard uses the newest upload.",
                                     (("keep_both", "Keep both"),
                                      (f"replace:{previous.upload_id}", f"Replace the earlier upload from {previous.date_from} to {previous.date_to}")),
                                     confirm=True)
                record = replace(record, assumptions=tuple(a for a in record.assumptions if a.id != "overlap") + (overlap,))
            # Keep the complete reading available if anything fails after the report write.
            self.held().update_fields(g.user.id, record.upload_id, assumptions=record.assumptions)
            contact = frozenset(result.contact_columns)
        elif record.kind == "pl" and not self.pl_ready(record):
            return None   # categories (and any other P&L question) cannot be defaulted safely: the check page asks
        if record.kind == "balance":
            result = analyze_balance_sheet(record.data, self.balance.options(record))
            merged = {a.id: a for a in record.assumptions}
            merged.update({a.id: a for a in result.assumptions})
            record = replace(record, assumptions=tuple(merged.values()))
        if record.kind != "sales" and _material_doubt(record):
            return None
        facts, concerns = self.review.python_layer(record)
        if facts is None:
            return None   # layer 1 is not ready: the check page explains what is missing
        state = self.review.state(record, facts)
        if self.review.required() and self.review.ai_possible() and state.status == "not_run" and not concerns:
            # 2026-10-17 (owner): the AI second check runs on its own when the file is saved on its own, within the
            # allowance (it uses its usual credit). A concern stops the save for the owner to decide on the check page;
            # if it cannot run (no allowance, AI busy), the file is saved as "Python check only", as before.
            self.review.run(g.user.id, record)
            reviewed = self.held().get(g.user.id, record.upload_id)
            if reviewed is not None:
                record = replace(record, review=reviewed.review)
                state = self.review.state(record, facts)
        if open_concerns(state, concerns):
            return None
        checks = label(state, self.review.ai_possible()) if self.review.required() else None
        response = self._save(record, checks)
        report_id = report_id_from(response)
        if report_id is None:
            return None
        try:
            existing = self.sources().get(g.user.id, record.kind, report_id)
            if existing is not None and report_id == duplicate and not record.replaces:
                # Reopening the same upload must not reset choices already confirmed on its report.
                self.held().discard(g.user.id, record.upload_id)
                return response
            self.sources().save(g.user.id, record.kind, report_id, filename=record.filename or "", sheet_index=record.sheet_index,
                                data=source_cells(record, contact), options_json=self.saved_options(record, label(state, self.review.ai_possible())),
                                assumptions_json=to_json(record.assumptions))
        except Exception:
            log.warning("Keeping the cells behind an automatically saved report failed")   # no file content in the log
            if record.kind == "sales" and _material_doubt(record):
                # A material default cannot open without its question card. The held file has not been
                # discarded, so the same owner/batch/options remain available on the check page.
                if report_id != duplicate:
                    self.sales.store().delete_upload(g.user.id, report_id)
                self.held().update_fields(g.user.id, record.upload_id, notice=(
                    "Solwise could not keep the choices behind this report. Please check the reading before saving."))
                return None
        location = response.headers.get("Location", "")
        stored = session.get(NOTICE_KEY)
        already = "again=1" in location or (isinstance(stored, dict) and stored.get("report_id") == report_id)
        if not already:   # the same file again keeps the existing "already analysed" notice, which says what happened
            self.set_notice(report_id, "info", SAVED_NOTICE)
        if record.kind == "sales":
            self.held().discard(g.user.id, record.upload_id)
        return response

    def _restore(self, original: Any, read: Any) -> None:
        """Put the held file back as it was before the automatic read, so today's check page asks its own questions (a
        default it would otherwise have filled in silently is asked again). A reading the AI proposed stays pre-filled as
        its suggestion, so the owner does not pay for it twice."""
        suggestion = original.ai_suggestion
        if read.matching_source == "ai_proved" and read.sales_options is not None:
            chosen = read.sales_options
            suggestion = Suggestion(chosen.header_row, frozenset(chosen.skip_rows), dict(chosen.columns or {}), None, False)
        self.held().update_fields(g.user.id, original.upload_id, sales_options=original.sales_options,
                                  matching_source=original.matching_source, assumptions=original.assumptions,
                                  ai_suggestion=suggestion)

    def _flow(self, kind: str) -> Any:
        return {"sales": self.sales, "balance": self.balance, "pl": self.save_pl}.get(kind, self.docs if kind in DOC_AUTO_KINDS else None)

    def _save(self, record: Any, checks: str | None) -> Any:
        if record.kind == "sales":
            return self.sales.analyse(record, auto=True)
        if record.kind == "balance":
            return self.balance.save(record, checks=checks)
        if record.kind in DOC_AUTO_KINDS:
            return self.docs.save(record, checks=checks)
        return self.save_pl(record, checks=checks)

    def saved_options(self, record: Any, checks: str | None = None) -> str:
        """The options JSON kept with a saved report (sources.db), with the check label it was saved under."""
        options = self._options(record)
        options["checks"] = checks
        return json.dumps(options)

    def _options(self, record: Any) -> dict[str, Any]:
        if record.kind == "sales":
            chosen = self.sales.options(record)
            matching = json.loads(self.sales.matching_for(record))
            matching.update(kind=chosen.kind.value if chosen.kind is not None else None,
                            exact_copies=chosen.exact_copies,
                            picks={f.value: i for f, i in chosen.picks.items()} if chosen.picks is not None else None,
                            placeholders=sorted(chosen.placeholders) if chosen.placeholders is not None else None)
            return {"matching": json.dumps(matching), "currency": record.currency,
                    "rivals": {source: {str(i): field for i, field in columns} for source, columns in record.rivals}}
        if record.kind == "pl":
            return {"unit_scale": record.unit_scale, "answers": dict(record.answers),
                    "category_changes": dict(record.category_changes), "currency": record.currency}
        if record.kind == "balance":
            chosen = self.balance.options(record)
            options = {f.name: getattr(chosen, f.name) for f in fields(chosen)}
            options["row_sections"] = {str(k): v for k, v in dict(chosen.row_sections).items()}
            return options
        return {"currency": record.currency}
