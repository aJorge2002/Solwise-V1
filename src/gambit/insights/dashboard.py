"""The dashboard's tab model, its "waiting for a file" tile and the revenue series (spec 2026-10-13, section 4). Pure: no I/O,
no float, no ``/`` operator.

The tabs are the six areas plus an overview. The overview's money tiles are Home's own (``web/home_glance.py``), so a figure is
worded the same way on both pages. Every figure here is one the engine already calculated; a missing amount is left out, never
shown as zero."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from gambit.insights.areas import AreasView
from gambit.insights.glossary import terms_in
from gambit.insights.chat import period_words
from gambit.insights.patterns import _dec, _Index, currency_context, money_text, report_currency


@dataclass(frozen=True, slots=True)
class Tab:
    key: str
    label: str
    area_key: str | None
    guide: str


TABS: tuple[Tab, ...] = (
    Tab("overview", "Overview", None, "You're looking at the big picture: your latest numbers, then the one finding worth your time first. "
                                      "When you're ready, press Next to go through each area."),
    Tab("revenue", "Revenue", "revenue", "You're looking at what you earn: your income, how it changed, and what moved it. Start with the finding."),
    Tab("marketing", "Marketing", "marketing", "You're looking at what you spend to win customers. If this tab asks for a file, upload it and it fills in."),
    Tab("customers", "Customers", "customer_retention", "You're looking at who comes back. Repeat customers are your steadiest income."),
    Tab("efficiency", "Efficiency", "operational_efficiency", "You're looking at how much of your sales you keep after your costs."),
    Tab("busy", "Busy times", "demand_forecasting", "You're looking at when you're busiest, so you can plan staff and stock."),
    Tab("pricing", "Pricing", "pricing", "You're looking at how your prices moved and what happened to sales afterwards."),
)
_BY_KEY = {t.key: t for t in TABS}
_BY_AREA = {t.area_key: t for t in TABS if t.area_key}


def tab_for(raw: str | None) -> Tab | None:
    """The tab for ``?tab=``: none given is the overview; anything unknown is None (the route answers 404)."""
    if not raw:
        return TABS[0]
    return _BY_KEY.get(raw)


def tab_for_area(area_key: str) -> Tab:
    """The tab that shows one of the six areas (Home's area tiles open it)."""
    return _BY_AREA[area_key]


def neighbours(tab: Tab) -> tuple[Tab | None, Tab | None]:
    position = TABS.index(tab)
    return (TABS[position - 1] if position else None, TABS[position + 1] if position + 1 < len(TABS) else None)


def waiting_tile(view: AreasView) -> dict[str, Any]:
    """How many of the six areas still wait for a file, in the same shape as Home's tiles."""
    waiting = [a.title for a in view.areas if a.status == "needs_file"]
    note = ", ".join(waiting[:3]) + (" and more" if len(waiting) > 3 else "") if waiting else "Every area has a file behind it"
    return {"kind": "waiting", "label": "Waiting for a file", "value": f"{len(waiting)} of {len(view.areas)}", "note": note,
            "url": "", "bars": [], "tone": ""}


def tab_glossary(view: AreasView, tab: Tab, extra: list[object]) -> list[dict[str, str]]:
    """The word-guide entries for the words one tab shows: its finding(s), its area card and ``extra`` (tile and chart words)."""
    if tab.area_key is None:
        findings = view.all_findings[:1]
        texts: list[object] = [view.next_upload]
    else:
        findings = tuple(f for f in view.all_findings if f.area_key == tab.area_key)
        area = next((a for a in view.areas if a.key == tab.area_key), None)
        texts = [] if area is None else [area.title, area.unlock, *area.cannot, *(x for f in area.figures for x in (f.label, f.formula))]
    for f in findings:
        texts += [f.text, f.formula, f.source, f.impact, f.next_action]
    return terms_in([*texts, *extra])


def revenue_series(report: dict[str, Any] | None) -> list[tuple[str, Decimal, str]]:
    """(period in the owner's words, net revenue, its money text) for every analysed period that has one."""
    if report is None:
        return []
    idx = _Index(report)
    series: list[tuple[str, Decimal, str]] = []
    with currency_context(report_currency(report)):
        for period in idx.periods:
            metric = idx.ok("net_revenue", period["period_id"])
            if metric is not None:
                series.append((period_words(period), _dec(metric), money_text(_dec(metric))))
    return series
