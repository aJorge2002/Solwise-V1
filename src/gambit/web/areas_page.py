"""M8: the six-area page, /areas. Reads the owner's latest saved P&L report and latest sales upload (or the ones the
owner picks, or none), and shows what each of the six areas can say. Read only: nothing is saved, nothing is sent."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from flask import abort, g, make_response, render_template, request

from gambit.insights.areas import build_areas
from gambit.insights.patterns import currency_context
from gambit.web.owner_refs import saved_owner_refs
from gambit.web.sales_flow import upload_currency
from gambit.insights.patterns import money_text
from gambit.insights.pricing import build_pricing
from gambit.insights.retention import build_retention

_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")


def _pick(raw: str | None, owned: list[Any], key: Callable[[Any], str]) -> Any | None:
    """"" or missing -> the latest; "none" -> nothing; otherwise one of this owner's, or 404 (missing and not-yours
    are the same answer)."""
    if not raw:
        return owned[0] if owned else None
    if raw == "none":
        return None
    if not _ID.fullmatch(raw):
        abort(404)
    found = next((item for item in owned if key(item) == raw), None)
    if found is None:
        abort(404)
    return found


def latest_crm(documents: Callable[[], Any], owner: str) -> list[dict[str, Any]]:
    """The newest saved pipeline and targets report, as two short cards. Kept beside the six areas, never inside their sales or profit figures."""
    from gambit.web.docs_flow import DOC_NAMES, pipeline_tiles, targets_tiles
    store, cards = documents(), []
    for kind, tiles in (("pipeline", pipeline_tiles), ("targets", targets_tiles)):
        latest = next(iter(store.list_reports(owner, kind)), None)
        saved = store.get(owner, latest["doc_id"]) if latest else None
        if saved is not None:
            report = saved["report"]
            cards.append({"name": DOC_NAMES[kind], "label": saved["label"], "doc_id": saved["doc_id"], "tiles": tiles(report["analysis"], report["currency"])[:3]})
    return cards


@dataclass(frozen=True, slots=True)
class OwnerData:
    reports: list[Any]
    uploads: list[Any]
    summary: Any | None
    upload: Any | None
    report: dict[str, Any] | None
    lines: list[Any]
    view: Any


def load_owner_data(owner: str, report_arg: str | None, sales_arg: str | None, *, books: Callable[[], Any],
                    sales_store: Callable[[], Any]) -> OwnerData:
    """The owner's saved reports and uploads, the ones picked (the latest by default, "none" for nothing, anything else that is not
    theirs is a 404) and the six-area view model built from them."""
    reports = books().list_reports(owner)
    uploads = sales_store().list_uploads(owner)
    summary = _pick(report_arg, reports, lambda r: r.report_id)
    upload = _pick(sales_arg, uploads, lambda u: u.upload_id)
    report = books().get_report(owner, summary.report_id) if summary is not None else None
    refs = saved_owner_refs(report, books().line_sources(owner, summary.report_id)) if report is not None else None
    lines = sales_store().lines(owner, upload.upload_id) if upload is not None else []
    view = build_areas(report, summary.report_id if summary else None, upload, lines,
                       upload_currency(upload) if upload is not None else "USD", refs)
    return OwnerData(reports, uploads, summary, upload, report, lines, view)


def _named_report(books: Callable[[], Any], owner: str) -> Any | None:
    """The report the owner came from (``?report=<id>``), only if it is theirs; never the "latest" fallback (2026-10-15)."""
    wanted = request.args.get("report", "")
    if not wanted or wanted == "none":
        return None
    return next((r for r in books().list_reports(owner) if r.report_id == wanted), None)


def register_areas_routes(app: Any, *, auth_on: Callable[[], bool], disabled_page: Callable[[], Any],
                          ensure_csrf: Callable[[], str], books: Callable[[], Any], sales_store: Callable[[], Any],
                          documents: Callable[[], Any] | None = None) -> None:
    @app.get("/areas", endpoint="areas")
    def areas() -> Any:
        if not auth_on():
            return disabled_page()
        ensure_csrf()
        data = load_owner_data(g.user.id, request.args.get("report"), request.args.get("sales"), books=books, sales_store=sales_store)
        crm = latest_crm(documents, g.user.id) if documents is not None else []
        html = render_template("areas.html", page="areas", v=data.view, reports=data.reports, uploads=data.uploads, crm=crm,
                               chosen_report=data.summary, chosen_upload=data.upload,
                               report_arg=request.args.get("report", ""), sales_arg=request.args.get("sales", ""))
        response = make_response(html)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/areas/retention", endpoint="areas_retention")
    def areas_retention() -> Any:
        """M9.1: who is active, at risk or lapsed, who to contact first, and whether new customers come back."""
        if not auth_on():
            return disabled_page()
        ensure_csrf()
        owner = g.user.id
        uploads = sales_store().list_uploads(owner)
        upload = _pick(request.args.get("sales"), uploads, lambda u: u.upload_id)
        lines = sales_store().lines(owner, upload.upload_id) if upload is not None else []
        with currency_context(upload_currency(upload) if upload is not None else "USD"):
            html = render_template("retention.html", page="areas", r=build_retention(upload, lines), uploads=uploads,
                                   chosen_upload=upload, sales_arg=request.args.get("sales", ""), money=money_text,
                                   back_report=_named_report(books, owner))
        response = make_response(html)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/areas/pricing", endpoint="areas_pricing")
    def areas_pricing() -> Any:
        """M9.2: price history, what happened after price changes, why sales changed, discounts, ideas worth testing."""
        if not auth_on():
            return disabled_page()
        ensure_csrf()
        owner = g.user.id
        uploads = sales_store().list_uploads(owner)
        upload = _pick(request.args.get("sales"), uploads, lambda u: u.upload_id)
        lines = sales_store().lines(owner, upload.upload_id) if upload is not None else []
        with currency_context(upload_currency(upload) if upload is not None else "USD"):
            html = render_template("pricing.html", page="areas", p=build_pricing(upload, lines), uploads=uploads,
                                   chosen_upload=upload, sales_arg=request.args.get("sales", ""), money=money_text,
                                   back_report=_named_report(books, owner))
        response = make_response(html)
        response.headers["Cache-Control"] = "no-store"
        return response
