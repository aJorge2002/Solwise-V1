"""M6: the sales side of the upload flow (spec `.kiro/specs/solwise-sales-import/design.md`).

A sales file uses M5.2's held upload and check page address; ``financials.py`` hands it here when the held record's kind
is "sales". This module renders the sales check page, takes the owner's answers and column matching, runs the AI column
suggestion on a click, saves to ``sales.db`` on "Looks right, analyse", and serves the overview and the delete actions.

Rules kept here: nothing is saved before analyse; the AI sees only ``column_profile.profile()`` (never a text cell);
an AI suggestion is pre-filled, never applied until the owner submits the table; every answer must belong to a question
on the page now; another owner's ids are a plain 404."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from types import MappingProxyType
from typing import Any

from flask import Response, abort, g, make_response, redirect, render_template, request, url_for

from gambit.books_import.contracts import column_letter
from gambit.books_import.grid import Grid, GridError
from gambit.insights.upload_help import fact_sheet
from gambit.insights.patterns import currency_context, money_text
from gambit.insights.sales_overview import build_overview
from gambit.research import groq
from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.ai_suggest import Suggestion, request_body, suggest
from gambit.sales_import.suggest_columns import propose
from gambit.sales_import.column_profile import profile
from gambit.sales_import.contacts import contact_columns
from gambit.sales_import.contracts import FIELD_LABELS
from gambit.sales_import.layouts import recognise
from gambit.web.check_steps import sales_steps
from gambit.web.check_view import CURRENCY_CHOICES
from gambit.web.cleaned_data import csv_bytes, saved_sales_data, sales_data, xlsx_bytes
from gambit.sales_import.reader import import_sales, read_sales_grid
from gambit.sales_store import UploadLimitReached

PREVIEW_ROWS = 10
PREVIEW_CELL_CHARS = 40
_SALES_ID = re.compile(r"[A-Za-z0-9_-]{16,32}")
FIELD_CHOICES = tuple((f.value, FIELD_LABELS[f]) for f in Field)
HARD_TO_READ_WORDS = {
    "layout_not_recognised": "Solwise did not recognise this file's layout.",
    "no_date": "Solwise could not find the date of each sale.",
    "no_amount": "Solwise could not find the amount of each sale.",
    "many_unreadable_rows": "More than 1 row in 20 could not be read.",
    "refund_marker_has_amounts": "The column matched as the refund marker (yes/no) holds money amounts. Match it as "
                                 "Refund amount instead.",
}
OVERLAP_OPTIONS = (("replace", "Replace the earlier upload"), ("keep_both", "Keep both (for example, two locations)"))


_SALES_WORDS = re.compile(r"\b(qty|quantity|units?|customers?|buyers?|orders?|transactions?|sku|prices?|receipts?|"
                          r"tickets?|payments?|tips?|discounts?|tenders?|checks?)\b", re.IGNORECASE)


def is_sales_file(data: bytes) -> bool:
    """A recognised sales export, or a table whose heading row uses at least two sales words (quantity, customer, order,
    SKU, price...). A profit and loss never does, and the P&L importer is lenient enough to claim almost any table, so
    this is asked FIRST. Anything else keeps the P&L path; the owner can switch either way on the check page."""
    try:
        grid = read_sales_grid(data)
    except GridError:
        return False
    if recognise(grid) is not None:
        return True
    for row in grid.rows[:30]:
        filled = [c.strip() for c in row if c.strip()]
        if len(filled) >= 2 and not any(re.fullmatch(r"[\s$(),.\d-]+", c) for c in filled):
            return sum(1 for c in filled if _SALES_WORDS.search(c)) >= 2
    return False


def guess_header_row(grid: Grid) -> int:
    """The first row (of the first 30) with at least two filled cells, none of them a number: the likely headings.
    Only a starting point for the owner's matching table; the owner can change it."""
    for index, row in enumerate(grid.rows[:30]):
        filled = [c.strip() for c in row if c.strip()]
        if len(filled) >= 2 and not any(re.fullmatch(r"[\s$(),.\d-]+", c) for c in filled):
            return index + 1
    return 1


def found_fields(result: Any, columns: list[dict[str, Any]]) -> dict[str, list[str]] | None:
    """The short review (2026-10-15): each role Solwise reads and the heading it reads it from, then the headings it does not
    use. Only for a matching in use (a recognised layout or the owner's), never for an unconfirmed suggestion."""
    if not result.columns:
        return None
    order = {f: n for n, f in enumerate(Field)}
    used = [f"{FIELD_LABELS[f]}: {columns[i]['heading']}" for i, f in sorted(result.columns.items(), key=lambda c: order[c[1]])
            if i < len(columns)]
    unused = [c["heading"] for c in columns if c["index"] not in result.columns and not c["contact"]]
    dropped = [c["heading"] for c in columns if c["contact"]]
    return {"used": used, "unused": unused, "dropped": dropped}


def _cut(text: str) -> str:
    return text if len(text) <= PREVIEW_CELL_CHARS else text[: PREVIEW_CELL_CHARS - 1] + "…"


def matching_json(result: Any, options: SalesOptions, currency: str = "USD") -> str:
    """How the file was read, saved with the upload; ``currency`` (2026-10-12) is the currency its amounts are in."""
    return json.dumps({
        "currency": currency,
        "layout": result.layout, "header_row": result.header_row,
        "columns": {str(i): f.value for i, f in sorted(result.columns.items())},
        "skip_rows": sorted(options.skip_rows), "date_order": options.date_order,
        "two_digit_years": options.two_digit_years, "negatives_are_refunds": options.negatives_are_refunds,
        "positive_refunds_reduce": options.positive_refunds_reduce,
        "placeholders": sorted(options.placeholders or ()),
        "evidence": dict(result.evidence),
        "period": [d.isoformat() for d in options.period] if options.period else None,
        # refund slice (2026-10-14): only when used, so earlier matchings keep the same text
        **{k: v for k, v in (("refunded_sales", options.refunded_sales), ("refund_amounts", options.refund_amounts),
                             ("blank_refunds_are_none", options.blank_refunds_are_none)) if v is not None},
    }, sort_keys=True)


def upload_currency(upload: Any) -> str:
    """The currency a saved sales upload's amounts are in (saved with how it was read); USD for older uploads."""
    try:
        return json.loads(upload.matching_json).get("currency") or "USD"
    except (ValueError, AttributeError):
        return "USD"


class SalesFlow:
    """The sales check page and its actions. Collaborators are injected, as in ``financials.register_financial_routes``."""

    def __init__(self, *, held: Callable[[], Any], sales_store: Callable[[], Any], ledger: Callable[[], Any],
                 client_factory: Callable[[], Any], environ: Callable[[], Any], pricing: Any, limits: Any,
                 find_business: Callable[[str], Any], ensure_csrf: Callable[[], str],
                 today: Callable[[], date] = date.today) -> None:
        self.held, self.store, self.ledger = held, sales_store, ledger
        self.client_factory, self.environ, self.pricing, self.limits = client_factory, environ, pricing, limits
        self.find_business, self.ensure_csrf, self.today = find_business, ensure_csrf, today

    # ---------------------------------------------------------------- reading the held file

    def options(self, record: Any) -> SalesOptions:
        return replace(record.sales_options or SalesOptions(), today=self.today())

    def result(self, record: Any, options: SalesOptions | None = None) -> Any:
        return import_sales(record.data, options or self.options(record))

    def grid(self, record: Any) -> Grid | None:
        try:
            return read_sales_grid(record.data)
        except GridError:
            return None

    def saved_state(self, record: Any, result: Any) -> tuple[str | None, list[Any]]:
        """(the saved upload this exact file and matching already made, the saved uploads whose dates overlap)."""
        if result.status is not ImportStatus.READY or result.counts.date_from is None:
            return None, []
        store, owner = self.store(), g.user.id
        duplicate = store.find_duplicate(owner, record.business_id, record.sha256, result.kind,
                                         matching_json(result, self.options(record), record.currency))
        overlaps = [u for u in store.overlapping(owner, record.business_id, result.counts.date_from, result.counts.date_to)
                    if u.upload_id != duplicate]
        return duplicate, overlaps

    # ---------------------------------------------------------------- the page

    def render(self, record: Any, status: int = 200, error: str | None = None) -> Any:
        self.ensure_csrf()
        notice = record.notice
        if notice:
            record = self.held().update_fields(g.user.id, record.upload_id, notice=None) or record
        options = self.options(record)
        result = self.result(record, options)
        grid = self.grid(record)
        suggestion = record.ai_suggestion if options.columns is None else None
        proposal = None
        if suggestion is None and options.columns is None and result.layout is None and grid is not None:
            # step 3: headings that are unmistakable are proposed (free, no AI); the owner must still confirm the table
            found = propose(grid, guess_header_row(grid))
            if found.columns or found.unresolved:
                proposal = found
            if found.columns:
                suggestion = Suggestion(found.header_row, frozenset(), found.columns, None, False)
        trial = None
        if suggestion is not None:  # what the suggestion WOULD give, checked, never applied until the owner confirms
            trial = self.result(record, replace(options, columns=MappingProxyType(dict(suggestion.columns)),
                                                header_row=suggestion.header_row or 1, skip_rows=suggestion.skip_rows,
                                                date_order=options.date_order or suggestion.date_order))
        shown = trial or result
        duplicate, overlaps = self.saved_state(record, result)
        overlap_open = bool(overlaps) and record.overlap_choice is None
        guess = guess_header_row(grid) if grid is not None else 1
        headings = list(shown.headings) if shown.headings else (list(grid.rows[guess - 1]) if grid is not None else [])
        contact = set(shown.contact_columns)
        if not shown.headings and grid is not None:  # not matched yet: still mark contact columns from the likely headings
            contact |= set(contact_columns(headings, grid.rows[guess:]))
        width = grid.width if grid is not None else len(headings)
        chosen = dict(suggestion.columns) if suggestion is not None else dict(result.columns)
        columns = [{
            "index": i, "letter": column_letter(i + 1),
            "heading": headings[i] if i < len(headings) and headings[i].strip() else f"Column {column_letter(i + 1)}",
            "field": chosen.get(i).value if chosen.get(i) is not None else "",
            "contact": i in contact, "suggested": suggestion is not None and i in suggestion.columns,
        } for i in range(width)]
        preview = []
        if grid is not None:
            for number, row in enumerate(grid.rows[:PREVIEW_ROWS], 1):
                preview.append({"number": number, "cells": ["(dropped)" if i in contact and row[i].strip() else _cut(row[i])
                                                             for i in range(len(row))]})
        key = groq.api_key_from(self.environ())
        grid_profile = profile(grid) if grid is not None else None
        questions = list(result.questions)
        can_analyse = (result.status is ImportStatus.READY and not overlap_open)
        steps = sales_steps(result, overlap_open)
        first_open = next((step for step in steps[:-1] if not step.done), None)
        reasons = []
        if not can_analyse:
            reasons.append(f"Next: {first_open.label}." if first_open is not None
                           else "Answer the questions and fix the problems above first.")
        with currency_context(record.currency):
            html = self._render_check(record, result, shown, trial, columns, preview, questions, overlaps, overlap_open,
                                      duplicate, can_analyse, reasons, error, notice, key, grid_profile, suggestion,
                                      guess, steps, proposal)
        return make_response(html, status)

    def _render_check(self, record, result, shown, trial, columns, preview, questions, overlaps, overlap_open,
                      duplicate, can_analyse, reasons, error, notice, key, grid_profile, suggestion, guess, steps,
                      proposal=None) -> str:
        business = self.find_business(record.business_id) if record.business_id else None
        return render_template(
            "check_sales.html", page="financials", record=record, result=result, shown=shown, trial=trial,
            cleaned=sales_data(result, record),
            currency_choices=CURRENCY_CHOICES,
            columns=columns, field_choices=FIELD_CHOICES, preview=preview, questions=questions,
            hard_to_read=[HARD_TO_READ_WORDS.get(code, code) for code in result.hard_to_read],
            overlaps=overlaps, overlap_open=overlap_open, overlap_options=OVERLAP_OPTIONS, duplicate=duplicate,
            can_analyse=can_analyse, reasons=reasons, error=error, notice=notice, business=business,
            ai_available=bool(key), ai_request=request_body(grid_profile) if grid_profile is not None else None,
            header_row=(suggestion.header_row if suggestion is not None and suggestion.header_row else
                        result.header_row or guess),
            held_until=self.held().remaining_seconds(record), money=money_text, steps=steps,
            help_answer=record.help, help_available=bool(key),
            suggested_by="AI" if record.ai_suggestion is not None else "headings",
            not_guessed=[{"role": FIELD_LABELS[u.role], "candidates": u.candidates}
                         for u in (proposal.unresolved if proposal is not None else ())],
            found_fields=found_fields(result, columns),
        )

    def refused(self, record: Any, reason: str) -> Any:
        return self.render(record, 400, f"That answer could not be used: {reason} Nothing was changed.")

    # ---------------------------------------------------------------- actions

    def kind(self, record: Any) -> Any:
        value = request.form.get("kind", "")
        if value not in ("pl", "sales"):
            abort(400)
        self.held().update_fields(g.user.id, record.upload_id, kind=value)
        return redirect(url_for("financial_check", upload_id=record.upload_id))

    def answers(self, record: Any) -> Any:
        options = self.options(record)
        result = self.result(record, options)
        _duplicate, overlaps = self.saved_state(record, result)
        asked = {q.question_id: q for q in result.questions}
        changes: dict[str, Any] = {}
        overlap_choice = record.overlap_choice
        currency = request.form.get("currency", "")
        if currency:
            if currency not in CURRENCY_CHOICES:
                return self.refused(record, "the currency must be US dollars, pounds or euros.")
            if currency != record.currency:
                record = self.held().update_fields(g.user.id, record.upload_id, currency=currency) or record
        for key in request.form.keys():
            if not key.startswith("ans:"):
                continue
            qid, value = key[4:], request.form.get(key, "").strip()
            if not value:
                continue
            if qid in ("period_start", "period_end"):
                if "period" not in asked:
                    return self.refused(record, "that question is not on this page.")
                continue
            if qid == "overlap":
                if not overlaps:
                    return self.refused(record, "that question is not on this page.")
                if value not in dict(OVERLAP_OPTIONS):
                    return self.refused(record, "choose one of the options shown.")
                overlap_choice = value
                continue
            question = asked.get(qid)
            if question is None:
                if result.layout == "shopify_orders" and qid == "kind" and value == "detail":
                    changes["kind"] = SalesKind.DETAIL
                    continue
                return self.refused(record, "it does not belong to a question on this page.")
            if value not in {v for v, _ in question.options}:
                return self.refused(record, "choose one of the options shown.")
            if qid == "kind":
                changes["kind"] = SalesKind(value)
            elif qid == "date_order":
                changes["date_order"] = value
            elif qid == "two_digit_years":
                changes["two_digit_years"] = value == "yes"
            elif qid == "negatives":
                changes["negatives_are_refunds"] = value == "yes"
            elif qid == "positive_refunds":
                changes["positive_refunds_reduce"] = None if value == "sold_and_refunded" else value == "yes"
                changes["refunded_sales"] = True if value == "sold_and_refunded" else None
            elif qid == "refund_amounts":
                changes["refund_amounts"] = value
            elif qid == "blank_refunds":
                changes["blank_refunds_are_none"] = value == "yes"
            elif qid.startswith("pick_"):  # the value was checked against the candidates offered just above
                picks = dict(changes.get("picks") or options.picks or {})
                picks[Field(qid[len("pick_"):])] = int(value)
                changes["picks"] = MappingProxyType(picks)
            elif qid == "exact_copies":
                changes["exact_copies"] = value
            elif qid == "placeholders":
                changes["placeholders"] = (frozenset(p.casefold() for p in result.placeholders_found)
                                           if value == "yes" else frozenset())
        start, end = request.form.get("ans:period_start", "").strip(), request.form.get("ans:period_end", "").strip()
        if not (changes or start or end or currency or overlap_choice != record.overlap_choice):
            return self.render(record, 400, "Choose an answer first, then press Save answers. Nothing was changed.")
        if start or end:
            try:
                period = (date.fromisoformat(start), date.fromisoformat(end))
            except ValueError:
                return self.refused(record, "write both dates as year-month-day.")
            if period[0] > period[1]:
                return self.refused(record, "the period must end after it starts.")
            changes["period"] = period
        self.held().update_fields(g.user.id, record.upload_id, sales_options=replace(options, **changes, today=None),
                                  overlap_choice=overlap_choice)
        return redirect(url_for("financial_check", upload_id=record.upload_id))

    def columns(self, record: Any) -> Any:
        grid = self.grid(record)
        if grid is None:
            abort(400)
        header = request.form.get("header_row", "")
        if not header.isdigit() or not 1 <= int(header) <= min(30, len(grid.rows)):
            return self.refused(record, "the heading row must be one of the first rows of the file.")
        fields = {f.value for f in Field}
        columns: dict[int, Field] = {}
        for index in range(grid.width):
            value = request.form.get(f"col_{index}", "")
            if value and value not in fields:
                return self.refused(record, "that is not one of the choices.")
            if value:
                columns[index] = Field(value)
        layout = recognise(grid)
        if layout is not None and layout.layout_id == "shopify_orders":
            expected = {index: field for index, field in layout.columns.items()}
            protected = {Field.ORDER_ID, Field.STATUS, Field.AMOUNT}
            protected_ok = all(columns.get(index) is field for index, field in expected.items() if field in protected)
            if (int(header) != layout.header_row or not protected_ok or
                    Field.SALE_DATE not in columns.values()):
                return self.refused(record, "a recognized Shopify export must keep its validated order-level matching.")
        options = self.options(record)
        suggestion = record.ai_suggestion
        source = ("ai_confirmed" if suggestion is not None and dict(suggestion.columns) == columns
                  and (suggestion.header_row or 1) == int(header) else "owner")
        skip = suggestion.skip_rows if source == "ai_confirmed" else options.skip_rows
        updated = replace(options, columns=MappingProxyType(columns), header_row=int(header), skip_rows=skip, today=None)
        self.held().update_fields(g.user.id, record.upload_id, sales_options=updated, matching_source=source,
                                  ai_suggestion=None)
        return redirect(url_for("financial_check", upload_id=record.upload_id))

    def help_sheet(self, record: Any) -> dict[str, Any]:
        """The fact sheet AI help may see (headings, counts, fixed step text; never a cell value)."""
        result = self.result(record)
        overlap_open = False
        steps = [(step.label, step.done) for step in sales_steps(result, overlap_open)[:-1]]
        grid = self.grid(record)
        headings = list(result.headings) or (list(grid.rows[guess_header_row(grid) - 1]) if grid is not None else [])
        return fact_sheet(file_kind="sales file", steps=steps, headings=headings, rows_read=result.counts.rows_read,
                          rows_left_out=result.counts.rows_left_out, refusal_codes=list(result.hard_to_read))

    def ai_suggest(self, record: Any) -> Any:
        key = groq.api_key_from(self.environ())
        factory = self.client_factory()
        client = factory(key) if key and factory is not None else (groq.GroqClient(key) if key else None)
        grid = self.grid(record)
        outcome = suggest(profile(grid) if grid is not None else None, owner_id=g.user.id, client=client,
                          ledger=self.ledger(), pricing=self.pricing, limits=self.limits)
        self.held().update_fields(g.user.id, record.upload_id, ai_suggestion=outcome.suggestion, notice=outcome.message)
        return redirect(url_for("financial_check", upload_id=record.upload_id))

    def analyse(self, record: Any) -> Any:
        options = self.options(record)
        result = self.result(record, options)
        if result.status is not ImportStatus.READY:
            return self.render(record, 400)
        duplicate, overlaps = self.saved_state(record, result)
        store, owner = self.store(), g.user.id
        if duplicate:
            self.held().discard(owner, record.upload_id)
            return redirect(url_for("sales_overview", sales_id=duplicate, again="1"))
        if overlaps and record.overlap_choice is None:
            return self.render(record, 409)
        try:
            sales_id = store.save_upload(
                owner, record.business_id, kind=result.kind, layout=result.layout, layout_label=result.layout_label,
                matching_source=record.matching_source if result.layout is None else "layout",
                source_sha256=record.sha256, matching_json=matching_json(result, options, record.currency),
                rows_left_out=result.counts.rows_left_out, lines=result.lines,
                replace_upload_id=overlaps[-1].upload_id if overlaps and record.overlap_choice == "replace" else None)
        except UploadLimitReached as full:
            return self.render(record, 400, str(full))
        self.held().discard(owner, record.upload_id)
        return redirect(url_for("sales_overview", sales_id=sales_id))


def register_sales_routes(app: Any, *, auth_on: Callable[[], bool], disabled_page: Callable[[], Any],
                          ensure_csrf: Callable[[], str], check_csrf: Callable[[], None],
                          require_same_origin: Callable[[], None], sales_store: Callable[[], Any],
                          find_business: Callable[[str], Any]) -> None:
    """The saved sales upload: overview, delete the upload, delete customer names. All private and owner-only."""

    def owned(sales_id: str) -> Any:
        upload = sales_store().get_upload(g.user.id, sales_id) if _SALES_ID.fullmatch(sales_id) else None
        if upload is None:
            abort(404)
        return upload

    @app.get("/sales/<sales_id>", endpoint="sales_overview")
    def sales_overview(sales_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        ensure_csrf()
        upload = owned(sales_id)
        overview = build_overview(upload, sales_store().lines(g.user.id, sales_id))
        business = find_business(upload.business_ref) if upload.business_ref else None
        notice = None
        if request.args.get("again") == "1":
            notice = "You have already analysed this exact file, so the saved overview is shown."
        elif request.args.get("names") == "deleted":
            notice = "Customer names for this business were deleted. Customers now show as codes; every figure is unchanged."
        with currency_context(upload_currency(upload)):
            response = make_response(render_template("sales_overview.html", page="financials", upload=upload,
                                                     o=overview, business=business, money=money_text, notice=notice))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get('/sales/<sales_id>/<any("cleaned.csv","cleaned.xlsx","issues.csv","changes.csv"):export>',
             endpoint="sales_download")
    def sales_download(sales_id: str, export: str) -> Any:
        if not auth_on():
            return disabled_page()
        upload = owned(sales_id)
        cleaned = saved_sales_data(upload, sales_store().lines(g.user.id, sales_id))
        if export == "cleaned.xlsx":
            payload = xlsx_bytes(cleaned.sheets)
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            name = {"cleaned.csv": "Cleaned data", "issues.csv": "Issues", "changes.csv": "Changes"}[export]
            payload, mime = csv_bytes(cleaned.sheets[name]), "text/csv"
        response = Response(payload, mimetype=mime)
        response.headers["Content-Disposition"] = f'attachment; filename="solwise-{export}"'
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.post("/sales/<sales_id>/delete", endpoint="sales_delete")
    def sales_delete(sales_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        owned(sales_id)
        sales_store().delete_upload(g.user.id, sales_id)
        return redirect(url_for("workspace"))

    @app.post("/sales/<sales_id>/delete-names", endpoint="sales_delete_names")
    def sales_delete_names(sales_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        upload = owned(sales_id)
        sales_store().delete_customer_names(g.user.id, upload.business_ref)
        return redirect(url_for("sales_overview", sales_id=sales_id, names="deleted"))
