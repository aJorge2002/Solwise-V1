"""An actionable recommendation for one existing finding: declining net revenue between two valid periods (M4.2).

A pure function of the saved financial report and the pattern that flagged the decline. It calls no AI and no website,
stores nothing and calculates no money: every figure it prints is a metric the engine already produced or a row amount
the file already holds, formatted by the same helpers as the dashboard. It only reads, compares for direction (fell,
rose, unchanged) and arranges.

What it keeps apart, so an owner can tell them apart:

* **Observed**: what the statement itself shows, each item cited to its metric ids or source rows.
* **Possible explanations**: always labelled "not proven", each with what would support it and the data that would
  test it. A profit-and-loss statement shows that revenue fell and where in the statement it sits; it cannot show why.
  So no cause is ever established here, and nothing outside the statement (public website research included) is used
  as evidence for one.
* **Not known**: the data that would be needed and whether Gambit holds it.
* **Next step**: an investigation (or, if the revenue detail is unreadable, a request for the missing data), never a fix
  that the evidence does not support.
* **Measure**: baselines taken from the statement and a follow-up check. No numerical target is invented.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from gambit.insights.patterns import Pattern, currency_context, money_text, percent_text, report_currency

NOT_PROVEN = "not proven"
NOT_HELD = "Solwise does not have this"
NOT_IN_FILE = "not in the file"
NOT_PROVIDED = "not provided"


def _money(metric: dict[str, Any] | None) -> Decimal | None:
    if metric is None or metric.get("status") != "ok" or metric.get("value") is None:
        return None
    return Decimal(str(metric["value"]))


def _direction(earlier: Decimal, later: Decimal) -> str:
    return "fell" if later < earlier else "rose" if later > earlier else "unchanged"


def _revenue_lines(report: dict[str, Any], earlier_id: str, later_id: str) -> list[dict[str, str]]:
    """The file's own revenue rows, matched by account name across the two periods. Direction only: no arithmetic."""
    by_account: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for line in report["provenance_summary"]["lines"].values():
        if line["category"] != "revenue" or line["period_id"] not in (earlier_id, later_id):
            continue
        by_account.setdefault(line["account"], {earlier_id: [], later_id: []})[line["period_id"]].append(line)

    def shown(rows: list[dict[str, Any]]) -> tuple[Decimal | None, str, str]:
        if not rows:
            return None, NOT_IN_FILE, ""
        if len(rows) > 1:
            return None, "several rows", ", ".join(r["source_ref"] for r in rows)
        row = rows[0]
        if row["amount"] is None:
            return None, NOT_PROVIDED, row["source_ref"]
        amount = Decimal(str(row["amount"]))
        return amount, money_text(amount), row["source_ref"]

    out = []
    for account, periods in by_account.items():
        before, before_text, before_ref = shown(periods[earlier_id])
        after, after_text, after_ref = shown(periods[later_id])
        if not periods[earlier_id] and periods[later_id]:
            direction = "only in the later period"
        elif periods[earlier_id] and not periods[later_id]:
            direction = "only in the earlier period"
        elif before is None or after is None:
            direction = "cannot be compared"  # a missing or repeated amount is never read as zero
        else:
            direction = _direction(before, after)
        out.append({"account": account, "earlier": before_text, "later": after_text, "direction": direction,
                    "earlier_ref": before_ref, "later_ref": after_ref})
    return out


def _lines_observation(lines: list[dict[str, str]]) -> dict[str, Any]:
    fell = [r["account"] for r in lines if r["direction"] == "fell"]
    count = len(lines)
    others = [f"{r['account']} {r['direction']}" for r in lines if r["direction"] != "fell"]
    if fell:
        text = f"{len(fell)} of {count} revenue line{'s' if count != 1 else ''} fell: {', '.join(fell)}."
        if others:
            text += f" Not fallen: {'; '.join(others)}."
    else:
        text = f"No revenue line fell ({'; '.join(others)})."
    refs = [ref for r in lines for ref in (r["earlier_ref"], r["later_ref"]) if ref]
    return {"text": text, "citations": refs}


def _hypotheses(state: str, adjustments_also_rose: bool) -> list[dict[str, Any]]:
    def item(text: str, supports: str, needs: str) -> dict[str, Any]:
        return {"text": text, "status": NOT_PROVEN, "would_support": supports, "data_needed": needs, "gambit_has_data": False}

    if state == "gross_revenue_fell":
        items = [
            item("Fewer sales may have been made: fewer customers, visits or orders.",
                 "The number of sales falling by a similar amount to revenue.", "Number of sales or transactions by month, both periods."),
            item("Lower prices or more discounting may have reduced what was received per sale.",
                 "A lower average sale value, or more discounts, while the number of sales held.", "Prices, discounts and quantities sold."),
            item("One product, service or customer group may have sold less than before, or stopped.",
                 "The fall concentrated in one product, service or customer group.",
                 "Sales by product or service, and by customer or customer group."),
            item("Timing may differ between the periods: seasonality, a one-off large sale or event, or part of a period when "
                 "the business was not fully trading.", "Monthly sales showing an unusual month or a gap in either period.",
                 "Sales by month, both periods."),
            item("Conditions outside the business may have reduced demand, such as local competition or events.",
                 "Specific events that line up with when sales fell.", "Your own knowledge of those events; it is in no file Solwise holds."),
        ]
        if adjustments_also_rose:
            items.append(item("Higher refunds or revenue adjustments may have contributed as well.",
                              "Refund entries rising in the later period.", "Refund entries with date, amount and reason."))
        return items
    if state == "adjustments_rose":
        return [
            item("More refunds or returns may have been given, for example after problems with a product or service.",
                 "More refund entries, or larger ones, grouped under a few reasons.", "Refund entries with date, amount and reason."),
            item("A one-off refund or credit may have been recorded in the later period.",
                 "A small number of unusually large entries.", "Refund entries with date, amount and reason."),
            item("Refunds may have been recorded differently from one period to the next, for example a bookkeeping change.",
                 "The same kinds of refunds appearing in a different account or period.", "Refund entries, and how your records handled them."),
        ]
    return []


def revenue_decline_recommendation(report: dict[str, Any], pattern: Pattern) -> dict[str, Any]:
    with currency_context(report_currency(report)):  # 2026-10-12: figures in the report's own currency
        return _revenue_decline_recommendation(report, pattern)


def _revenue_decline_recommendation(report: dict[str, Any], pattern: Pattern) -> dict[str, Any]:
    """The recommendation for one ``revenue_decline`` pattern. ``pattern.metric_ids`` are the engine's own ids for the
    percentage change and the two net-revenue metrics; everything else is looked up from the report by those."""
    metrics = {m["id"]: m for m in report["metrics"]}
    labels = {p["period_id"]: p["label"] for p in report["reporting_periods"]}
    pct_id, older_id, newer_id = pattern.metric_ids[0], pattern.metric_ids[1], pattern.metric_ids[2]
    earlier, later = metrics[older_id]["period_id"], metrics[newer_id]["period_id"]
    label_before, label_after = labels.get(earlier, earlier), labels.get(later, later)
    net_before, net_after = _money(metrics[older_id]), _money(metrics[newer_id])
    gross_ids = [f"total_revenue.v1:{earlier}", f"total_revenue.v1:{later}"]
    adjust_ids = [f"revenue_adjustments.v1:{earlier}", f"revenue_adjustments.v1:{later}"]
    gross_before, gross_after = (_money(metrics.get(i)) for i in gross_ids)
    adj_before, adj_after = (_money(metrics.get(i)) for i in adjust_ids)
    change = metrics.get(pct_id)

    observed: list[dict[str, Any]] = []
    if net_before is not None and net_after is not None:
        share = f" ({percent_text(abs(Decimal(str(change['value']))))})" if change and change.get("status") == "ok" else ""
        observed.append({"text": f"Net revenue fell{share} from {money_text(net_before)} in {label_before} to {money_text(net_after)} "
                                 f"in {label_after}.", "citations": [older_id, newer_id, pct_id]})
    known = None not in (gross_before, gross_after, adj_before, adj_after)
    if known:
        observed.append({"text": f"Gross revenue (total sales recorded before any refunds) was {money_text(gross_before)} in {label_before} "
                                 f"and {money_text(gross_after)} in {label_after}: {_direction(gross_before, gross_after)}.",
                         "citations": gross_ids})
        observed.append({"text": f"Revenue adjustments (such as refunds) were {money_text(adj_before)} in {label_before} and "
                                 f"{money_text(adj_after)} in {label_after}: {_direction(adj_before, adj_after)}.", "citations": adjust_ids})
    lines = _revenue_lines(report, earlier, later)
    if lines:
        observed.append(_lines_observation(lines))
    comparable = f"period_comparability.v1:{earlier}:{later}"
    if metrics.get(comparable, {}).get("value") is True:
        observed.append({"text": f"Solwise judged {label_before} and {label_after} comparable (same type and accounting basis), so the "
                                 "two figures can be set side by side.", "citations": [comparable]})

    if not known:
        state = "unknown"
    elif gross_after < gross_before:
        state = "gross_revenue_fell"
    elif adj_after > adj_before:
        state = "adjustments_rose"
    else:
        state = "unknown"

    sits = {
        "gross_revenue_fell": "Gross revenue fell, so the decline is in the sales the statement records, not only in refunds.",
        "adjustments_rose": "Gross revenue did not fall. The decline comes from revenue adjustments, such as refunds, rising.",
        "unknown": "The statement does not let Solwise say whether the decline is in gross revenue or in refunds and adjustments.",
    }[state]
    if state == "gross_revenue_fell" and known and adj_after > adj_before:
        sits += " Revenue adjustments also rose."

    held = {"data": "Revenue by line, earlier and later period", "why": "Shown above, taken from your file.", "in_statement": True}
    if state == "adjustments_rose":
        gaps = [held,
                {"data": "Refund entries with date, amount and reason", "in_statement": False,
                 "why": "To see which refunds rose and what each was for."},
                {"data": "The sales those refunds relate to", "in_statement": False,
                 "why": "To tell refunds of earlier sales from refunds of recent ones."}]
        action = {
            "headline": "Find out why refunds and revenue adjustments rose before changing anything.",
            "steps": [f"List every refund or adjustment entry for {label_before} and {label_after} with its date, amount and stated reason.",
                      "Group the entries by reason, and note which are one-off and which repeat.",
                      "Check whether any entries relate to sales from the earlier period, or were recorded differently between periods.",
                      "Do not change refund policy or prices yet: decide what to do after the reasons are clear."],
            "data_to_collect": [f"Refund entries with date, amount and reason. {NOT_HELD}.", f"The sales those refunds relate to. {NOT_HELD}."],
        }
        success = ("The investigation succeeds when you can name the reasons behind the refunds and adjustments that rose, and can "
                   "check that they account for the fall in net revenue between the two periods.")
    elif state == "gross_revenue_fell":
        gaps = [held,
                {"data": "Sales by month", "in_statement": False, "why": "To see when sales fell and whether timing explains it."},
                {"data": "Sales by product or service", "in_statement": False,
                 "why": "To see whether the fall is in one offering. Your revenue lines above may already show part of this."},
                {"data": "Sales by customer or customer group", "in_statement": False,
                 "why": "To see whether a customer or group sold less."},
                {"data": "Prices and quantities sold", "in_statement": False,
                 "why": "To separate fewer sales from lower prices."}]
        action = {
            "headline": "Find out when and where revenue fell, month by month and by product or customer, before changing anything.",
            "steps": [f"From your sales, point-of-sale or accounting records, list sales by month for {label_before} and {label_after}.",
                      "Split each month by product or service and, if you track them, by customer or customer group or sales channel.",
                      "Mark the months, products, services or customers whose sales fell. If the fall sits in one place, look there "
                      "first; if it is spread evenly, look at prices and the number of sales instead.",
                      "Check what happened in those months using your own records and notes: price changes, closures, staffing, "
                      "stock or supplier problems, a lost customer.",
                      "Do not change prices, marketing or staffing yet: decide what to do after the data shows where the fall happened."],
            "data_to_collect": [f"Sales by month, both periods. {NOT_HELD}.",
                                f"Sales by product or service. {NOT_HELD}; your revenue lines above may already show part of it.",
                                f"Sales by customer or customer group. {NOT_HELD}.", f"Prices and quantities sold. {NOT_HELD}."],
        }
        success = ("The investigation succeeds when you can name the months and the products, services or customers where sales fell, "
                   "and can check that those places account for the fall in net revenue between the two periods.")
    else:
        gaps = [{"data": "Gross revenue, per period", "in_statement": False, "why": "The statement's gross revenue could not be read."},
                {"data": "Refunds and revenue adjustments, per period", "in_statement": False,
                 "why": "The statement's refunds and adjustments could not be read."}]
        action = {
            "headline": "Get the missing revenue detail before drawing any conclusion.",
            "steps": ["Make sure your statement has gross revenue lines and refunds or revenue adjustments lines for both periods, "
                      "stating an explicit 0 where there are none, and upload it again.",
                      "Nothing can be suggested about why revenue fell until Solwise can see where in the statement it fell."],
            "data_to_collect": ["Gross revenue lines for both periods.", "Refunds and revenue adjustments lines for both periods (an explicit 0 if none)."],
        }
        success = ("The step succeeds when the statement shows gross revenue and refunds for both periods and Solwise can say where "
                   "the fall sits.")

    reason = ("A profit-and-loss statement shows that revenue fell and where in the statement it sits, but not why. No cause is "
              "established, so Solwise recommends an investigation, not a fix.")
    if state == "unknown":
        reason = ("Revenue detail is missing or unreadable, so Solwise cannot even place the decline within the statement. No cause is "
                  "established and nothing is recommended beyond obtaining the missing data.")
    follow_up = (f"After you act, upload the next period's statement in the same format. This page compares it with the latest period "
                 f"({money_text(net_after) if net_after is not None else NOT_PROVIDED}, {label_after}) on the same basis. Repeat the same "
                 "breakdown to see whether the part you acted on changed. You decide what change would count as useful.")
    return {
        "kind": {"gross_revenue_fell": "investigate_sales_breakdown", "adjustments_rose": "review_revenue_adjustments",
                 "unknown": "obtain_revenue_detail"}[state],
        "cause_established": False,
        "where_it_sits": {"state": state, "text": sits},
        "observed": observed,
        "revenue_lines": lines,
        "hypotheses": _hypotheses(state, known and adj_after > adj_before),
        "gaps": gaps,
        "sufficiency": {
            "corrective_action_supported": False, "reason": reason,
            "checks": [{"item": "Gross revenue and refunds, each period", "available": known},
                       {"item": "Revenue by line, each period", "available": bool(lines)},
                       {"item": "Sales by month, product or service, or customer", "available": False},
                       {"item": "Public website research as evidence of a cause", "available": False}],
        },
        "action": action,
        "measure": {
            "success": success, "follow_up": follow_up, "target": None, "target_note": "No target is set: Solwise does not invent one.",
            "baseline": [{"label": "Net revenue", "value": money_text(net_before) if net_before is not None else NOT_PROVIDED, "period": label_before},
                         {"label": "Net revenue", "value": money_text(net_after) if net_after is not None else NOT_PROVIDED, "period": label_after}],
        },
    }
