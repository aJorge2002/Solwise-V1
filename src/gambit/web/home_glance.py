"""Home's "Your business at a glance" (2026-10-16, MVP polish): the headline figure of the owner's latest saved report of
each kind, so the first thing after sign-in is their business, not a list of files.

Pure helpers build each tile from figures Solwise already calculated; ``collect`` reads the owner's own stores and skips a
source that fails, so Home never breaks because one report cannot be read. Nothing is recalculated here."""

from __future__ import annotations

import calendar
import logging
import re
from collections.abc import Callable, Sequence
from decimal import Decimal
from typing import Any

from gambit.insights.patterns import currency_context, money_text

log = logging.getLogger(__name__)

PL_LABELS = ("Net revenue", "Gross margin", "Net profit")


_MONTH = re.compile(r"(\d{4})-(\d{2})")
_DAY_SPAN = re.compile(r"(\d{4})-(\d{2})-(\d{2}) to (\d{4})-(\d{2})-(\d{2})")


def month_span(first: str, last: str) -> str:
    """"2026-01", "2026-09" -> "Jan – Sep 2026" (years shown on both ends when they differ); anything else as given."""
    a, b = _MONTH.fullmatch(first), _MONTH.fullmatch(last)
    if not a or not b:
        return f"{first} to {last}"
    ya, ma, yb, mb = int(a[1]), int(a[2]), int(b[1]), int(b[2])
    if not (1 <= ma <= 12 and 1 <= mb <= 12):
        return f"{first} to {last}"
    left = calendar.month_abbr[ma] + ("" if ya == yb else f" {ya}")
    return f"{calendar.month_abbr[mb]} {yb}" if (ya, ma) == (yb, mb) else f"{left} – {calendar.month_abbr[mb]} {yb}"


def period_text(period: str | None) -> str:
    """"2026-09-01 to 2026-09-30" -> "Sep 2026"; a span of whole months -> "Jan – Sep 2026"; else as given."""
    m = _DAY_SPAN.fullmatch(period or "")
    if not m:
        return period or ""
    y1, m1, d1, y2, m2, d2 = (int(x) for x in m.groups())
    if d1 == 1 and 1 <= m2 <= 12 and d2 == calendar.monthrange(y2, m2)[1]:
        return month_span(f"{y1}-{m1:02d}", f"{y2}-{m2:02d}")
    return period or ""


def date_text(iso: str) -> str:
    """"2026-03-31" -> "31 Mar 2026"; anything else as given."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", iso or "")
    if not m or not 1 <= int(m[2]) <= 12:
        return iso or ""
    return f"{int(m[3])} {calendar.month_abbr[int(m[2])]} {m[1]}"


def bars(values: Sequence[Decimal]) -> list[int]:
    """Bar heights in percent of the largest value (negative months show as empty bars, never below the line)."""
    top = max((v for v in values if v > 0), default=Decimal(0))
    if top <= 0:
        return [0 for _ in values]
    return [int((max(v, Decimal(0)) * 100 / top).to_integral_value()) for v in values]


def sales_tile(*, net: Decimal, months: Sequence[tuple[str, Decimal]], currency: str, url: str,
               label: str = "Net sales") -> dict[str, Any]:
    with currency_context(currency):
        value = money_text(net)
    note = month_span(months[0][0], months[-1][0]) if months else "Your latest sales upload"
    return {"kind": "sales", "label": label, "value": value, "note": note, "url": url,
            "bars": bars([amount for _, amount in months][-12:]), "tone": ""}


def pl_tiles(kpis: Sequence[dict[str, Any]], period: str | None, url: str) -> list[dict[str, Any]]:
    """One tile for the profit and loss: net revenue (with the gross margin beside it), else the first figure it has."""
    cards = {c.get("label"): c for c in kpis if c.get("available")}
    when = period_text(period)
    main = next((cards[label] for label in PL_LABELS if label in cards), None)
    if main is None:
        return []
    extra = [f"{label.lower().capitalize()} {cards[label]['display']}" for label in PL_LABELS if label in cards and cards[label] is not main][:1]
    note = " · ".join([*extra, main.get("change") or when or "Profit and loss"])
    return [{"kind": "pl", "label": main["label"], "value": main["display"], "note": note, "url": url, "bars": [], "tone": ""}]


def balance_tile(report: dict[str, Any], url: str) -> dict[str, Any] | None:
    dates = [d for d in report.get("dates", []) if d.get("state") == "analysed"]
    if not dates:
        return None
    latest = max(dates, key=lambda d: str(d["as_at"]))   # the file's columns may run newest first
    metric = latest.get("metrics", {}).get("equity") or {}
    if metric.get("status") != "ok" or metric.get("value") is None:
        return None
    value = Decimal(str(metric["value"]))
    with currency_context(report.get("currency", "USD")):
        shown = money_text(value)
    return {"kind": "balance", "label": "Equity", "value": shown,
            "note": f"Balance sheet, {date_text(latest['as_at'])}", "url": url, "bars": [], "tone": "good" if value > 0 else "bad"}


def pipeline_tile(analysis: dict[str, Any], currency: str, url: str) -> dict[str, Any]:
    group = analysis["groups"]["open"]
    with currency_context(currency):
        value = money_text(Decimal(str(group["known_amount"])))
    return {"kind": "pipeline", "label": "Open pipeline", "value": value,
            "note": f"{group['count']} open deals; hoped-for, not sales", "url": url, "bars": [], "tone": ""}


def collect(owner_id: str, *, sales: Any, lines: Callable[[str, str], Any], overview: Callable[[Any, Any], Any],
            sales_currency: Callable[[Any], str], books: Any, dashboard: Callable[[dict[str, Any]], dict[str, Any]],
            balance: Any, docs: Any, link: Callable[..., str]) -> list[dict[str, Any]]:
    """One tile list, most useful first: sales, then profit and loss, balance sheet and pipeline."""
    tiles: list[dict[str, Any]] = []
    try:
        uploads = sales.list_uploads(owner_id)
        if uploads:
            u = uploads[0]
            o = overview(u, lines(owner_id, u.upload_id))
            lead = next(f for f in o.totals if f.figure_id == "net_sales")
            tiles.append(sales_tile(net=lead.value, months=[(r.label, r.amount) for r in o.by_month], currency=sales_currency(u),
                                    url=link("sales_overview", sales_id=u.upload_id), label=lead.label))
    except Exception:
        log.warning("Home glance: the latest sales upload could not be summarised")
    try:
        reports = books.list_reports(owner_id)
        if reports:
            r = reports[-1]   # the newest (the books store lists oldest first)
            report = books.get_report(owner_id, r.report_id)
            if report is not None:
                d = dashboard(report)
                tiles.extend(pl_tiles(d.get("kpis", []), d.get("latest_period"), link("financial_report", report_id=r.report_id)))
    except Exception:
        log.warning("Home glance: the latest profit and loss could not be summarised")
    try:
        rows = balance.list_reports(owner_id)
        if rows:
            saved = balance.get(owner_id, rows[0]["report_id"])
            tile = balance_tile(saved["report"], link("financial_balance_report", report_id=rows[0]["report_id"])) if saved else None
            if tile:
                tiles.append(tile)
    except Exception:
        log.warning("Home glance: the latest balance sheet could not be summarised")
    try:
        row = next((d for d in docs.list_reports(owner_id) if d["kind"] == "pipeline"), None)
        if row is not None:
            saved = docs.get(owner_id, row["doc_id"])
            if saved:
                tiles.append(pipeline_tile(saved["report"]["analysis"], saved["report"].get("currency", "USD"),
                                           link("financial_document_report", doc_id=row["doc_id"])))
    except Exception:
        log.warning("Home glance: the latest pipeline could not be summarised")
    return tiles[:4]
