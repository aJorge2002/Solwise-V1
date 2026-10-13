"""The unified business diagnosis: one owner's private financial report and the business's public website research,
set side by side, with what the evidence supports, how sure that is, what is missing and what to do next.

A pure function of two saved reports. It calls no AI, no website and no database, calculates no money (figures are the
engine's own strings, reached through the existing rule-based patterns and dashboard) and stores nothing.

The rules this module keeps:

* A diagnostic finding is a financial one. It comes from the deterministic patterns over the owner's statement, and
  carries its numbers, formulas, reporting periods and source rows.
* Public research is context beside a finding, never a cause of it. It is attached only by area (a revenue decline is
  placed beside revenue and marketing observations), is cited to its page and quote, is labelled preliminary, and never
  changes a figure or creates a finding. Nothing here says a website observation explains a financial result.
* Evidence that is missing is named and never treated as zero or as a clean result.
* The source of the research (live or test provider) is not recorded in a saved report, so it is always shown as "not
  recorded" and never inferred from the application's current configuration. Gambit verifies none of it.
* The saved financial report is chosen by its saved time. Reports saved in the same second cannot be ordered from
  anything the store keeps (ids are random), so a tie is reported as a tie and no report is diagnosed.
"""

from __future__ import annotations

from typing import Any

from gambit.insights.patterns import Pattern, notable_patterns
from gambit.insights.recommendations import revenue_decline_recommendation
from gambit.insights.viewmodel import build_dashboard

MAX_GAPS = 8
MAX_CONTEXT_ITEMS = 3

# Which of the six consulting areas of the public research sit beside which financial rule. This only chooses what to
# show next to a finding; it asserts no connection between the two.
RULE_AREAS: dict[str, tuple[str, ...]] = {
    "net_loss": ("pricing_optimization", "operational_efficiency", "revenue_growth"),
    "revenue_decline": ("revenue_growth", "marketing_customer_acquisition", "customer_retention", "demand_forecasting"),
    "margin_compression": ("pricing_optimization", "operational_efficiency"),
    "expenses_outpace_revenue": ("operational_efficiency", "pricing_optimization"),
    "expense_group_increase": ("operational_efficiency",),
}

NEXT_ACTIONS: dict[str, str] = {
    "net_loss": ("Open the largest expense lines in the source rows and compare each with the previous period. Decide which "
                 "costs can be cut or deferred, and check whether one-off items explain part of the loss."),
    "revenue_decline": ("Find where revenue fell. From your own sales records compare the two periods by month and by product or "
                        "service, and note whether the drop is across the board or in one place."),
    "margin_compression": ("Compare what you paid for goods and what you charged in the two periods. Check supplier price changes, "
                           "discounts and refunds before deciding whether prices or costs need to move."),
    "expenses_outpace_revenue": ("List the expense groups that grew in the later period and ask, for each, whether the increase was "
                                 "planned. Mark the ones that were not and decide which to review first."),
    "expense_group_increase": ("Open that expense group's lines in the source rows and compare them period to period. Find out whether "
                               "the increase was planned, one-off or ongoing, and who can confirm it."),
}

ASSUMPTIONS = (
    "The statement is the file you uploaded. Solwise has not audited it or confirmed that it is complete.",
    "Amounts are used exactly as the file states them. Anything the file leaves out is unknown, never treated as zero.",
)
COMPARISON_ASSUMPTION = "Periods are compared only where Solwise judged them comparable, as labelled in the file."
UNCERTAINTY = ("This shows what changed, not why. The statement alone cannot say whether the change is a one-off, a timing "
               "difference or a lasting trend.")

READING_NOTES = (
    "Financial figures come only from the statement you uploaded. Public observations come only from the business's own "
    "website pages.",
    "Solwise has found no evidence that anything on the website caused these financial results. Where a public observation "
    "is shown beside a finding, it is a question to check, not an explanation.",
    "Anything that is missing is listed as missing. It is not counted as zero and not counted as fine.",
)

CONTEXT_NOTE = ("A possible area to look at, not shown to cause this financial result. The public observations below were "
                "read from the website and have not been checked against your records.")
CONTEXT_UNRELATED = ("The saved public research has no observation in an area related to this finding, so nothing from the "
                     "website is used for it.")
CONTEXT_NONE = "No public research is saved for this business, so this finding rests on the financial statement alone."

# Saved research does not record which provider made it: ``model_id`` is a constant written for every report, whatever
# produced it, and ``provenance`` has no provider field. Whether a report came from live websites and a live AI model or
# from a test provider therefore cannot be known from the report, and must never be inferred from how the application
# happens to be running now (a report saved by a mock stays a mock report when a live app opens it).
SOURCE_NOT_RECORDED = "Research source not recorded \u2014 independently unverified."
SOURCE_DETAIL = ("This research does not record whether it came from live websites and a live AI model or from a test provider. "
                 "Solwise has not verified it. The quotes were checked word for word against the page text the research was given, "
                 "which says nothing about where that text came from.")


def _unreadable(message: str, area: str, action: str | None = None) -> dict[str, Any]:
    return {"area": area, "text": message, "action": action}


def _research_view(research: dict[str, Any]) -> dict[str, Any]:
    pages = {page["id"]: page for page in research.get("source_pages", [])}

    def citation(entry: dict[str, Any]) -> dict[str, str]:
        page = pages.get(entry.get("page_id"))
        return {"quote": entry.get("quote", ""), "page_id": entry.get("page_id", ""), "url": page["url"] if page else ""}

    hypotheses = [{
        "description": h["description"], "category": h["category"], "category_label": h.get("category_label", h["category"]),
        "quotes": [citation(e) for e in h.get("evidence", [])], "why_it_might_matter": h.get("why_it_might_matter", ""),
        "unverified": h.get("what_is_unverified", ""), "next_research_step": h.get("next_research_step", ""),
    } for h in research.get("hypotheses", [])]
    signals = [{"label": s.get("label", ""), "quote": s.get("quote", ""), "origin": s.get("origin", ""),
                "url": pages.get(s.get("page_id"), {}).get("url", "")} for s in research.get("observed_signals", [])]
    unknowns = [u["text"] if isinstance(u, dict) else str(u) for u in research.get("unknowns", [])]
    has_content = bool(hypotheses or signals)
    return {
        "state": "ok" if has_content else "no_content",
        "evidence_kind": "not_recorded", "kind_label": "Research source not recorded", "kind_note": SOURCE_NOT_RECORDED,
        "kind_detail": SOURCE_DETAIL,
        "preliminary": True,  # Gambit has verified none of it, whichever provider produced it
        "researched_on": str(research.get("researched_at", ""))[:10], "model_id": research.get("model_id", ""),
        "website_url": research.get("website_url", ""), "website_check": research.get("website_verification") or "not recorded",
        "hypotheses": hypotheses, "signals": signals, "unknowns": unknowns,
        "pages": [{"id": p["id"], "url": p["url"], "topic": p.get("topic", "")} for p in research.get("source_pages", [])],
    }


def _context_for(rule: str, research: dict[str, Any] | None) -> dict[str, Any]:
    """Public observations to set beside one finding. ``research`` is the research view, or None when there is none to use."""
    if research is None:
        return {"state": "none", "note": CONTEXT_NONE, "items": []}
    areas = RULE_AREAS.get(rule, ())
    items = [h for h in research["hypotheses"] if h["category"] in areas][:MAX_CONTEXT_ITEMS]
    if not items:
        return {"state": "unrelated", "note": CONTEXT_UNRELATED, "items": []}
    return {"state": "related", "note": CONTEXT_NOTE, "items": items}


def _financial_gaps(report: dict[str, Any]) -> list[dict[str, Any]]:
    """What the statement lacks, as the engine recorded it: one entry per missing category, naming every period it is missing in."""
    labels = {p["period_id"]: p["label"] for p in report["reporting_periods"]}
    grouped: dict[tuple[str, str], list[str]] = {}
    for entry in report["missing_information"]:
        periods = grouped.setdefault((entry["label"], entry["reason"]), [])
        period = labels.get(entry.get("period_id") or "", "")
        if period and period not in periods:
            periods.append(period)
    return [{"area": "financial", "label": label, "action": "complete_statement",
             "text": f"{label}{f' ({chr(59).join(periods)})' if periods else ''}: {reason}"}
            for (label, reason), periods in grouped.items()][:MAX_GAPS]


def _findings(report: dict[str, Any], dashboard: dict[str, Any], patterns: list[Pattern], research: dict[str, Any] | None,
              report_id: str | None) -> list[dict[str, Any]]:
    labels = {p["period_id"]: p["label"] for p in report["reporting_periods"]}
    by_id = {f["id"]: f for f in dashboard["findings"] if f["kind"] == "pattern"}
    source = {"report_id": report_id, "file_label": report["business_label"], "analysed_on": str(report["generated_at"])[:10],
              "units": dashboard["units"]["text"]}
    findings = []
    for pattern in patterns:
        shown = by_id[pattern.id]
        compares = pattern.rule != "net_loss"
        # One finding has a full recommendation so far (M4.2). It reuses this finding's own metric ids and source rows.
        recommendation = revenue_decline_recommendation(report, pattern) if pattern.rule == "revenue_decline" else None
        findings.append({
            "id": pattern.id, "rule": pattern.rule, "severity": pattern.severity, "text": pattern.text, "rule_text": pattern.rule_text,
            "calculations": [{"label": c["label"], "subject": c["subject"], "period": c["period"], "value": c["value"],
                              "formula": c["formula"]} for c in shown["calculations"]],
            "source_lines": [{"source_ref": e["source_ref"], "period": labels.get(e["period_id"], e["period_id"]), "account": e["account"],
                              "category": e["category"], "amount": e["amount"]} for e in shown["evidence"]],
            "source": source,
            "assumptions": list(ASSUMPTIONS) + ([COMPARISON_ASSUMPTION] if compares else []),
            "uncertainty": UNCERTAINTY,
            "public_context": _context_for(pattern.rule, research),
            "next_action": recommendation["action"]["headline"] if recommendation else NEXT_ACTIONS[pattern.rule],
            "recommendation": recommendation,
        })
    return findings


def choose_latest_report(summaries: list[Any]) -> dict[str, Any]:
    """Pick this owner's latest saved report for a business from the store's listing, if the store can say which it is.

    The store keeps a saved time with one-second resolution and a random id, so the only chronology it holds is that
    time. The newest time wins when exactly one report has it. When several share the newest time nothing the store
    keeps says which was saved last (listing order and id order are both arbitrary), so none is chosen: the result is
    ``tied``, listing them in id order for display only, and the owner is asked to resolve it. Never a silent pick.
    ``summaries`` need ``report_id``, ``created_at`` and ``business_label``; their order does not matter.
    """
    if not summaries:
        return {"state": "none", "report_id": None, "saved_at": "", "count": 0, "tied": []}
    newest = max(item.created_at for item in summaries)
    top = sorted((item for item in summaries if item.created_at == newest), key=lambda item: item.report_id)
    if len(top) == 1:
        return {"state": "unique", "report_id": top[0].report_id, "saved_at": newest, "count": len(summaries), "tied": []}
    return {"state": "tied", "report_id": None, "saved_at": newest, "count": len(summaries),
            "tied": [{"report_id": item.report_id, "label": item.business_label, "saved_at": item.created_at,
                      "generated_at": getattr(item, "generated_at", "")} for item in top]}


def choose_report(summaries: list[Any], requested_id: Any) -> dict[str, Any] | None:
    """The owner's explicit choice of one saved report, or None when it is not among ``summaries``.

    ``summaries`` must already be this owner's reports for this one business (the store's own scoped listing), so a report of
    another owner or another business is simply not found. The choice makes no claim about recency: ``same_time_others``
    counts the other reports saved in the very same second, which Gambit cannot rank against it. Nothing is stored.
    """
    chosen = next((item for item in summaries if item.report_id == requested_id), None)
    if chosen is None:
        return None
    same = sum(1 for item in summaries if item.created_at == chosen.created_at and item.report_id != chosen.report_id)
    return {"state": "chosen", "report_id": chosen.report_id, "saved_at": chosen.created_at, "count": len(summaries),
            "same_time_others": same, "tied": []}


def build_diagnosis(*, business_name: str, report: dict[str, Any] | None, report_id: str | None, research: dict[str, Any] | None,
                    selection: dict[str, Any] | None = None, research_problem: str | None = None,
                    financial_problem: str | None = None) -> dict[str, Any]:
    """The diagnosis for one business. ``report`` is the owner's latest verified financial report (or None),
    ``research`` the business's saved website research (or None). ``selection`` is ``choose_latest_report``'s
    answer: when it says ``tied`` no report is passed and the tie is explained. The ``*_problem`` texts say that a saved
    report existed but could not be used; nothing is guessed in its place."""
    gaps: list[dict[str, Any]] = []
    research_view = _research_view(research) if research is not None else None

    if research_problem:
        research_state = {"state": "unreadable", "problem": research_problem}
        gaps.append(_unreadable(f"The saved public research could not be read: {research_problem}", "research", "run_research"))
    elif research_view is None:
        research_state = {"state": "none"}
        gaps.append(_unreadable("No public research has been saved for this business, so no public evidence is part of this "
                                "diagnosis. Run the website research to add it.", "research", "run_research"))
    elif research_view["state"] == "no_content":
        research_state = research_view
        gaps.append(_unreadable("The research could not read enough of the website to make observations, so no public evidence "
                                "is part of this diagnosis.", "research", "run_research"))
    else:
        research_state = research_view

    findings: list[dict[str, Any]] = []
    financial: dict[str, Any]
    if financial_problem:
        financial = {"state": "unreadable", "problem": financial_problem, "kpis": []}
        gaps.insert(0, _unreadable(f"The saved financial report could not be read: {financial_problem}", "financial", "upload_financials"))
    elif selection is not None and selection["state"] == "tied":
        financial = {"state": "ambiguous", "kpis": [], "tied_reports": selection["tied"], "saved_at": selection["saved_at"]}
        gaps.insert(0, _unreadable(f"{len(selection['tied'])} financial reports for this business were saved in the same second "
                                   f"({selection['saved_at']}), and Solwise cannot tell which is newer, so none is used until you choose. Choose "
                                   "one in the Financial evidence section.", "financial", "choose_report"))
    elif report is None:
        financial = {"state": "none", "kpis": []}
        gaps.insert(0, _unreadable("No financial statement has been analyzed for this business yet. Upload a profit-and-loss "
                                   "file to add the financial evidence.", "financial", "upload_financials"))
    else:
        patterns = notable_patterns(report)
        dashboard = build_dashboard(report, patterns)
        analysed = [p for p in dashboard["periods"] if p["status"] == "analyzed"]
        usable = bool(dashboard["latest_period"])
        state = "unusable" if not usable else ("ok" if dashboard["status"] == "complete" else "partial")
        financial = {
            "state": state, "report_id": report_id, "file_label": report["business_label"],
            "analysed_on": str(report["generated_at"])[:10], "latest_period": dashboard["latest_period"],
            "periods": [p["label"] for p in analysed], "kpis": dashboard["kpis"], "units": dashboard["units"],
            "known_figures": dashboard["known_figures"] if state == "partial" else [],
        }
        if selection is not None and selection["state"] == "chosen":
            count, others = selection["count"], selection["same_time_others"]
            note = (f"Chosen by you from {count} saved report{'s' if count != 1 else ''} (saved {selection['saved_at']}). "
                    "Solwise did not select it by date.")
            if others:
                note += (f" It shares its saved time with {others} other report{'s' if others != 1 else ''}, so Solwise cannot say "
                         "which of them is newer.")
            financial["selection_note"] = note
        elif selection is not None and selection["state"] == "unique":
            count = selection["count"]
            financial["selection_note"] = (f"Most recently saved of {count} report{'s' if count != 1 else ''} for this business "
                                           f"(saved {selection['saved_at']}).")
        financial_gaps = _financial_gaps(report)
        if state == "unusable":
            financial_gaps.insert(0, _unreadable("No period in the statement could be analyzed, so there are no financial figures to "
                                                 "use.", "financial", "upload_financials"))
        if len(analysed) == 1:
            financial_gaps.append(_unreadable("Only one period was analyzed, so changes over time cannot be assessed. Upload a "
                                              "statement covering at least two comparable periods to check revenue, margin and "
                                              "expense trends.", "financial", "upload_financials"))
        gaps = financial_gaps + gaps
        findings = _findings(report, dashboard, patterns, research_state if research_state["state"] == "ok" else None, report_id)

    verdict, next_action = _verdict(financial["state"], findings, gaps)
    return {
        "business_name": business_name, "verdict": verdict, "findings": findings, "financial": financial,
        "research": research_state, "gaps": gaps[:MAX_GAPS * 2], "next_action": next_action, "reading_notes": list(READING_NOTES),
    }


def _verdict(financial_state: str, findings: list[dict[str, Any]], gaps: list[dict[str, Any]]) -> tuple[dict[str, str], dict[str, str]]:
    if findings:
        count = len(findings)
        headline = (f"Your financial statement supports {count} finding{'s' if count != 1 else ''}. "
                    "The first is the most serious.")
        return ({"state": "finding", "headline": headline},
                {"kind": "review_finding", "text": findings[0]["next_action"]})
    if financial_state == "ok":
        headline = ("Solwise's checks found no issue in the periods analyzed. That is not a clean bill of health: the checks are "
                    "few and the statement is unaudited.")
        return ({"state": "no_issue", "headline": headline},
                {"kind": "add_evidence", "text": "Add another period, or run the public research if you have not, so that more of the "
                                                 "business can be checked."})
    if financial_state == "ambiguous":
        return ({"state": "insufficient", "headline": "Solwise cannot tell which of your financial reports for this business is "
                 "newer, so there is not enough evidence to diagnose it yet."},
                {"kind": "choose_report", "text": "Choose the report to diagnose in the Financial evidence section. Your choice applies to "
                 "this page only; to make one the default, delete the other report or upload the statement again."})
    if financial_state == "partial":
        missing = [g["label"].lower() for g in gaps if g.get("action") == "complete_statement"]
        what = ", ".join(dict.fromkeys(missing)) or "the missing categories"
        return ({"state": "insufficient", "headline": "The statement is missing figures the checks need, so there is not enough "
                 "evidence to diagnose this business yet."},
                {"kind": "complete_statement", "text": f"Add the missing lines to your statement ({what}) and upload it again. "
                 "State an explicit 0 where a category truly has no amount."})
    return ({"state": "insufficient", "headline": "There is not enough financial evidence to diagnose this business yet."},
            {"kind": "upload_financials", "text": "Upload a profit-and-loss statement for this business, with at least two comparable "
                                                  "periods, to get a diagnosis."})
