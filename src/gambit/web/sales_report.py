"""The downloadable sales report (capability step 3): a self-contained HTML file and a CSV of the product table.

Private to the owner (404 for anyone else's upload) and built from the same objects as the dashboard, so the figures cannot differ.
Customer names are never in either file. Nothing is shared by link: the owner downloads it and decides who sees it."""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal
from typing import Any, Callable

from flask import abort, g, make_response, render_template, request

from gambit.insights.changes import build_changes, build_signals
from gambit.insights.patterns import money_text
from gambit.insights.products import build_products
from gambit.insights.sales_basis import basis_of
from gambit.insights.sales_overview import build_overview
from gambit.web.areas_page import latest_stock_costs, load_owner_data
from gambit.web.sales_flow import upload_currency

_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
ACTION_WORDS = {"grow": "Grow", "fix": "Fix", "monitor": "Monitor", "reduce": "Reduce", None: "Not enough data"}


def safe_cell(value: str) -> str:
    """A text cell a spreadsheet will never run as a formula."""
    return "'" + value if value.startswith(_FORMULA_STARTS) else value


def _pct(value: Decimal | None) -> str:
    return "" if value is None else str((value * 100).quantize(Decimal("0.1")))


def _cents(value: Decimal | None) -> str:
    return "" if value is None else str(value.quantize(Decimal("0.01")))


def products_csv(analysis: Any, sales_label: str) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["Product", sales_label, "Refunds", "Discounts", "Cost", "Cost from", "Gross profit", "Margin %",
                     "Share of profit %", "Sales trend", "What to do", "Why"])
    for p in analysis.products:
        writer.writerow([safe_cell(p.name), _cents(p.net_sales), _cents(p.refunds), _cents(p.discounts), _cents(p.cost),
                         {"reported": "sales file", "stock": "stock report", "estimated": "estimate from profit and loss",
                          "none": ""}[p.basis], _cents(p.gross_profit), _pct(p.margin), _pct(p.profit_share), p.trend or "",
                         ACTION_WORDS[p.action], safe_cell(" ".join(p.reasons))])
    return "﻿" + out.getvalue()


def register_report_routes(app: Any, *, auth_on: Callable[[], bool], disabled_page: Callable[[], Any],
                           books: Callable[[], Any], sales_store: Callable[[], Any], documents: Callable[[], Any]) -> None:
    def bundle(sales_id: str) -> dict[str, Any]:
        owner = g.user.id
        data = load_owner_data(owner, "", sales_id, books=books, sales_store=sales_store)
        if data.upload is None or data.upload.upload_id != sales_id or not data.lines:
            abort(404)
        currency = upload_currency(data.upload)
        basis = basis_of(data.upload)
        return dict(
            upload=data.upload, currency=currency, sales_label=basis.sales_label, basis=basis,
            overview=build_overview(data.upload, data.lines),
            products=build_products(data.lines, data.report, currency, stock_costs=latest_stock_costs(documents, owner)),
            changes=build_changes(data.lines), signals=build_signals(data.lines), has_pl=data.report is not None)

    @app.get("/sales/<sales_id>/report", endpoint="sales_report")
    def sales_report(sales_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        b = bundle(sales_id)
        html = render_template("sales_report.html", money=lambda v: money_text(v, b["currency"]), generated=date.today().isoformat(), **b)
        response = make_response(html)
        response.headers["Cache-Control"] = "no-store"
        if request.args.get("download") == "1":
            response.headers["Content-Disposition"] = f'attachment; filename="solwise-sales-report-{sales_id[:8]}.html"'
        return response

    @app.get("/sales/<sales_id>/products.csv", endpoint="sales_products_csv")
    def sales_products_csv(sales_id: str) -> Any:
        if not auth_on():
            return disabled_page()
        b = bundle(sales_id)
        response = make_response(products_csv(b["products"], b["sales_label"]))
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = f'attachment; filename="solwise-products-{sales_id[:8]}.csv"'
        response.headers["Cache-Control"] = "no-store"
        return response
