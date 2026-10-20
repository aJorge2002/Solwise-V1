"""The dashboard (/dashboard, formerly the M8 six-area page at /areas, which now redirects). Reads the owner's latest saved P&L report and latest sales upload (or the ones the
owner picks, or none), and shows what each of the six areas can say. Read only: nothing is saved, nothing is sent."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Callable

from flask import abort, g, make_response, redirect, render_template, request, url_for

from gambit.insights import dashboard as dash
from gambit.insights.areas import build_areas
from gambit.insights.sales_overview import build_overview
from gambit.insights.viewmodel import build_dashboard
from gambit.insights.patterns import notable_patterns
from gambit.web import home_glance
from gambit.web.charts import line_chart
from gambit.insights.patterns import currency_context
from gambit.web.owner_refs import saved_owner_refs
from gambit.web.sales_flow import upload_currency
from gambit.insights.patterns import money_text
from gambit.insights.pricing import build_pricing
from gambit.insights.changes import build_changes, build_signals
from gambit.insights.availability import areas_availability
from gambit.insights.products import build_products
from gambit.insights.sales_basis import basis_of
from gambit.insights.retention import build_retention

AREA_TO_KEY = {"customer_retention": "retention", "revenue": "revenue", "marketing": "marketing",
               "operational_efficiency": "efficiency", "demand_forecasting": "demand", "pricing": "pricing"}
_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
log = logging.getLogger(__name__)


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


def latest_stock_costs(documents: Callable[[], Any] | None, owner: str) -> list[dict[str, Any]]:
    """Unit costs (SKU, description, cost) from the owner's newest saved stock report; none when there is none or it cannot be read."""
    if documents is None:
        return []
    try:
        newest = documents().list_reports(owner, "stock")
        saved = documents().get(owner, newest[0]["doc_id"]) if newest else None
        return list(((saved or {}).get("report", {}).get("analysis") or {}).get("unit_costs") or [])
    except Exception as exc:   # the product table still shows without it (type only, never the content)
        log.warning("Dashboard: the stock costs could not be read (%s)", type(exc).__name__)
        return []


def load_owner_data(owner: str, report_arg: str | None, sales_arg: str | None, *, books: Callable[[], Any],
                    sales_store: Callable[[], Any]) -> OwnerData:
    """The owner's saved reports and uploads, the ones picked (the latest by default, "none" for nothing, anything else that is not
    theirs is a 404) and the six-area view model built from them."""
    # 2026-10-20: newest first, like the sales uploads (the books store lists reports oldest first), so "the latest" is the latest
    reports = list(reversed(books().list_reports(owner)))   # the store's order (time, then id) reversed: ties stay in order
    uploads = sales_store().list_uploads(owner)
    summary = _pick(report_arg, reports, lambda r: r.report_id)
    upload = _pick(sales_arg, uploads, lambda u: u.upload_id)
    report = books().get_report(owner, summary.report_id) if summary is not None else None
    refs = saved_owner_refs(report, books().line_sources(owner, summary.report_id)) if report is not None else None
    lines = sales_store().lines(owner, upload.upload_id) if upload is not None else []
    view = build_areas(report, summary.report_id if summary else None, upload, lines,
                       upload_currency(upload) if upload is not None else "USD", refs)
    return OwnerData(reports, uploads, summary, upload, report, lines, view)


def overview_tiles(data: OwnerData) -> list[dict[str, Any]]:
    """Home's own tiles for the picked sales file and profit and loss, then how many areas wait for a file. A source that
    cannot be read is skipped (logged by exception type only), as on Home."""
    tiles: list[dict[str, Any]] = []
    if data.upload is not None:
        try:
            o = build_overview(data.upload, data.lines)
            lead = next(f for f in o.totals if f.figure_id == "net_sales")
            tiles.append(home_glance.sales_tile(net=lead.value, months=[(r.label, r.amount) for r in o.by_month],
                                                currency=upload_currency(data.upload), label=lead.label,
                                                url=url_for("sales_overview", sales_id=data.upload.upload_id)))
        except Exception as exc:
            log.warning("Dashboard: the sales tile could not be built (%s)", type(exc).__name__)
    if data.report is not None and data.summary is not None:
        try:
            d = build_dashboard(data.report, notable_patterns(data.report))
            tiles.extend(home_glance.pl_tiles(d.get("kpis", []), d.get("latest_period"),
                                              url_for("financial_report", report_id=data.summary.report_id)))
        except Exception as exc:
            log.warning("Dashboard: the profit and loss tile could not be built (%s)", type(exc).__name__)
    tiles.append(dash.waiting_tile(data.view))
    return tiles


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
        """The old six-areas page now lives on the dashboard; links and bookmarks keep working."""
        if not auth_on():
            return disabled_page()
        kept = {key: request.args[key] for key in ("report", "sales") if request.args.get(key)}  # never url_for's own _options
        if request.args.get("tab") and dash.tab_for(request.args["tab"]) is not None:  # an unknown old tab falls back to the overview, not a 404
            kept["tab"] = request.args["tab"]
        return redirect(url_for("dashboard", **kept))

    @app.get("/dashboard", endpoint="dashboard")
    def dashboard() -> Any:
        if not auth_on():
            return disabled_page()
        ensure_csrf()
        owner = g.user.id
        tab = dash.tab_for(request.args.get("tab"))
        if tab is None:
            abort(404)
        report_arg, sales_arg = request.args.get("report", ""), request.args.get("sales", "")
        data = load_owner_data(owner, report_arg, sales_arg, books=books, sales_store=sales_store)
        view = data.view

        def tab_url(key: str) -> str:
            return url_for("dashboard", tab=None if key == "overview" else key, report=report_arg or None, sales=sales_arg or None)

        previous, following = dash.neighbours(tab)
        series = dash.revenue_series(data.report) if tab.key == "revenue" else []
        tiles = overview_tiles(data) if tab.key == "overview" else []
        products, changes, signals = None, None, []
        availability = areas_availability(report=data.report, lines=data.lines, upload=data.upload)
        if tab.key == "revenue" and data.upload is not None and data.lines:
            try:
                products = build_products(data.lines, data.report, upload_currency(data.upload),
                                          stock_costs=latest_stock_costs(documents, owner))
            except Exception as exc:   # the rest of the tab still shows (type only, never the content)
                log.warning("Dashboard: the product table could not be built (%s)", type(exc).__name__)
        if tab.key == "revenue" and data.upload is not None and data.lines:
            try:
                changes, signals = build_changes(data.lines), build_signals(data.lines)
            except Exception as exc:
                log.warning("Dashboard: the month-on-month view could not be built (%s)", type(exc).__name__)
        html = render_template(
            "dashboard.html", page="dashboard", v=view, reports=data.reports, uploads=data.uploads, chosen_report=data.summary,
            chosen_upload=data.upload, report_arg=report_arg, sales_arg=sales_arg, tabs=dash.TABS, tab=tab, prev_tab=previous,
            next_tab=following, tab_url=tab_url, tiles=tiles,
            words=dash.tab_glossary(view, tab, [x for t in tiles for x in (t["label"], t["note"])] + (["Net revenue"] if series else []) + (["Gross profit", "Discounts", "Refunds"] if products and products.products else [])
                          + (["Discounts"] if changes and changes.discounts_now is not None else [])
                          + ([x for a in availability for x in (a.title, a.status, a.reason, a.next_step)] if tab.key == "overview" else [])
                          + (["Refunds"] if changes and changes.refunds_now is not None else [])),
            top=view.all_findings[0] if view.all_findings else None,
            area=next((a for a in view.areas if a.key == tab.area_key), None),
            area_findings=[f for f in view.all_findings if f.area_key == tab.area_key],
            series=series, products=products, changes=changes, signals=signals,
            availability=availability, availability_by_area={area_key: next(x for x in availability if x.key == key) for area_key, key in AREA_TO_KEY.items()},
            area_tab={"revenue": "revenue", "marketing": "marketing", "retention": "customers", "efficiency": "efficiency", "demand": "busy", "pricing": "pricing"},
            fmt=lambda v: money_text(v, upload_currency(data.upload) if data.upload is not None else "USD"), sales_label=basis_of(data.upload).sales_label if data.upload is not None else "Net sales", chart=line_chart(series, title="Net revenue by period"),
            crm=latest_crm(documents, owner) if (tab.key == "revenue" and documents is not None) else [])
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
