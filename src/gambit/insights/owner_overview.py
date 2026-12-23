"""The owner's Overview (2026-10-18): what the numbers describe, what changed, what deserves attention, the evidence, the next step.

Pure: built only from saved calculation outputs (the profit and loss report's engine metrics, the sales overview) and a link
function. Nothing is calculated here that the engine did not calculate, except plain differences between two engine figures
for comparable periods (a profit change, a margin change in percentage points), each labelled for what it is.

Rules it keeps: a missing value is "Not available" with a reason, never zero; periods that are not comparable are never
compared; a percentage change and a percentage-point change are never mixed up; a P&L and a sales file that cover different
periods are never told as one story; the starting point is a suggestion, not a ranking the data cannot support."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, getcontext
from typing import Any

from gambit.insights.chat import period_words
from gambit.insights.patterns import _dec, _Index, currency_context, money_text, report_currency

ZERO = Decimal(0)
MAX_CHART_PERIODS = 12


@dataclass(frozen=True, slots=True)
class Metric:
    name: str
    value: str | None          # None: not available (never shown as zero)
    unavailable: str           # why, when value is None
    period: str
    source: str
    comparison: str | None     # "+12.5% vs May 2026", "+1.2 percentage points vs ...", or None
    direction: str             # "up" | "down" | "flat" | ""
    no_comparison: str         # why there is no comparison, when there is none


@dataclass(frozen=True, slots=True)
class Notice:
    title: str
    text: str
    action: str
    url: str


@dataclass(frozen=True, slots=True)
class Evidence:
    source: str
    period: str
    formula: str
    inputs: tuple[tuple[str, str], ...]
    units: str
    limits: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Priority:
    label: str                 # "Suggested starting point"
    headline: str              # the observed fact
    why: str                   # why it matters
    caution: str               # what it does not show (cause, excess)
    action: str
    url: str
    evidence: Evidence
    metric_ids: tuple[str, ...] = ()   # 2026-10-20: the engine figures behind it, so the Overview can show their source lines


@dataclass(frozen=True, slots=True)
class Chart:
    title: str
    subtitle: str              # units and what the bars are
    categories: tuple[str, ...]
    series: tuple[tuple[str, tuple[Decimal | None, ...]], ...]
    currency: str
    source: str
    source_url: str


@dataclass(frozen=True, slots=True)
class Step:
    title: str
    why: str
    action: str
    url: str


@dataclass(frozen=True, slots=True)
class OwnerOverview:
    periods: str                       # "Profit and loss: June 2026 (compared with May 2026) · Sales: Dec 2025 to Oct 2026"
    notices: tuple[Notice, ...]
    metrics: tuple[Metric, ...]
    priority: Priority | None
    chart: Chart | None
    steps: tuple[Step, ...]
    kind: str                          # "pl" | "sales" | "empty"
    extra: dict[str, Any] = field(default_factory=dict)


def _div(a: Decimal, b: Decimal) -> Decimal:
    return getcontext().divide(a, b)


def _pct(fraction: Decimal) -> str:
    return f"{(fraction * 100).quantize(Decimal('0.1')) + 0}%"


def _signed_pct(fraction: Decimal) -> str:
    return ("+" if fraction > 0 else "") + _pct(fraction)


def _signed_money(value: Decimal) -> str:
    return ("+" if value > 0 else "") + money_text(value)


def _direction(value: Decimal) -> str:
    return "up" if value > 0 else "down" if value < 0 else "flat"


def _category(subject: str) -> str:
    """'Marketing Expense (opex)' -> 'Marketing Expense': the engine's grouping tag is internal."""
    text = subject.strip()
    if text.endswith(")") and " (" in text:
        text = text[: text.rindex(" (")]
    return text


def _months(start: date, end: date) -> str:
    def word(d: date) -> str:
        return d.strftime("%b %Y")
    return word(start) if (start.year, start.month) == (end.year, end.month) else f"{word(start)} to {word(end)}"


def _month_word(label: str) -> str:
    """'2025-09' (a sales month key) -> 'Sep 2025'; anything else is kept as written."""
    try:
        return date(int(label[:4]), int(label[5:7]), 1).strftime("%b %Y") if len(label) == 7 and label[4] == "-" else label
    except ValueError:
        return label


def _date(text: str) -> date | None:
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


# ---------------------------------------------------------------- profit and loss

def _pl_metrics(report: dict[str, Any], idx: _Index, source: str) -> tuple[list[Metric], str, str | None]:
    latest = idx.periods[-1]
    pid, label = latest["period_id"], period_words(latest)
    prev = idx.periods[-2] if len(idx.periods) > 1 else None
    prev_label = period_words(prev) if prev else None
    comparable, why_not = False, "There is only one period in this report, so there is nothing to compare with."
    if prev is not None:
        record = idx.metrics.get(f"period_comparability.v1:{prev['period_id']}:{pid}")
        comparable = bool(record and record.get("status") == "ok" and str(record.get("value")).lower() in ("true", "1"))
        if not comparable:
            why_not = (f"{label} and {prev_label} are not comparable"
                       + (f": {record['reason']}" if record and record.get("reason") else "") + ".")

    def metric(formula: str, name: str) -> tuple[Any, Any]:
        now = idx.ok(formula, pid)
        before = idx.ok(formula, prev["period_id"]) if prev is not None else None
        return now, before

    def unavailable_reason(formula: str) -> str:
        raw = idx.metrics.get(f"{formula}.v1:{pid}")
        reason = (raw or {}).get("reason")
        return reason or f"This report does not have what is needed to work out {formula.replace('_', ' ')} for {label}."

    out: list[Metric] = []
    # net revenue: the engine's own percentage change
    now, before = metric("net_revenue", "Net revenue")
    change = idx.ok("revenue_percentage_change", pid, cmp=prev["period_id"]) if prev is not None and comparable else None
    out.append(Metric("Net revenue", money_text(_dec(now)) if now else None, "" if now else unavailable_reason("net_revenue"),
                      label, source,
                      f"{_signed_pct(_dec(change))} vs {prev_label}" if change else None,
                      _direction(_dec(change)) if change else "",
                      "" if change else (why_not if prev is None or not comparable else
                                         f"The change from {prev_label} could not be worked out.")))
    story: dict[str, Any] = {"period": label, "previous": prev_label if comparable else None,
                             "revenue": _dec(now) if now else None, "revenue_change": _dec(change) if change else None}
    # net profit: a percentage only when both periods were profits; a loss is said as a loss that narrowed or widened
    now, before = metric("net_profit", "Net profit")
    comparison, direction = None, ""
    if now and before and comparable:
        a, b = _dec(now), _dec(before)
        comparison, direction = profit_change_text(a, b, prev_label), _direction(a - b)
    story.update(profit=_dec(now) if now else None, profit_before=_dec(before) if now and before and comparable else None)
    loss = bool(now) and _dec(now) < 0   # a loss is named as one and shown as a positive amount, never "-$121.00 profit"
    out.append(Metric("Net loss" if loss else "Net profit", money_text(abs(_dec(now))) if now else None,
                      "" if now else unavailable_reason("net_profit"),
                      label, source, comparison, direction,
                      "" if comparison else (why_not if not comparable or prev is None else
                                             f"Net profit for {prev_label} is not available, so there is no comparison.")))
    # gross margin: a change in percentage points, never a percentage of a percentage
    now, before = metric("gross_margin", "Gross margin")
    comparison, direction = None, ""
    if now and before and comparable:
        points = (_dec(now) - _dec(before)) * 100
        shown = points.quantize(Decimal('0.1'))
        comparison = (f"{'+' if points > 0 else ''}{shown} percentage points vs {prev_label}" if shown else f"unchanged vs {prev_label}")
        direction = _direction(points)
    out.append(Metric("Gross margin", _pct(_dec(now)) if now else None, "" if now else unavailable_reason("gross_margin"),
                      label, source, comparison, direction,
                      "" if comparison else (why_not if not comparable or prev is None else
                                             f"Gross margin for {prev_label} is not available, so there is no comparison.")))
    return out, label, (prev_label if comparable else None), story


def profit_change_text(now: Decimal, before: Decimal, prev_label: str) -> str:
    """A change in net profit in words an owner reads at a glance: a percentage between two profits, and between losses a
    loss that narrowed or widened (a percentage of a negative number reads backwards)."""
    if before > 0 and now >= 0:
        return f"{_signed_pct(_div(now - before, before))} vs {prev_label}"
    if before < 0 and now < 0:
        if now == before:
            return f"same loss as {prev_label}"
        return f"loss {'narrowed' if now > before else 'widened'} by {money_text(abs(now - before))} vs {prev_label}"
    if before < 0:
        return f"a profit, after a {money_text(-before)} loss in {prev_label}"
    if before > 0:
        return f"a loss, after a {money_text(before)} profit in {prev_label}"
    return f"{_signed_money(now - before)} vs {prev_label}"


def _whole(value: Decimal) -> str:
    """Money to the whole unit for a sentence ("$3,522"); the exact figure stays on the metric and in the report."""
    return money_text(value.quantize(Decimal(1))).removesuffix(".00")


def takeaway_text(story: dict[str, Any] | None) -> str:
    """The Overview's one-sentence result, from the latest period's engine figures only: how revenue moved and what
    happened to profit, a loss said as narrowing or widening. Nothing is calculated beyond the difference of two figures."""
    if not story or story.get("revenue") is None and story.get("profit") is None:
        return ""
    period = str(story["period"])
    words = period.split()
    short = words[0] if len(words) == 2 and words[1].isdigit() and not words[0].isdigit() else period   # "June 2025" -> "June"
    change, revenue = story.get("revenue_change"), story.get("revenue")
    if revenue is None:
        first = f"in {period}"
    elif change is None:
        first = f"{short} revenue was {_whole(revenue)}"
    elif change == 0:
        first = f"{short} revenue held steady at {_whole(revenue)}"
    else:
        first = f"{short} revenue {'rose' if change > 0 else 'fell'} {_pct(abs(change))}"
    profit, before = story.get("profit"), story.get("profit_before")
    if profit is None:
        second = ""
    elif before is None:
        second = f"you made a loss of {_whole(-profit)}" if profit < 0 else f"net profit was {_whole(profit)}"
    elif profit < 0 and before < 0:
        second = (f"your loss narrowed to {_whole(-profit)}" if profit > before else
                  f"your loss widened to {_whole(-profit)}" if profit < before else f"your loss stayed at {_whole(-profit)}")
    elif profit < 0:
        second = f"you made a loss of {_whole(-profit)}"
    elif before < 0:
        second = f"you returned to a profit of {_whole(profit)}"
    elif before > 0 and profit != before:
        second = f"net profit {'rose' if profit > before else 'fell'} {_pct(abs(_div(profit - before, before)))} to {_whole(profit)}"
    else:
        second = f"net profit was {_whole(profit)}"
    if revenue is None:
        text = f"In {period}, {second}." if second else ""
    else:
        text = f"{first}, and {second}." if second else f"{first}."
    return text[:1].upper() + text[1:]


def _pl_priority(report: dict[str, Any], idx: _Index, source: str, report_url: str, units: str) -> Priority | None:
    latest = idx.periods[-1]
    pid, label = latest["period_id"], period_words(latest)
    profit = idx.ok("net_profit", pid)
    if profit is not None and _dec(profit) < 0:
        loss = -_dec(profit)
        revenue = idx.ok("net_revenue", pid)
        expenses = idx.ok("total_expenses", pid)
        inputs = [("Net profit", money_text(_dec(profit)))]
        if revenue:
            inputs.append(("Net revenue", money_text(_dec(revenue))))
        if expenses:
            inputs.append(("Total expenses (cost of goods sold, operating and other expenses, before tax)", money_text(_dec(expenses))))
        for key, name in (("other_income", "Other income"), ("tax_expense", "Tax")):
            if (held := idx.ok(key, pid)) is not None:
                inputs.append((name, money_text(_dec(held))))
        return Priority(
            "Suggested starting point", f"You made a loss of {money_text(loss)} in {label}.",
            "Costs were higher than income in this period. Seeing which costs are largest is a practical first step.",
            "This shows that a loss happened, not why. A single period can include one-off costs.",
            "Review costs", report_url + "#where-money",
            Evidence(source, label, "Net profit = net revenue - total expenses + other income - tax", tuple(inputs), units,
                     ("Calculated from the figures in your file. It is not an audit.",)), (profit["id"],))
    groups = [(key, subject) for key, subject in idx.group_keys(pid)]
    totals = []
    for key, subject in groups:
        m = idx.metrics.get(f"expense_category_total.v1:{pid}:{key}")
        if m and m.get("status") == "ok":
            totals.append((_dec(m), subject, m["id"]))
    if not totals:
        return None
    totals.sort(key=lambda t: t[0], reverse=True)
    top, subject, top_id = totals[0]
    whole = sum((t for t, _, _ in totals), ZERO)
    share = _div(top, whole) if whole > 0 else None
    name = _category(subject)
    return Priority(
        "Suggested starting point", f"Your largest cost in {label} was {name}: {money_text(top)}.",
        (f"It was {_pct(share)} of the expenses your report groups by category. " if share is not None else "")
        + "The largest cost is a sensible place to start a review.",
        "Its size alone does not mean it is too high or wasteful.",
        "Review costs", report_url + "#where-money",
        Evidence(source, label, f"{name} = the sum of the lines your file puts in this category",
                 ((name, money_text(top)), ("All expense categories", money_text(whole))), units,
                 ("Calculated from the figures in your file. It is not an audit.",
                  "Categories come from your account names; check that each line sits in the right one.")), (top_id,))


def _pl_chart(idx: _Index, currency: str, source: str, report_url: str) -> Chart | None:
    periods = idx.periods[-MAX_CHART_PERIODS:]
    revenue = tuple((_dec(m) if (m := idx.ok("net_revenue", p["period_id"])) else None) for p in periods)
    profit = tuple((_dec(m) if (m := idx.ok("net_profit", p["period_id"])) else None) for p in periods)
    if not any(v is not None for v in revenue):
        return None
    types = {p.get("period_type") for p in periods}
    kind = {"month": "Monthly", "quarter": "Quarterly", "year": "Annual"}.get(next(iter(types)), "By period") if len(types) == 1 else "By period"
    names = tuple(period_words(p) for p in periods)
    starts = [_date(p["start_date"]) for p in periods]
    if kind == "Monthly" and all(starts):   # 2026-10-20: twelve "January 2025" labels collide on the axis
        one_year = len({d.year for d in starts}) == 1
        names = tuple(d.strftime("%b") if one_year else d.strftime("%b %y") for d in starts)
    return Chart("Net revenue and net profit", f"{kind} · {currency}" + (f" · {starts[0].year}" if kind == "Monthly" and all(starts)
                 and len({d.year for d in starts}) == 1 else ""), names,
                 (("Net revenue", revenue), ("Net profit", profit)), currency, source, report_url)


# ---------------------------------------------------------------- the whole overview

def build_owner_overview(*, report: dict[str, Any] | None, summary: Any | None, upload: Any | None, sales: Any | None,
                         sales_currency: str, changes: Any | None, held: int, link: Callable[..., str]) -> OwnerOverview:
    """``report``/``summary``: the chosen profit and loss (engine report and its listing). ``upload``/``sales``: the chosen sales
    upload and its overview (insights.sales_overview). ``changes``: insights.changes.build_changes of that upload, or None."""
    notices: list[Notice] = []
    steps: list[Step] = []
    usable = bool(report and report.get("metrics") and report.get("result_status") != "blocked")
    idx = _Index(report) if usable else None
    if idx is not None and not idx.periods:
        idx = None
    pl_span: tuple[date, date] | None = None
    sales_span: tuple[date, date] | None = (upload.date_from, upload.date_to) if upload is not None else None
    period_parts: list[str] = []
    extra: dict[str, Any] = {}   # 2026-10-20: the Overview's summary line (reporting period, comparison, sales span)

    if idx is not None:
        currency = report_currency(report)
        saved = (summary.created_at[:10] if summary is not None else "")
        source = f"Profit and loss{(' · saved ' + saved) if saved else ''}"
        report_url = link("financial_report", report_id=summary.report_id) if summary is not None else ""
        scale = (report.get("snapshot") or {}).get("unit_scale")
        units = f"{currency}" + ("" if scale in (None, 1, "1") else f", in units of {scale}")
        with currency_context(currency):
            metrics, latest, compared, story = _pl_metrics(report, idx, source)
            priority = _pl_priority(report, idx, source, report_url, units)
            chart = _pl_chart(idx, currency, source, report_url)
        first, last = _date(idx.periods[0]["start_date"]), _date(idx.periods[-1]["end_date"])
        if first and last:
            pl_span = (first, last)
        period_parts.append(f"Profit and loss: {latest}" + (f", compared with {compared}" if compared else ", no comparison period"))
        extra.update(pl_latest=latest, pl_compared=compared, pl_span=_months(*pl_span) if pl_span else latest,
                     pl_saved=saved, priority=priority, pl_story=story, pl_count=len(idx.periods),
                     pl_unit={"month": "month", "quarter": "quarter", "year": "year"}.get(
                         str(idx.periods[-1].get("period_type")), "period"))
        kind = "pl"
        if priority is not None:
            steps.append(Step(priority.action, "Start with the " + ("loss" if "loss" in priority.headline else "largest cost")
                              + " and see which lines make it up.", "Open cost breakdown", priority.url))
    elif upload is not None and sales is not None:
        currency = sales_currency
        lead = next((f for f in sales.totals if f.figure_id == "net_sales"), None)
        refunds = next((f for f in sales.totals if f.figure_id == "refunds"), None)
        span = _months(upload.date_from, upload.date_to)
        source = f"Sales file · saved {upload.created_at[:10]}"
        with currency_context(currency):
            comparison = (f"{'+' if changes.change >= 0 else ''}{changes.change_percent}% in {changes.month} vs {changes.before}"
                          if changes is not None and changes.change_percent is not None else None)
            metrics = [
                Metric(lead.label if lead else "Sales", money_text(lead.value) if lead else None, "" if lead else "Not in this file.",
                       span, source, comparison, _direction(changes.change) if comparison else "",
                       "" if comparison else "There are not two complete months to compare."),
                Metric("Refunds", money_text(refunds.value) if refunds and refunds.value is not None else None,
                       "" if refunds and refunds.value is not None else "Your sales file has no refund data. That is not the same as zero.",
                       span, source, None, "", ""),
                Metric("Repeat customers",   # 2026-11-17: a short name; what it means is the line under it
                       str(sales.repeat_customers.value) if sales.repeat_customers is not None else None,
                       "" if sales.repeat_customers is not None else "This file has no customer names or codes.",
                       span, source, None, "", "Bought on more than one day. Matched on the name or code in the file, which may not be unique."),
            ]
            chart = Chart(f"{lead.label if lead else 'Sales'} by month", f"Monthly · {currency}",
                          tuple(_month_word(r.label) for r in sales.by_month[-MAX_CHART_PERIODS:]),
                          ((lead.label if lead else "Sales", tuple(r.amount for r in sales.by_month[-MAX_CHART_PERIODS:])),),
                          currency, source, link("sales_overview", sales_id=upload.upload_id)) if sales.by_month else None
            priority = None
            if sales.top_items and lead and lead.value:
                top = sales.top_items[0]
                share = _div(top.amount, lead.value) if lead.value > 0 else None
                priority = Priority(
                    "Suggested starting point", f"{top.label} brought in {money_text(top.amount)}"
                    + (f", {_pct(share)} of {lead.label.lower()}." if share is not None else "."),
                    "Your biggest product is where a change in price, stock or quality shows first.",
                    "This is how much it sold, not how much profit it made.",
                    "See products", link("dashboard", tab="revenue", sales=upload.upload_id) + "#products-title",
                    Evidence(source, span, "the sum of the sales rows for this product", ((top.label, money_text(top.amount)),),
                             currency, ("Calculated from your sales file. It is not an audit.",)))
        period_parts.append(f"Sales: {span}")
        extra.update(sales_compared=(f"{changes.month} compared with {changes.before}" if changes is not None else None),
                     priority=priority)
        kind = "sales"
        steps.append(Step("Add a profit and loss", "Profit, margins and costs need a profit and loss; a sales file cannot show them.",
                          "Upload a file", link("workspace") + "#upload"))
    else:
        return OwnerOverview("", (), (), None, None, (Step("Upload your first file",
                             "Start with a profit and loss or a sales export, straight from your accounting or sales system.",
                             "Upload a file", link("workspace") + "#upload"),), "empty")

    if upload is not None:
        extra.update(sales_span=_months(upload.date_from, upload.date_to), sales_saved=upload.created_at[:10])
    if upload is not None and kind == "pl":
        period_parts.append(f"Sales: {_months(upload.date_from, upload.date_to)}")
        if pl_span and sales_span:
            overlap = not (sales_span[1] < pl_span[0] or sales_span[0] > pl_span[1])
            if not overlap:
                notices.append(Notice("Different reporting periods",
                                      f"Your profit and loss covers {_months(*pl_span)}; your sales file covers {_months(*sales_span)}. "
                                      "They do not overlap, so Solwise shows them separately and never adds them together.",
                                      "Review sources", link("financials")))
            elif sales_span[0] < pl_span[0] or sales_span[1] > pl_span[1]:
                notices.append(Notice("Files cover different periods",
                                      f"Your profit and loss covers {_months(*pl_span)}; your sales file covers {_months(*sales_span)}. "
                                      "Comparisons between them only use the months both cover.",
                                      "Review sources", link("financials")))
            if sales_span[1] > pl_span[1]:
                steps.append(Step("Bring your profit and loss up to date",
                                  f"Your sales file runs to {sales_span[1].strftime('%b %Y')}; your latest profit and loss ends "
                                  f"{pl_span[1].strftime('%b %Y')}.", "Upload a newer P&L", link("workspace") + "#upload"))
        if sales_currency != report_currency(report):
            notices.append(Notice("Different currencies",
                                  f"Your profit and loss is in {report_currency(report)} and your sales file is in {sales_currency}. "
                                  "Solwise never converts between currencies, so they are not compared.", "Review sources",
                                  link("financials")))
    elif upload is None and kind == "pl":
        steps.append(Step("Add a sales export", "Products, customers and refunds come from a sales file; a profit and loss cannot show them.",
                          "Upload a file", link("workspace") + "#upload"))
    if held:
        steps.insert(0, Step(f"Finish checking {held} file{'s' if held != 1 else ''}",
                             "They are held for a short time and deleted if they are not saved.", "Open files", link("financials")))
    return OwnerOverview(" · ".join(period_parts), tuple(notices), tuple(metrics), priority, chart, tuple(steps[:3]), kind, extra)


def pl_period_text(report: dict[str, Any] | None) -> str:
    """What a saved profit and loss covers, in the owner's words ("2023 to 2024", "January 2026 to June 2026")."""
    if not report or not report.get("reporting_periods"):
        return ""
    periods = sorted((p for p in report["reporting_periods"] if p.get("status") == "analyzed"), key=lambda p: p["start_date"])
    if not periods:
        return ""
    first, last = period_words(periods[0]), period_words(periods[-1])
    return first if first == last else f"{first} to {last}"
