"""The Overview's findings (2026-10-20 redesign): up to three things worth the owner's attention, each with what changed, why
it matters, a practical next check, what it does not show, and the evidence behind it.

Pure: built only from what the engine and the sales readers already worked out (the profit and loss report's rule-based
patterns with their calculations and source lines, the sales file's month-on-month change and signals with their rows) and
a few fixed sentences written by Solwise. Nothing is estimated. A measured fact (the headline) is kept apart from what might
explain it (the caution), and the caution never names a cause as proven."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, getcontext
from typing import Any

from gambit.insights.patterns import currency_context, money_text, report_currency

MAX_EVIDENCE_ROWS = 12
SALES_CHANGE_FLOOR = Decimal(5)      # a month-on-month change in sales smaller than this (in %) is not called a finding


@dataclass(frozen=True, slots=True)
class Calc:
    label: str
    period: str
    value: str
    formula: str


@dataclass(frozen=True, slots=True)
class Row:
    where: str          # "cell C7", "row 12 of your file"; never invented
    label: str          # the account, or the product and date of a sale
    period: str
    amount: str


@dataclass(frozen=True, slots=True)
class Evidence:
    source: str                     # the report kind and the file it came from
    period: str
    calculation: str                # the calculation in words an owner can follow
    calcs: tuple[Calc, ...]
    rows: tuple[Row, ...]
    rows_note: str                  # "Showing 12 of 40 rows." or ""
    limits: tuple[str, ...]
    report_url: str


@dataclass(frozen=True, slots=True)
class Finding:
    id: str
    title: str          # short: "Net revenue fell"
    statement: str      # the measured fact, with its size and period
    tone: str           # "down" | "up" | "attention" | "neutral"
    why: str            # why it matters
    next_check: str     # a practical next check
    caution: str        # what it does not show; possible explanations are never presented as causes
    evidence: Evidence
    # 2026-10-24 (simpler Overview): the engine pattern behind a P&L finding (for "Make a plan"), its rule, and whether it
    # touches the period the Overview leads with; repeated rules are folded into one trend (``consolidate``)
    pattern: str = ""
    rule: str = ""
    latest: bool = False
    position: int = -1
    count: int = 1


# ---------------------------------------------------------------- profit and loss

PL_TITLES = {"net_loss": "A loss for the period", "revenue_decline": "Net revenue fell",
             "margin_compression": "Margin narrowed", "expenses_outpace_revenue": "Costs grew faster than revenue",
             "expense_group_increase": "A cost group rose sharply"}
PL_WHY = {
    "net_loss": "Costs were higher than income in this period. A loss that repeats has to be covered from somewhere, such as "
                "savings or borrowing.",
    "revenue_decline": "Less revenue leaves less to cover costs that do not fall with sales, such as rent and wages.",
    "margin_compression": "Each dollar of sales now keeps less after costs, so profit can fall even when sales hold steady.",
    "expenses_outpace_revenue": "When costs grow faster than revenue, profit shrinks even in a period when sales grow.",
    "expense_group_increase": "This group is a large share of your costs, so a rise here moves profit noticeably.",
}
PL_CAUTION = {
    "net_loss": "This shows that a loss happened, not why. One period can include one-off or seasonal costs.",
    "revenue_decline": "Your profit and loss shows the fall, not its cause. Prices, the number of sales, the season or one "
                       "large customer could each explain it.",
    "margin_compression": "The file does not say whether prices, costs or the mix of what you sold moved the margin.",
    "expenses_outpace_revenue": "Some increases may have been planned, such as hiring or stocking up. The file cannot tell.",
    "expense_group_increase": "A rise is not the same as waste. It may be a price change, more activity or a one-off bill.",
}
PL_CALCULATION = {
    "net_loss": "Net profit is net revenue minus all expenses, plus any other income. Below zero, it is a loss.",
    "revenue_decline": "The change is the later period's net revenue minus the earlier one, as a share of the earlier one.",
    "margin_compression": "A margin is profit as a share of net revenue. The change is in percentage points, not a percentage "
                          "of a percentage.",
    "expenses_outpace_revenue": "Each growth rate is the later total minus the earlier one, as a share of the earlier one.",
    "expense_group_increase": "The group total adds up the lines your file puts in that group, in each period.",
}
PL_TONE = {"net_loss": "down", "revenue_decline": "down", "margin_compression": "down", "expenses_outpace_revenue": "attention",
           "expense_group_increase": "attention"}
PL_LIMITS = ("Calculated from the figures in your file with fixed formulas. It is not an audit.",
             "Profit is not the same as cash in the bank.")


def _amount(text: Any) -> str:
    """An engine amount ("15691.23") as money in the page's currency; anything else ("not provided") as written."""
    try:
        return money_text(Decimal(str(text)))
    except (ArithmeticError, ValueError):
        return str(text or "")


def _pl_rows(evidence: Sequence[dict[str, Any]], labels: dict[str, str]) -> tuple[tuple[Row, ...], str]:
    rows = tuple(Row(str(e.get("source_ref") or ""), str(e.get("account") or ""), labels.get(str(e.get("period_id")), ""),
                     _amount(e.get("amount"))) for e in evidence[:MAX_EVIDENCE_ROWS])
    note = f"Showing {len(rows)} of {len(evidence)} lines." if len(evidence) > len(rows) else ""
    return rows, note


def _period_words(report: dict[str, Any]) -> tuple[dict[str, str], dict[str, int]]:
    """{engine period label: the owner's words ("March 2025")} and {label: position, oldest first} for a saved report."""
    from gambit.insights.chat import period_words   # chat imports this package's neighbours
    periods = sorted(report.get("reporting_periods") or [], key=lambda p: (p["start_date"], p["end_date"]))
    return {p["label"]: period_words(p) for p in periods}, {p["label"]: i for i, p in enumerate(periods)}


def latest_first(report: dict[str, Any], patterns: Sequence[Any]) -> list[Any]:
    """Patterns in the Overview's order (2026-11-17, one ranking on every page): what touches the latest period first,
    then the most serious, then the most recent, then the engine's own order. Nothing is dropped or reworded."""
    periods = sorted(report.get("reporting_periods") or [], key=lambda p: (p["start_date"], p["end_date"]))
    position = {p["period_id"]: i for i, p in enumerate(periods)}
    metric_period = {m["id"]: m.get("period_id") for m in report.get("metrics") or [] if isinstance(m, dict)}
    last = len(periods) - 1

    def key(item: tuple[int, Any]) -> tuple[int, int, int, int]:
        n, p = item
        latest = max((position.get(metric_period.get(m), -1) for m in getattr(p, "metric_ids", ()) or ()), default=-1)
        return (0 if latest == last and last >= 0 else 1, 0 if getattr(p, "severity", "") == "high" else 1, -latest, n)

    return [p for _, p in sorted(enumerate(patterns), key=key)]


_GROUP_TAG = re.compile(r" \((?:revenue|revenue_adjustment|cogs|opex|other_income|other_expense|tax)\)")


def _plain(text: str, words: dict[str, str]) -> str:
    """Engine wording in the owner's words: period labels as months or years, and no internal group tag ("Wages (opex)")."""
    for label in sorted(words, key=len, reverse=True):   # the longest first: "2025-03-01 to 2025-03-31" before "2025"
        if label != words[label]:
            text = text.replace(label, words[label])
    return _GROUP_TAG.sub("", text)


def owner_period_words(report: dict[str, Any]) -> dict[str, str]:
    """{engine period label: the owner's words} for a saved report, for pages outside the Overview."""
    return _period_words(report)[0]


def plain_text(text: str, words: dict[str, str]) -> str:
    """Engine wording with periods in the owner's words and no internal group tag (see ``_plain``)."""
    return _plain(text, words)


def pl_findings(dashboard: dict[str, Any], report: dict[str, Any], *, source: str, report_url: str) -> list[Finding]:
    """The rule-based patterns of a saved profit and loss (``build_dashboard``'s findings of kind "pattern"), each with its
    calculations and the owner's own cells behind it. Order (2026-10-24): what touches the latest period first (the Overview
    leads with that period, so a January loss never leads a June summary), then the most serious, then the most recent.
    Period labels are in the owner's words."""
    words, position = _period_words(report)
    last = max(position.values(), default=-1)
    labels = {p["period_id"]: words.get(p["label"], p["label"]) for p in report.get("reporting_periods") or []}
    ranked: list[tuple[int, int, int, Finding]] = []
    for n, f in enumerate(dashboard.get("findings") or []):
        rule = f.get("rule")
        if f.get("kind") != "pattern" or rule not in PL_TITLES:
            continue
        calcs = tuple(Calc(c["label"] + (f" ({_plain(c['subject'], {})})" if c.get("subject") else ""), words.get(c["period"], c["period"]),
                           c["value"], c["formula"]) for c in f.get("calculations") or [])
        with currency_context(report_currency(report)):
            rows, note = _pl_rows(f.get("evidence") or [], labels)
        ordered = sorted({c["period"] for c in f.get("calculations") or [] if c.get("period")}, key=lambda p: position.get(p, -1))
        periods = [words.get(p, p) for p in ordered]   # oldest first: "August 2025 and September 2025"
        latest = max((position.get(c["period"], -1) for c in f.get("calculations") or []), default=-1)
        title = PL_TITLES[rule]
        if rule == "margin_compression" and " margin fell" in f["text"]:   # "Net margin narrowed", "Gross margin narrowed"
            title = f["text"].split(" fell", 1)[0] + " narrowed"
        finding = Finding(
            f"pl-{f['id']}", title, _plain(f["text"], words), PL_TONE[rule], PL_WHY[rule], f.get("next_action") or "",
            PL_CAUTION[rule],
            Evidence(source, " and ".join(periods), PL_CALCULATION[rule], calcs, rows, note,
                     PL_LIMITS + ((_plain(str(f["uncertainty"]), words),) if f.get("uncertainty") else ()), report_url),
            pattern=str(f.get("id") or ""), rule=rule, latest=latest == last and last >= 0, position=latest)
        ranked.append((0 if finding.latest else 1, 0 if f.get("severity") == "high" else 1, -latest, n, finding))
    return [f for *_, f in sorted(ranked, key=lambda item: item[:4])]


TREND_TITLES = {"net_loss": "A loss in {n} of {total} {unit}s", "revenue_decline": "Net revenue fell in {n} {unit}s",
                "expenses_outpace_revenue": "Costs grew faster than revenue in {n} {unit}s",
                "expense_group_increase": "Cost groups rose sharply in {n} {unit}s"}


def consolidate(findings: Sequence[Finding], *, total: int, unit: str) -> list[Finding]:
    """One finding per repeated P&L rule: six monthly "A loss for the period" cards become "A loss in 6 of 6 months", led by
    the latest one's figures, with every period's calculations and rows in its evidence. Distinct rules (and distinct
    margins or cost groups) stay separate; a rule seen once is unchanged. The order of ``findings`` is kept (each group sits
    where its first member was). ``total``: periods in the report; ``unit``: "month", "quarter", "year" or "period"."""
    groups: dict[str, list[Finding]] = {}
    for f in findings:
        key = f"{f.rule}|{f.title}" if f.rule and f.rule != "expense_group_increase" else f"{f.rule}|" if f.rule else f.id
        groups.setdefault(key, []).append(f)
    out: list[Finding] = []
    for members in groups.values():
        if len(members) == 1:
            out.append(members[0])
            continue
        lead = max(members, key=lambda f: f.position)          # the most recent says what the latest period looks like
        oldest = sorted(members, key=lambda f: f.position)
        n = len(members)
        rule = lead.rule
        if rule == "margin_compression":
            title = f"{lead.title} in {n} {unit}s"
        else:
            title = TREND_TITLES.get(rule, f"{lead.title} ({n} times)").format(n=n, total=total, unit=unit)
        span = f"{oldest[0].evidence.period.split(' and ')[0]} to {lead.evidence.period.split(' and ')[-1]}"
        amount = re.search(r"a loss of (\S+?)\.?$", lead.statement)
        last_period = lead.evidence.period.split(" and ")[-1]
        if rule == "net_loss" and amount:
            statement = (f"{'Every' if n == total else str(n) + ' of the'} {unit}{'' if n == total else 's'} in this report "
                         f"ended in a loss. The latest, {last_period}, was a loss of {amount.group(1)}.")
        else:
            statement = f"Seen {n} times in this report. Most recent: {lead.statement}"
        calcs = tuple(c for m in oldest for c in m.evidence.calcs)
        rows = tuple(r for m in reversed(oldest) for r in m.evidence.rows)[:MAX_EVIDENCE_ROWS]
        every = sum(len(m.evidence.rows) for m in members)
        note = f"Showing {len(rows)} of {every} lines, the latest first." if every > len(rows) else ""
        e = lead.evidence
        out.append(Finding(
            f"{lead.id}-trend", title, statement, lead.tone, lead.why, lead.next_check, lead.caution,
            Evidence(e.source, span, e.calculation, calcs, rows, note, e.limits, e.report_url),
            pattern=lead.pattern, rule=rule, latest=any(m.latest for m in members), position=lead.position, count=n))
    return out


def pl_priority_finding(priority: Any, *, report_url: str, source: str = "", lines: Sequence[dict[str, Any]] = (),
                        labels: dict[str, str] | None = None) -> Finding | None:
    """The Overview's "suggested starting point" (a loss, or the largest cost) as a finding, for a report with no pattern.
    ``lines``: the source lines behind it (viewmodel.line_evidence), shown as the rows in the owner's file."""
    if priority is None:
        return None
    ev = priority.evidence
    loss = "loss" in priority.headline
    rows, note = _pl_rows(lines, labels or {})
    return Finding("pl-start", "A loss for the period" if loss else "Your largest cost", priority.headline,
                   "down" if loss else "neutral", priority.why,
                   "Open the cost breakdown and check the largest lines first." if not loss else
                   "Check this period's costs line by line, starting with the largest groups.",
                   priority.caution,
                   Evidence(source or ev.source, ev.period, ev.formula,
                            tuple(Calc(label, ev.period, value, "") for label, value in ev.inputs),
                            rows, note, tuple(ev.limits) + ("Profit is not the same as cash in the bank.",), report_url),
                   latest=True)


# ---------------------------------------------------------------- sales file

SIGNAL_TITLES = {"refund_spike": "Refunds jumped on one product", "discount_spike": "Discounts rose on one product",
                 "cost_drift": "A product's unit cost rose", "concentration": "Sales depend on a few products",
                 "seasonality": "One month stands out"}
SIGNAL_WHY = {
    "refund_spike": "Refunds take back sales you already counted, and a sudden rise on one product often points to a quality, "
                    "description or delivery problem worth checking.",
    "discount_spike": "Deeper discounts lower what each sale brings in, even when the number of sales holds up.",
    "cost_drift": "If the price stayed the same, a higher unit cost means each sale keeps less.",
    "concentration": "When a few products carry most of your sales, a problem with one of them shows up quickly in the total.",
    "seasonality": "Knowing your busy and quiet months helps you plan stock, staff and cash ahead of time.",
}
SIGNAL_CHECK = {
    "refund_spike": "Read the refunded orders for this product and look for a common reason.",
    "discount_spike": "Check which promotions or manual discounts applied to this product in the last month.",
    "cost_drift": "Compare your latest supplier invoices for this product with earlier ones.",
    "concentration": "Check stock levels, supply and margins for these products first.",
    "seasonality": "Compare this month with the same month last year when you have it, and plan for it.",
}
SIGNAL_CAUTION = {
    "refund_spike": "The file shows the refunds, not why customers asked for them.",
    "discount_spike": "The file shows the discounts, not whether they brought extra sales.",
    "cost_drift": "Costs come from your file's cost column, which may not include every cost of the product.",
    "concentration": "This is about sales, not profit: a top seller can still have a thin margin.",
    "seasonality": "A pattern across months is history, not a forecast, and one unusual month is not yet a season.",
}
SALES_LIMITS = ("Calculated from your sales file. It is not an audit.",
                "A sales file shows what you sold. It does not include your other costs, such as rent or wages.")


def _sale_rows(lines: Sequence[Any], wanted: Sequence[int], currency: str) -> tuple[tuple[Row, ...], str]:
    """The sales rows named by ``wanted`` (row numbers of the owner's file), as the file holds them."""
    by_row = {l.source_row: l for l in lines}
    picked = [by_row[r] for r in sorted(set(wanted)) if r in by_row]
    rows = []
    with currency_context(currency):
        for l in picked[:MAX_EVIDENCE_ROWS]:
            label = " ".join((l.item or "Sale").split()) + (" (refund)" if l.refund else "")
            rows.append(Row(f"row {l.source_row} of your file", label, l.sale_date.strftime("%d %b %Y") if l.sale_date else "",
                            money_text(l.amount)))
    note = f"Showing {len(rows)} of {len(picked)} rows." if len(picked) > len(rows) else ""
    return tuple(rows), note


def sales_findings(*, changes: Any | None, signals: Sequence[Any], lines: Sequence[Any], currency: str, source: str,
                   span: str, report_url: str) -> list[Finding]:
    """The sales file's month-on-month change (when it moved at least SALES_CHANGE_FLOOR percent) and its signals."""
    out: list[Finding] = []
    with currency_context(currency):
        if changes is not None and changes.change_percent is not None and abs(changes.change_percent) >= SALES_CHANGE_FLOOR:
            fell = changes.change < 0
            movers = changes.falls if fell else changes.rises
            lead = movers[0] if movers else None
            statement = (f"Sales {'fell' if fell else 'rose'} {abs(changes.change_percent)}% in {changes.month} compared with "
                         f"{changes.before}, from {money_text(changes.total_before)} to {money_text(changes.total_now)}.")
            if lead is not None:
                statement += (f" The biggest {'fall' if fell else 'rise'} was {lead.name}: "
                              f"{money_text(lead.before)} to {money_text(lead.now)}.")
            wanted = [r for m in movers for r in m.rows]
            rows, note = _sale_rows(lines, wanted, currency)
            calcs = (Calc("Sales", changes.before, money_text(changes.total_before), "sum of the amounts on that month's rows"),
                     Calc("Sales", changes.month, money_text(changes.total_now), "sum of the amounts on that month's rows"),
                     Calc("Change", f"{changes.before} to {changes.month}", f"{changes.change_percent}%",
                          "(later month - earlier month) / earlier month"))
            out.append(Finding(
                "sales-change", f"Sales {'fell' if fell else 'rose'} in {changes.month}", statement,
                "down" if fell else "up",
                "Your most recent complete month is the earliest sign of a change in demand." if fell else
                "Knowing what drove a good month helps you repeat it.",
                f"Look at {lead.name} first: check its price, stock and how often it sold in both months." if lead is not None
                else "Compare the two months by product to see where the change came from.",
                "Two months are not a trend. Season, holidays or one large order can move a single month.",
                Evidence(source, f"{changes.before} and {changes.month}",
                         "Each month's sales add up the amounts on that month's rows. The change compares the two totals.",
                         calcs, rows, note, SALES_LIMITS, report_url)))
        for s in signals:
            if s.kind not in SIGNAL_TITLES:
                continue
            rows, note = _sale_rows(lines, s.rows, currency)
            out.append(Finding(
                f"sales-{s.kind}-{len(out)}", SIGNAL_TITLES[s.kind], s.text,
                "attention" if s.kind in ("refund_spike", "discount_spike", "cost_drift") else "neutral",
                SIGNAL_WHY[s.kind], SIGNAL_CHECK[s.kind], SIGNAL_CAUTION[s.kind],
                Evidence(source, span, f"How it is worked out: {s.formula}.", (), rows, note, SALES_LIMITS, report_url)))
    return out


def sales_top_product(sales: Any, *, currency: str, source: str, span: str, lines: Sequence[Any],
                      report_url: str) -> Finding | None:
    """Fallback for a sales file with nothing else to say: the product that brought in the most."""
    lead = next((f for f in sales.totals if f.figure_id == "net_sales"), None)
    if not sales.top_items or lead is None or not lead.value:
        return None
    top = sales.top_items[0]
    with currency_context(currency):
        share = getcontext().divide(top.amount * 100, lead.value).quantize(Decimal("0.1")) if lead.value > 0 else None
        rows, note = _sale_rows(lines, top.source_rows, currency)
        statement = f"{top.label} brought in {money_text(top.amount)}" + (f", {share}% of {lead.label.lower()}." if share is not None else ".")
        return Finding("sales-top", "Your biggest product", statement, "neutral",
                       "Your biggest product is where a change in price, stock or quality shows first.",
                       "Check that its price still covers its cost, and that you rarely run out of it.",
                       "This is how much it sold, not how much profit it made.",
                       Evidence(source, span, "The sum of the sales rows for this product, compared with all sales.",
                                (Calc(top.label, span, money_text(top.amount), "sum of the amounts on its rows"),
                                 Calc(lead.label, span, money_text(lead.value), lead.formula)),
                                rows, note, SALES_LIMITS, report_url))
