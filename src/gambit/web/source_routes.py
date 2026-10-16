"""Owner-only edits to the stored reading; reports survive unsuccessful re-reads."""
from __future__ import annotations

import json
import logging
from dataclasses import fields, replace
from datetime import date
from types import MappingProxyType

from flask import abort, g, redirect, request, session, url_for

from gambit.assumptions import from_json, to_json
from gambit.balance.model import BalanceOptions
from gambit.sales_import import Field, SalesKind, SalesOptions
from gambit.sales_import.contracts import DEFAULT_PLACEHOLDERS
from gambit.sources_store import KINDS
from gambit.web.auto_save import _report_id, source_cells
from gambit.web.held_uploads import HeldUploadsFull

log = logging.getLogger(__name__)


def strip_view(source, sheets=()):
    if source is None:
        return None
    assumptions = from_json(source.assumptions_json)
    options = json.loads(source.options_json)
    matching = options.get("matching", {})
    if isinstance(matching, str):
        matching = json.loads(matching)
    labels = {"pl": "profit and loss", "balance": "balance sheet", "sales": "sales file",
              "pipeline": "sales pipeline", "targets": "sales targets", "cashflow": "cash flow statement", "stock": "stock report"}
    summary = f"Read as a {labels.get(source.report_kind, source.report_kind)}"
    if matching.get("columns"):
        summary += f" · {len(matching['columns'])} columns used"
    if sheets and 0 <= source.sheet_index < len(sheets):
        summary += f" · {sheets[source.sheet_index]}"
    summary += f" · {len(assumptions)} assumption{'s' if len(assumptions) != 1 else ''}"
    confirm = tuple(a for a in assumptions if a.confirm)
    if confirm:
        summary += f" · {len(confirm)} thing{'s' if len(confirm) != 1 else ''} to confirm"
    columns = next((a.value for a in assumptions if a.id == "columns"), None)
    reading_label = {"layout": "Read automatically from the file", "headings": "Read automatically from the file",
                     "ai": "AI suggestion checked against the file"}.get(columns)
    return dict(summary=summary, assumptions=assumptions, confirm=confirm, checks=options.get("checks"),
                kind=source.report_kind, report_id=source.report_id, reading_label=reading_label)


def _sales_options(options):
    matching = options.get("matching", {})
    if isinstance(matching, str):
        matching = json.loads(matching)
    names = {f.name for f in fields(SalesOptions)} - {"today"}
    values = {k: v for k, v in matching.items() if k in names}
    if values.get("kind"):
        values["kind"] = SalesKind(values["kind"])
    if values.get("columns") is not None:
        values["columns"] = MappingProxyType({int(k): Field(v) for k, v in values["columns"].items()})
    for name in ("skip_rows", "placeholders"):
        if values.get(name) is not None:
            values[name] = frozenset(values[name])
    if values.get("period"):
        values["period"] = tuple(date.fromisoformat(d) for d in values["period"])
    if values.get("picks") is not None:
        values["picks"] = MappingProxyType({Field(k): int(v) for k, v in values["picks"].items()})
    if matching.get("layout") == "shopify_orders":
        # Resolved role columns are evidence, not an owner override. Shopify needs its
        # dedicated order-grain reader to count repeated order snapshots once.
        values["columns"] = None
        values["kind"] = None
    return SalesOptions(**values)


def rehold(source, *, held, auto_save, assumption=None, value=None, business=None):
    """Restore saved choices without asking a provider or resetting owner-selected columns."""
    owner, kind = g.user.id, source.report_kind
    options = json.loads(source.options_json)
    assumptions = from_json(source.assumptions_json)
    if assumption is not None:
        assumptions = tuple(replace(a, value=value, evidence="your choice", confirm=False)
                            if a.id == assumption.id else a for a in assumptions)
    if kind == "sales" and assumption is not None and assumption.id == "amount"             and value not in options.get("rivals", {}):
        abort(400)   # refuse before holding a copy of the file that would never be used
    try:
        record = held().hold(owner_id=owner, business_id=getattr(business, "business_id", None),
                             business_label=getattr(business, "name", ""), filename=source.filename, data=source.data)
    except HeldUploadsFull:
        abort(429)
    changes = dict(kind=kind, sheet_index=source.sheet_index, currency=options.get("currency", "USD"),
                   assumptions=assumptions, replaces=(kind, source.report_id))
    if kind == "sales":
        chosen = _sales_options(options)
        # Older matching JSON omitted these choices. Assumptions retain them.
        for a in assumptions:
            if a.id == "kind":
                chosen = replace(chosen, kind=SalesKind(a.value))
            elif a.id in ("date_order", "exact_copies"):
                chosen = replace(chosen, **{a.id: a.value})
            elif a.id == "two_digit_years":
                chosen = replace(chosen, two_digit_years=a.value in ("yes", "20xx"))
            elif a.id == "placeholders":
                chosen = replace(chosen, placeholders=DEFAULT_PLACEHOLDERS if a.value == "default" else frozenset())
        if assumption and assumption.id == "amount":
            chosen = replace(chosen, columns=MappingProxyType(
                {int(k): Field(v) for k, v in options.get("rivals", {})[value].items()}))
        changes.update(sales_options=chosen, matching_source="owner", overlap_choice="keep_both",
                       rivals=tuple((name, tuple((int(i), field) for i, field in columns.items()))
                                    for name, columns in options.get("rivals", {}).items()))
    elif kind == "balance":
        values = {f.name: options[f.name] for f in fields(BalanceOptions) if f.name in options}
        values["row_sections"] = MappingProxyType({int(k): v for k, v in values.get("row_sections", {}).items()})
        if assumption and assumption.id == "units":
            values["unit_scale"] = int(value)
        elif assumption and assumption.id in ("date_order", "currency"):
            values[assumption.id] = value
        changes["sales_options"] = BalanceOptions(**values)
    elif kind == "pl":
        units = int(value) if assumption and assumption.id == "units" else options.get("unit_scale")
        record = held().update(owner, record.upload_id, unit_scale=units, answers=options.get("answers", {}),
                               category_changes=options.get("category_changes", {}))
    else:
        auto_save.docs.hold_options(owner, record.upload_id, kind)
        if kind == "stock":
            changes["sales_options"] = auto_save.docs.stock_options(assumptions)
    if assumption and assumption.id == "currency":
        changes["currency"] = value
    return held().update_fields(owner, record.upload_id, **changes)


def finish_replacement(record, response, *, sources, auto_save, deleters):
    """Save editable provenance before removing the previous report, including saves from check pages."""
    new_id = _report_id(response)
    if not record.replaces or new_id is None:
        return response
    kind, old_id = record.replaces
    # Check-page answers may have changed since re-holding. Keep the strip in sync with the actual saved options.
    values = {"currency": record.currency}
    if record.kind == "pl":
        values["units"] = str(record.unit_scale) if record.unit_scale is not None else None
    elif record.kind == "balance":
        chosen = auto_save.balance.options(record)
        values.update(units=str(chosen.unit_scale) if chosen.unit_scale is not None else None,
                      date_order=chosen.date_order, currency=chosen.currency or record.currency)
    elif record.kind == "sales":
        chosen = auto_save.sales.options(record)
        values.update(kind=chosen.kind.value if chosen.kind else None, date_order=chosen.date_order,
                      exact_copies=chosen.exact_copies)
    assumptions = tuple(replace(a, value=values[a.id], evidence="your choice", confirm=False)
                        if values.get(a.id) is not None and values[a.id] != a.value else a
                        for a in record.assumptions)
    # AutoSave has already stored its review label. Manual check-page saves have not;
    # rebuilding option provenance must not erase a label that was just recorded.
    options = json.loads(auto_save._options_json(record))
    contact = frozenset(auto_save.sales.result(record).contact_columns) if record.kind == "sales" else frozenset()
    try:
        existing = sources().get(g.user.id, record.kind, new_id)
        if existing is not None:
            existing_options = json.loads(existing.options_json)
            if existing_options.get("checks"):
                options["checks"] = existing_options["checks"]
        sources().save(g.user.id, record.kind, new_id, filename=record.filename, sheet_index=record.sheet_index,
                       data=source_cells(record, contact), options_json=json.dumps(options),
                       assumptions_json=to_json(assumptions))
    except Exception:
        log.warning("Saving a replacement reading failed; keeping the previous report")
        session["fin_notice"] = {"report_id": old_id, "kind": "info", "message":
            "We could not save how the file was read, so nothing was replaced. Your previous report is still saved."}
        endpoint, key = ({"sales": ("sales_overview", "sales_id"), "pl": ("financial_report", "report_id"),
                          "balance": ("financial_balance_report", "report_id")}.get(kind,
                          ("financial_document_report", "doc_id")))
        fallback = redirect(url_for(endpoint, **{key: old_id}))
        fallback.headers["X-Solwise-Replacement"] = "kept"
        return fallback
    if kind == record.kind and old_id == new_id:
        return response  # update provenance, but never delete the report being opened
    deleters[kind](g.user.id, old_id)
    sources().delete(g.user.id, kind, old_id)
    return response


def register_source_routes(app, *, auth_on, disabled_page, check_csrf, require_same_origin, held,
                           sources, auto_save, deleters, set_notice, business_for=None):
    def owned(kind, report_id):
        if kind not in KINDS:
            abort(404)
        source = sources().get(g.user.id, kind, report_id)
        if source is None:
            abort(404)
        return source

    def prepare(kind, report_id, change=False):
        source = owned(kind, report_id)
        assumption, value = None, None
        if change:
            assumption = next((a for a in from_json(source.assumptions_json)
                               if a.id == request.form.get("assumption")), None)
            value = request.form.get("value")
            if assumption is None or value not in dict(assumption.choices):
                abort(400, "Choose one of the options shown. Nothing was changed.")
            supported = ({"units", "currency"} if kind == "pl" else
                         {"units", "currency", "date_order"} if kind == "balance" else
                         {"kind", "date_order", "exact_copies", "two_digit_years", "placeholders", "currency", "amount"}
                         if kind == "sales" else {"currency", "duplicates", "date_order"} if kind == "stock" else {"currency"})
            if assumption.id not in supported:
                abort(400)
        business = business_for(kind, report_id) if business_for else None
        record = rehold(source, held=held, auto_save=auto_save, assumption=assumption, value=value, business=business)
        return record, assumption, value

    @app.post("/financials/source/<kind>/<report_id>/change", endpoint="source_change")
    def change(kind, report_id):
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        source = owned(kind, report_id)
        assumptions = from_json(source.assumptions_json)
        assumption = next((a for a in assumptions if a.id == request.form.get("assumption")), None)
        value = request.form.get("value")
        if assumption is None or value not in dict(assumption.choices):
            abort(400, "Choose one of the options shown. Nothing was changed.")
        # Keeping the current reading acknowledges the doubt without changing figures or report identity.
        if assumption.id == "overlap" or (assumption.confirm and value == assumption.value):
            if assumption.id == "overlap":
                if kind != "sales":
                    abort(400)
                if value.startswith("replace:"):
                    earlier_id = value.removeprefix("replace:")
                    earlier = auto_save.sales.store().get_upload(g.user.id, earlier_id)
                    if earlier is None or earlier_id == report_id:
                        abort(404)
                    deleters["sales"](g.user.id, earlier_id)
                    sources().delete(g.user.id, "sales", earlier_id)
                elif value != "keep_both":
                    abort(400)
            updated = tuple(replace(a, value=value, evidence="your choice", confirm=False)
                            if a.id == assumption.id else a for a in assumptions)
            sources().set_assumptions(g.user.id, kind, report_id, to_json(updated))
            endpoint = {"sales": "sales_overview", "pl": "financial_report", "balance": "financial_balance_report"}.get(kind, "financial_document_report")
            key = "sales_id" if kind == "sales" else "report_id" if kind in ("pl", "balance") else "doc_id"
            return redirect(url_for(endpoint, **{key: report_id}))
        record, assumption, value = prepare(kind, report_id, True)
        response = auto_save.run(record)
        if response is not None:
            response = finish_replacement(record, response, sources=sources, auto_save=auto_save, deleters=deleters)
            if response.headers.get("X-Solwise-Replacement") != "kept":
                set_notice(_report_id(response), "info", f"Updated: {assumption.label} is now {dict(assumption.choices)[value]}.")
            return response
        held().update_fields(g.user.id, record.upload_id, notice=(
            "With that change the file no longer adds up, so nothing was replaced. "
            "Check it here, or go back to your report."))
        return redirect(url_for("financial_check", upload_id=record.upload_id))

    @app.post("/financials/source/<kind>/<report_id>/check", endpoint="source_check")
    def check(kind, report_id):
        if not auth_on():
            return disabled_page()
        require_same_origin()
        check_csrf()
        record, _, _ = prepare(kind, report_id)
        return redirect(url_for("financial_check", upload_id=record.upload_id))
