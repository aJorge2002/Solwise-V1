"""The Overview's page model (2026-10-20 redesign): business summary, a few metrics, up to three findings with their evidence,
what needs the owner's attention, where to go deeper, and the "Just added" list of the latest upload.

It reads the owner's own saved data through the stores it is given (never a network call, never an AI call) and assembles
figures the engine and the sales readers already calculated. A part that cannot be built is left out and logged by its
exception type only; the rest of the page still works."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from gambit.assumptions import from_json
from gambit.insights.availability import areas_availability
from gambit.insights.changes import build_changes, build_signals
from gambit.insights.overview_findings import (Finding, consolidate, pl_findings, pl_priority_finding, sales_findings,
                                               sales_top_product)
from gambit.insights.owner_overview import Metric, build_owner_overview, takeaway_text
from gambit.insights.patterns import currency_context, money_text, notable_patterns
from gambit.insights.sales_overview import build_overview
from gambit.insights.viewmodel import build_dashboard, line_evidence
from gambit.web import upload_summary
from gambit.web.home_glance import date_text
from gambit.web.home_page import DASHBOARD_TABS
from gambit.web.owner_refs import saved_owner_refs
from gambit.web.sales_flow import upload_currency

log = logging.getLogger(__name__)
SHOWN_FINDINGS = 3
GENERIC_NAMES = {"", "unnamed business", "untitled analysis"}
AREA_TO_TAB = {"retention": "customers", "revenue": "revenue", "marketing": "marketing", "efficiency": "efficiency",
               "demand": "busy", "pricing": "pricing"}
AREA_BLURB = {"revenue": "What you earned and how it changed", "marketing": "What you spend to win customers",
              "efficiency": "How much of each sale you keep", "retention": "Who comes back, and who has slipped away",
              "demand": "Your busy and quiet times", "pricing": "How price changes moved sales"}


def _source_name(sources: Callable[[], Any] | None, owner: str, kind: str, report_id: str) -> str:
    if sources is None:
        return ""
    try:
        saved = sources().get(owner, kind, report_id)
    except Exception as exc:
        log.warning("Overview: a saved source could not be read (%s)", type(exc).__name__)
        return ""
    return (saved.filename or "") if saved is not None else ""


def _confirm_questions(sources: Callable[[], Any] | None, owner: str, kind: str, report_id: str) -> list[Any]:
    """The material doubts still open on a saved report (shown on the report as "1 thing to confirm")."""
    if sources is None:
        return []
    try:
        saved = sources().get(owner, kind, report_id)
    except Exception as exc:
        log.warning("Overview: a saved reading could not be read (%s)", type(exc).__name__)
        return []
    return [a for a in from_json(saved.assumptions_json) if a.confirm] if saved is not None else []


def _business_name(data: Any, home_files: list[Any]) -> str:
    """The name on the profit and loss the overview shows; never another report's name (it may be another business)."""
    label = (getattr(data.summary, "business_label", "") or "").strip() if data.summary is not None else ""
    return "" if label.casefold() in GENERIC_NAMES else label


def _sales_takeaway(metrics: list[Metric], changes: Any | None) -> str:
    """A sales file's one sentence: its total for the dates it covers, then how the latest complete month moved."""
    lead = next((m for m in metrics if m.value is not None), None)
    if lead is None:
        return ""
    text = f"{lead.name} were {lead.value} from {lead.period}." if " to " in lead.period else f"{lead.name} were {lead.value} in {lead.period}."
    if changes is not None and changes.change_percent is not None and changes.change:
        text += f" {changes.month} sales {'rose' if changes.change > 0 else 'fell'} {abs(changes.change_percent)}% on {changes.before}."
    return text


QUESTIONS = {   # one specific follow-up per kind of finding; {period} is the Overview's period, {spans} the finding's periods
    "net_loss": "Which costs made up the loss in {period}?",
    "revenue_decline": "Which lines changed most when net revenue fell ({spans})?",
    "margin_compression": "What changed in my costs when the margin narrowed ({spans})?",
    "expenses_outpace_revenue": "Which costs grew faster than revenue ({spans})?",
    "expense_group_increase": "Which cost lines rose the most ({spans})?",
}


def finding_question(f: Finding, period: str) -> str:
    """The follow-up a finding invites, naming its own periods so the answer is about the same months."""
    template = QUESTIONS.get(f.rule)
    if template and (period or "{period}" not in template):
        return template.format(period=period, spans=f.evidence.period)
    return f"Explain this finding: {f.title} ({f.evidence.period})." if f.evidence.period else f"Explain this finding: {f.title}."


def _questions(findings: list[Finding], story: dict[str, Any] | None) -> list[str]:
    """Up to three questions worth asking about these results, taken from the findings shown (never generic filler)."""
    period = (story or {}).get("period") or ""
    out = [finding_question(f, period) for f in findings]
    if story and story.get("previous") and len(out) < 3:
        out.append(f"What changed most between {story['previous']} and {period}?")
    seen: list[str] = []
    for q in out:
        if q not in seen:
            seen.append(q)
    return seen[:3]


def build(owner: str, data: Any, home: dict[str, Any], *, books: Callable[[], Any], sources: Callable[[], Any] | None,
          held_get: Callable[[str], Any], link: Callable[..., str], session: Any, chart: Callable[[Any], Any]) -> dict[str, Any]:
    sales_ov = changes = None
    currency = upload_currency(data.upload) if data.upload is not None else "USD"
    if data.upload is not None:
        sales_ov = build_overview(data.upload, data.lines)
        changes = build_changes(data.lines)
    ov = build_owner_overview(report=data.report, summary=data.summary, upload=data.upload, sales=sales_ov,
                              sales_currency=currency, changes=changes, held=home["pending"], link=link)
    page: dict[str, Any] = {"ov": ov, "chart": None, "findings": [], "all_findings": [], "attention": [], "deeper": [],
                            "other_reports": [], "sales_line": None,
                            "metrics": list(ov.metrics), "summary": {}, "business": _business_name(data, home["files"])}
    if ov.chart is not None:
        try:
            page["chart"] = chart(ov.chart)
        except Exception as exc:
            log.warning("Overview: the chart could not be drawn (%s)", type(exc).__name__)

    findings: list[Finding] = []
    pl_url = link("financial_report", report_id=data.summary.report_id) if data.summary is not None else ""
    if ov.kind == "pl" and data.report is not None and data.summary is not None:
        try:
            refs = saved_owner_refs(data.report, books().line_sources(owner, data.summary.report_id))
            dashboard = build_dashboard(data.report, notable_patterns(data.report), None, refs)
            name = _source_name(sources, owner, "pl", data.summary.report_id)
            source = "Profit and loss" + (f" · {name}" if name else f" · saved {date_text(data.summary.created_at[:10])}")
            every = pl_findings(dashboard, data.report, source=source, report_url=pl_url)
            page["all_findings"] = list(every)
            findings += consolidate(every, total=ov.extra.get("pl_count", 0), unit=ov.extra.get("pl_unit", "period"))
            priority = ov.extra.get("priority")
            if not findings and priority is not None:
                start = pl_priority_finding(priority, report_url=pl_url, source=source,
                                            lines=line_evidence(data.report, list(priority.metric_ids), refs),
                                            labels={p["period_id"]: p["label"] for p in data.report.get("reporting_periods") or []})
                if start is not None:
                    findings.append(start)
        except Exception as exc:
            log.warning("Overview: profit and loss findings could not be built (%s)", type(exc).__name__)
    sales_url = link("sales_overview", sales_id=data.upload.upload_id) if data.upload is not None else ""
    if data.upload is not None and sales_ov is not None:
        try:
            name = _source_name(sources, owner, "sales", data.upload.upload_id)
            source = "Sales" + (f" · {name}" if name else f" · saved {date_text(data.upload.created_at[:10])}")
            span = ov.extra.get("sales_span", "")
            found = sales_findings(changes=changes, signals=build_signals(data.lines), lines=data.lines, currency=currency,
                                   source=source, span=span, report_url=sales_url)
            if not found and not findings:
                top = sales_top_product(sales_ov, currency=currency, source=source, span=span, lines=data.lines, report_url=sales_url)
                found = [top] if top is not None else []
            findings += found
            page["all_findings"] += found
            if ov.kind == "pl":   # the sales file's total has its own dates: said on its own line, never beside a month's revenue
                lead = next((f for f in sales_ov.totals if f.figure_id == "net_sales"), None)
                if lead is not None and lead.value is not None:
                    with currency_context(currency):
                        page["sales_line"] = {"label": lead.label, "value": money_text(lead.value), "span": span, "url": sales_url}
        except Exception as exc:
            log.warning("Overview: sales findings could not be built (%s)", type(exc).__name__)
    page["findings"] = findings

    # A. the summary: what the numbers cover, when they were last updated, and the one thing to take away
    latest_saved = next((f.when for f in home["files"] if f.action != "Finish checking"), "")
    covers = []
    if ov.kind == "pl":
        compared = ov.extra.get("pl_compared")
        covers.append({"label": "Profit and loss", "value": ov.extra.get("pl_latest", ""),
                       "note": f"compared with {compared}" if compared else "no earlier period to compare with"})
    if data.upload is not None:
        covers.append({"label": "Sales", "value": ov.extra.get("sales_span", ""),
                       "note": ov.extra.get("sales_compared") and f"latest month: {ov.extra['sales_compared']}" or ""})
    headline = takeaway_text(ov.extra.get("pl_story")) if ov.kind == "pl" else _sales_takeaway(page["metrics"], changes)
    page["summary"] = {"covers": covers, "updated": latest_saved, "headline": headline,
                       "source_url": pl_url if ov.kind == "pl" else sales_url}
    # what would show more (the overview builder's own suggestions, without the "finish checking" one shown above)
    page["see_more"] = [st for st in ov.steps if "#upload" in st.url]

    page["just_added"] = upload_summary.rows(upload_summary.current(session, owner), files=home["files"], held_get=held_get,
                                             check_url=lambda upload_id: link("financial_check", upload_id=upload_id))
    # a held file always belongs to the latest upload (a new upload replaces older ones), so when "Just added" lists one,
    # it is not repeated below
    held_listed = any(r["status"] == "attention" and r["action"] == "Answer and save" for r in page["just_added"])

    # what needs the owner (files waiting for an answer, a reading to confirm, figures that could not be calculated)
    for f in home["files"]:
        if f.action == "Finish checking" and not held_listed:
            page["attention"].append({"title": f"{f.title} is waiting for you", "text": f"{f.detail}. Nothing is saved from it until you answer.",
                                      "action": "Answer and save", "url": f.url})
    for kind, report_id, url, label in (("pl", data.summary.report_id if data.summary else None, pl_url, "profit and loss"),
                                        ("sales", data.upload.upload_id if data.upload else None, sales_url, "sales file")):
        if report_id:
            for q in _confirm_questions(sources, owner, kind, report_id)[:1]:
                page["attention"].append({"title": f"Confirm how your {label} was read", "text": f"{q.label} {q.evidence}".strip(),
                                          "action": "Confirm", "url": url + "#read-confirm-title"})
    if ov.kind == "pl" and data.report is not None and data.report.get("result_status") == "partial":
        page["attention"].append({"title": "Some figures could not be calculated",
                                  "text": "They are shown as Not available with the reason, never as zero.",
                                  "action": "See what is missing", "url": pl_url + "#fin-missing-title"})

    # E. going deeper: each area with what it can honestly show now, then the report pages themselves
    try:
        for a in areas_availability(report=data.report, lines=data.lines, upload=data.upload):
            page["deeper"].append({"title": a.title, "blurb": AREA_BLURB.get(a.key, ""), "status": a.status, "tone": a.tone,
                                   "reason": a.reason, "url": link("dashboard", tab=AREA_TO_TAB[a.key])})
    except Exception as exc:
        log.warning("Overview: area availability could not be built (%s)", type(exc).__name__)
    used = {pl_url, sales_url}
    page["other_reports"] = [f for f in home["files"] if f.action != "Finish checking" and f.url not in used][:6]
    page["reports_used"] = [x for x in ((data.summary and "Profit and loss", pl_url), (data.upload and "Sales report", sales_url)) if x[0]]

    # F. the follow-up: which reports an answer reads (the chosen P&L and sales file only), and questions from the findings
    saved_count = sum(1 for f in home["files"] if f.action != "Finish checking")
    scope = ([f"Profit and loss, {ov.extra.get('pl_span', '')}".rstrip(", ")] if ov.kind == "pl" else [])         + ([f"Sales, {ov.extra.get('sales_span', '')}".rstrip(", ")] if data.upload is not None else [])
    page["ask"] = {"scope": scope, "left_out": max(0, saved_count - len(scope)), "saved": saved_count,
                   "questions": _questions(findings[:SHOWN_FINDINGS], ov.extra.get("pl_story")),
                   # "none" keeps a report the owner left out of the Overview out of Sol's answer too
                   "report_id": data.summary.report_id if data.summary is not None else ("none" if data.reports else ""),
                   "sales_id": data.upload.upload_id if data.upload is not None else ("none" if data.uploads else "")}
    period = (ov.extra.get("pl_story") or {}).get("period") or ""
    page["finding_q"] = {f.id: finding_question(f, period) for f in findings + page["all_findings"]}
    # the report picker names each profit and loss by the period it covers, not only the day it was saved
    periods = {f.url.rstrip("/").rsplit("/", 1)[-1]: f.period for f in home["files"] if f.kind == "Profit and loss"}
    page["report_options"] = [{"id": r.report_id, "selected": data.summary is not None and r.report_id == data.summary.report_id,
                               "label": (periods.get(r.report_id) or "Period not detected") + f" · saved {date_text(r.created_at[:10])}"
                               + (f" · {r.business_label}" if (r.business_label or "").casefold() not in GENERIC_NAMES else "")}
                              for r in data.reports]

    return page
