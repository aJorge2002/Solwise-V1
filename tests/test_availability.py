"""Honest analysis availability (2026-10-18): a status from the actual data, never a blanket "Ready"."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from insights_support import DECLINING, SINGLE_PERIOD, report_for

from gambit.insights.availability import areas_availability


def line(month, customer="Ann", qty=Decimal(1), year=2026):
    return SimpleNamespace(sale_date=date(year, month, 5), customer_name=customer, customer_code=None, quantity=qty, refund=False)


UPLOAD = SimpleNamespace(date_from=date(2026, 1, 5), date_to=date(2026, 6, 5))


def by_key(items):
    return {a.key: a for a in items}


def test_nothing_uploaded_means_every_area_says_what_it_needs():
    a = by_key(areas_availability(report=None, lines=[], upload=None))
    assert {x.status for x in a.values()} <= {"Needs a profit and loss", "Needs sales data"}
    assert "Ready" not in {x.status for x in a.values()} and all(x.next_step for x in a.values())


def test_a_profit_and_loss_never_makes_marketing_results_available():
    marketing = by_key(areas_availability(report=report_for(DECLINING), lines=[], upload=None))["marketing"]
    assert marketing.status in ("Needs marketing attribution", "Limited data") and marketing.status != "Available"


def test_one_period_limits_revenue_and_sales_without_customers_limit_retention():
    a = by_key(areas_availability(report=report_for(SINGLE_PERIOD), lines=[line(m, customer=None) for m in (1, 2, 3)], upload=UPLOAD))
    assert a["revenue"].status == "Available" or a["revenue"].status == "Limited data"
    assert a["retention"].status == "Limited data" and "customer" in a["retention"].reason


def test_a_short_history_is_insufficient_and_history_is_never_called_a_forecast():
    short = by_key(areas_availability(report=None, lines=[line(1), line(2)], upload=UPLOAD))
    assert short["retention"].status == "Insufficient history" and short["demand"].status == "Insufficient history"
    half = by_key(areas_availability(report=None, lines=[line(m) for m in range(1, 7)], upload=UPLOAD))
    assert half["demand"].status == "Limited data" and "not a forecast" in half["demand"].reason
    year = by_key(areas_availability(report=None, lines=[line(m) for m in range(1, 13)], upload=UPLOAD))
    assert year["demand"].status == "Available" and "not a forecast" in year["demand"].reason


def test_pricing_is_never_presented_as_causal_and_retention_states_its_window():
    a = by_key(areas_availability(report=None, lines=[line(m) for m in range(1, 7)], upload=UPLOAD))
    assert a["pricing"].status == "Limited data" and "cannot prove" in a["pricing"].reason
    assert a["retention"].status == "Available" and "2026-01-05" in a["retention"].reason and "two or more different days" in a["retention"].reason
