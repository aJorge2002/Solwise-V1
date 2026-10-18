"""The owner's Overview view model (2026-10-18 redesign): honest metrics, comparisons, limitations, starting point and chart."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from insights_support import LOSS, NO_COGS, SINGLE_PERIOD, report_for, statement

from gambit.insights.owner_overview import build_owner_overview

D = Decimal
ANNUAL = statement((2023, "120000.00", "50000.00", {"Payroll": "30000.00", "Rent": "15000.00"}),
                   (2024, "135000.00", "50000.00", {"Payroll": "40000.00", "Rent": "17000.00"}))


def link(endpoint, **values):
    return f"/{endpoint}" + ("?" + "&".join(f"{k}={v}" for k, v in sorted(values.items())) if values else "")


def summary(report_id="r1"):
    return SimpleNamespace(report_id=report_id, created_at="2026-10-18T10:00:00", business_label="Fictional Co")


def upload(start, end, upload_id="s1"):
    return SimpleNamespace(upload_id=upload_id, date_from=start, date_to=end, created_at="2026-10-18T10:00:00")


def overview(report=None, sales_upload=None, sales=None, currency="USD", held=0, changes=None):
    return build_owner_overview(report=report, summary=summary() if report else None, upload=sales_upload, sales=sales,
                                sales_currency=currency, changes=changes, held=held, link=link)


def metric(o, name):
    return next(m for m in o.metrics if m.name == name)


def test_three_primary_metrics_with_period_source_and_valid_comparisons():
    o = overview(report_for(ANNUAL))
    assert [m.name for m in o.metrics] == ["Net revenue", "Net profit", "Gross margin"]
    revenue, profit, margin = o.metrics
    assert revenue.value == "$135,000.00" and revenue.period == "2024" and revenue.source.startswith("Profit and loss")
    assert revenue.comparison == "+12.5% vs 2023" and revenue.direction == "up"
    assert profit.value == "$28,000.00" and profit.comparison == "+12.0% vs 2023"          # 25,000 -> 28,000
    assert "percentage points" in margin.comparison and "%" not in margin.comparison.split(" percentage")[0][-1:]   # points, not a % of a %
    assert "2024, compared with 2023" in o.periods


def test_a_single_period_has_no_comparison_and_says_why():
    o = overview(report_for(SINGLE_PERIOD))
    assert all(m.comparison is None for m in o.metrics)
    assert all("only one period" in m.no_comparison for m in o.metrics)
    assert "no comparison period" in o.periods


def test_a_missing_value_is_not_available_never_zero():
    o = overview(report_for(NO_COGS))           # no cost of goods sold: no gross margin
    margin = metric(o, "Gross margin")
    assert margin.value is None and margin.unavailable and "0" != margin.value


def test_a_profit_change_from_a_loss_is_shown_in_money_not_percent():
    data = statement((2023, "100000.00", "60000.00", {"Payroll": "50000.00"}), (2024, "120000.00", "60000.00", {"Payroll": "50000.00"}))
    profit = metric(overview(report_for(data)), "Net profit")
    assert profit.value == "$10,000.00" and profit.comparison.startswith("+$20,000.00 vs 2023") and "in money" in profit.comparison


def test_the_starting_point_is_a_suggestion_with_evidence_and_says_what_it_does_not_show():
    o = overview(report_for(ANNUAL))
    p = o.priority
    assert p.label == "Suggested starting point" and "largest cost in 2024" in p.headline and "$50,000.00" in p.headline
    assert "does not mean it is too high" in p.caution and p.url.endswith("#where-money")
    assert p.evidence.period == "2024" and p.evidence.formula and p.evidence.inputs and p.evidence.units == "USD"


def test_a_loss_is_the_starting_point_and_is_not_explained_as_a_cause():
    p = overview(report_for(LOSS)).priority
    assert p.headline.startswith("You made a loss of") and "not why" in p.caution


def test_the_chart_is_grouped_revenue_and_profit_per_period_with_the_engine_values():
    o = overview(report_for(ANNUAL))
    assert o.chart.categories == ("2023", "2024") and o.chart.subtitle == "Annual · USD"
    assert dict(o.chart.series) == {"Net revenue": (D("120000.00"), D("135000.00")), "Net profit": (D("25000.00"), D("28000.00"))}


def test_a_pl_and_a_sales_file_that_do_not_overlap_are_never_combined():
    o = overview(report_for(ANNUAL), upload(date(2025, 12, 1), date(2026, 10, 9)))
    notice = o.notices[0]
    assert notice.title == "Different reporting periods" and "do not overlap" in notice.text and notice.action == "Review sources"
    assert "Sales: Dec 2025 to Oct 2026" in o.periods
    assert any(s.title == "Bring your profit and loss up to date" for s in o.steps)
    assert [m.name for m in o.metrics] == ["Net revenue", "Net profit", "Gross margin"]   # the P&L story stays its own


def test_different_currencies_are_flagged_and_not_compared():
    o = overview(report_for(ANNUAL), upload(date(2024, 1, 1), date(2024, 12, 31)), currency="EUR")
    assert any(n.title == "Different currencies" for n in o.notices)


def test_at_most_three_next_steps_and_each_opens_something_real():
    o = overview(report_for(ANNUAL), upload(date(2025, 12, 1), date(2026, 10, 9)), held=2)
    assert 1 <= len(o.steps) <= 3 and all(s.url for s in o.steps) and o.steps[0].title == "Finish checking 2 files"


def test_with_nothing_saved_the_overview_asks_for_a_first_file():
    o = overview()
    assert o.kind == "empty" and not o.metrics and o.steps[0].url.endswith("#upload")
