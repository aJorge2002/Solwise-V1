"""Product analysis: sales lines joined to the profit and loss (item 1 of the V1 list)."""

import calendar
from datetime import date
from decimal import Decimal

from gambit.insights.products import build_products
from gambit.sales_store.store import StoredLine

D = Decimal


def line(row, item, amount, day, *, cost=None, refund=False, qty=1, discount=None):
    return StoredLine(row, D(amount), day, None, None, None, None if discount is None else D(discount), None, None, refund,
                      D(qty), None, item, None, f"O{row}", None, None, None, None, None if cost is None else D(cost))


def pl(revenue_by_month, cogs_by_month=None):
    """A report shaped like the engine's: periods plus net_revenue / cost_of_goods_sold metrics."""
    periods, metrics = [], {}
    for n, (month, value) in enumerate(revenue_by_month.items(), 1):
        pid = f"p{n}"
        periods.append({"period_id": pid, "status": "analyzed", "label": month.strftime("%b %Y"),
                        "start_date": month.isoformat(), "end_date": date(month.year, month.month, calendar.monthrange(month.year, month.month)[1]).isoformat()})
        metrics[f"net_revenue.v1:{pid}"] = {"id": f"net_revenue.v1:{pid}", "status": "ok", "value": str(value)}
        if cogs_by_month:
            metrics[f"cost_of_goods_sold.v1:{pid}"] = {"id": f"cost_of_goods_sold.v1:{pid}", "status": "ok",
                                                         "value": str(cogs_by_month[month])}
    return {"metrics": list(metrics.values()), "reporting_periods": periods}


def by_name(analysis):
    return {p.name: p for p in analysis.products}


def test_reported_profit_uses_the_cost_in_the_sales_file():
    lines = [line(2, "Tote", "36.10", date(2026, 4, 6), cost="12.00"), line(3, "Tote", "36.10", date(2026, 4, 9), cost="12.00"),
             line(4, "Bottle", "30.40", date(2026, 4, 5), cost="11.00")]
    a = build_products(lines, None)
    tote = by_name(a)["Tote"]
    assert tote.net_sales == D("72.20") and tote.cost == D("24.00") and tote.gross_profit == D("48.20")
    assert tote.basis == "reported" and tote.margin == D("48.20") / D("72.20")
    assert a.products[0].name == "Tote"   # biggest net sales first


def test_a_refund_takes_sales_off_but_the_cost_stays():
    lines = [line(2, "Tote", "36.10", date(2026, 4, 6), cost="12.00"), line(2, "Tote", "-36.10", date(2026, 4, 6), refund=True)]
    tote = by_name(build_products(lines, None))["Tote"]
    assert tote.net_sales == D("0.00") and tote.refunds == D("36.10") and tote.cost == D("12.00")
    assert tote.gross_profit == D("-12.00")


def test_same_product_with_different_spacing_and_case_is_one_product():
    lines = [line(2, "Canvas Tote", "10", date(2026, 4, 1), cost="4"), line(3, "Canvas tote ", "10", date(2026, 4, 2), cost="4")]
    a = build_products(lines, None)
    assert len(a.products) == 1 and a.products[0].net_sales == D("20")


def test_without_costs_and_without_a_pl_there_is_no_profit_and_a_warning():
    a = build_products([line(2, "Tote", "10", date(2026, 4, 1))], None)
    tote = a.products[0]
    assert tote.gross_profit is None and tote.margin is None and tote.basis == "none"
    assert any("cost" in w.lower() for w in a.warnings)


def test_without_costs_the_pl_cost_of_goods_is_spread_by_sales_share_and_marked_estimated():
    lines = [line(2, "Tote", "75", date(2026, 4, 1)), line(3, "Bottle", "25", date(2026, 4, 2))]
    a = build_products(lines, pl({date(2026, 4, 1): 100}, {date(2026, 4, 1): 40}))
    p = by_name(a)
    assert p["Tote"].basis == "estimated" and p["Tote"].cost == D("30") and p["Tote"].gross_profit == D("45")
    assert p["Bottle"].cost == D("10")
    assert any("estimate" in w.lower() for w in a.warnings)


def test_estimate_only_uses_the_months_both_files_cover():
    lines = [line(2, "Tote", "100", date(2026, 4, 1))]
    a = build_products(lines, pl({date(2026, 3, 1): 500, date(2026, 4, 1): 100}, {date(2026, 3, 1): 300, date(2026, 4, 1): 40}))
    assert a.products[0].cost == D("40")


def test_files_that_do_not_overlap_are_not_joined():
    lines = [line(2, "Tote", "100", date(2026, 4, 1))]
    a = build_products(lines, pl({date(2025, 1, 1): 500}, {date(2025, 1, 1): 300}))
    assert a.products[0].basis == "none" and a.reconciliation is None
    assert any("different time" in w or "do not overlap" in w for w in a.warnings)


def test_reported_costs_are_checked_against_the_pl_and_a_mismatch_is_shown():
    lines = [line(2, "Tote", "90", date(2026, 4, 1), cost="30")]
    a = build_products(lines, pl({date(2026, 4, 1): 100}, {date(2026, 4, 1): 50}))
    r = a.reconciliation
    assert r.sales_net == D("90") and r.pl_net == D("100") and r.net_difference == D("-10")
    assert r.sales_cost == D("30") and r.pl_cost == D("50") and r.cost_difference == D("-20")
    assert any("does not match" in w for w in a.warnings)


def test_a_matching_pl_gives_no_mismatch_warning():
    lines = [line(2, "Tote", "100", date(2026, 4, 1), cost="40")]
    a = build_products(lines, pl({date(2026, 4, 1): 100}, {date(2026, 4, 1): 40}))
    assert not any("does not match" in w for w in a.warnings)
    assert a.reconciliation.net_difference == D("0")


def test_trend_compares_the_last_two_months_and_contribution_is_a_share_of_profit():
    lines = [line(2, "Tote", "100", date(2026, 4, 3), cost="50"), line(3, "Tote", "150", date(2026, 5, 3), cost="50"),
             line(4, "Bottle", "100", date(2026, 4, 4), cost="90"), line(5, "Bottle", "50", date(2026, 5, 31), cost="40")]
    a = build_products(lines, None)
    p = by_name(a)
    assert p["Tote"].trend == "up" and p["Bottle"].trend == "down"
    assert p["Tote"].profit_share == D("150") / D("170") and p["Bottle"].profit_share == D("20") / D("170")


def test_the_trend_ignores_a_month_the_file_only_partly_covers():
    lines = [line(2, "Tote", "100", date(2026, 3, 10), cost="1"), line(3, "Tote", "100", date(2026, 4, 10), cost="1"),
             line(4, "Tote", "1", date(2026, 5, 2), cost="1"), line(5, "Other", "1", date(2026, 5, 2), cost="1")]
    assert by_name(build_products(lines, None))["Tote"].trend == "flat"


def test_discounts_are_summed_when_the_file_has_them():
    lines = [line(2, "Tote", "36.10", date(2026, 4, 6), cost="12", discount="1.90")]
    assert by_name(build_products(lines, None))["Tote"].discounts == D("1.90")


def test_a_file_with_no_item_column_gives_no_products():
    a = build_products([line(2, None, "10", date(2026, 4, 1))], None)
    assert a.products == () and a.warnings


def test_a_pl_ten_times_the_size_is_called_out_as_probably_another_business():
    lines = [line(2, "Tote", "100", date(2026, 4, 1), cost="40")]
    a = build_products(lines, pl({date(2026, 4, 1): 1000}, {date(2026, 4, 1): 400}))
    assert any("different businesses" in w for w in a.warnings)
    assert a.reconciliation.months == ("April 2026",)



# ---------------------------------------------------------------- grow / fix / monitor / reduce (V1 items 4-6)

APR, MAY = date(2026, 4, 10), date(2026, 5, 31)


def item_lines(start_row, item, months, *, n=3, refund=None):
    """n sale lines in each (day, net, cost) month, plus an optional refund line per month."""
    out, row = [], start_row
    for day, net, cost in months:
        for _ in range(n):
            out.append(line(row, item, str(D(net) / n), day, cost=str(D(cost) / n)))
            row += 1
        if refund:
            out.append(line(row, item, "-" + str(refund), day, refund=True))
            row += 1
    return out


def portfolio():
    return (item_lines(10, "Star", [(APR, "100", "40"), (MAY, "150", "60")])
            + item_lines(30, "Dud", [(APR, "100", "95"), (MAY, "100", "95")])
            + item_lines(50, "Returns", [(APR, "135", "40"), (MAY, "135", "40")], refund=35)
            + item_lines(70, "Steady", [(APR, "100", "60"), (MAY, "100", "60")]))


def test_a_strong_margin_and_a_rising_trend_is_grow_and_the_reasons_carry_the_numbers():
    star = by_name(build_products(portfolio(), None))["Star"]
    assert star.action == "grow"
    assert any("60.0%" in r and "your overall" in r for r in star.reasons)
    assert any("rose" in r for r in star.reasons)


def test_a_margin_far_below_the_rest_and_not_rising_is_reduce():
    dud = by_name(build_products(portfolio(), None))["Dud"]
    assert dud.action == "reduce" and any("5.0%" in r for r in dud.reasons)


def test_a_product_that_loses_money_is_reduce_whatever_its_trend():
    lines = item_lines(2, "Loss", [(APR, "100", "130"), (MAY, "200", "260")]) + item_lines(20, "Ok", [(APR, "100", "40"), (MAY, "100", "40")])
    loss = by_name(build_products(lines, None))["Loss"]
    assert loss.action == "reduce" and any("loses money" in r for r in loss.reasons)


def test_a_high_refund_rate_is_fix_and_says_how_much_was_refunded():
    r = by_name(build_products(portfolio(), None))["Returns"]
    assert r.action == "fix" and any("refunded" in x and "25.9%" in x for x in r.reasons)


def test_a_middling_product_is_monitor():
    steady = by_name(build_products(portfolio(), None))["Steady"]
    assert steady.action == "monitor" and steady.reasons


def test_an_estimated_cost_never_decides_on_margin_and_the_reasons_say_so():
    lines = item_lines(2, "A", [(APR, "100", "0"), (MAY, "150", "0")]) + item_lines(20, "B", [(APR, "100", "0"), (MAY, "100", "0")])
    stripped = [line(l.source_row, l.item, str(l.amount), l.sale_date) for l in lines]
    a = build_products(stripped, pl({date(2026, 4, 1): 200, date(2026, 5, 1): 250}, {date(2026, 4, 1): 80, date(2026, 5, 1): 100}))
    assert all(p.basis == "estimated" for p in a.products)
    assert all(p.action in ("monitor", "fix", None) for p in a.products)
    assert all(any("estimate" in x.lower() for x in p.limits) for p in a.products)


def test_without_any_cost_there_is_no_label_and_the_limit_says_what_is_missing():
    lines = item_lines(2, "A", [(APR, "100", "0"), (MAY, "100", "0")])
    a = build_products([line(l.source_row, l.item, str(l.amount), l.sale_date) for l in lines], None)
    assert a.products[0].action is None and any("cost" in x.lower() for x in a.products[0].limits)


def test_too_few_sales_means_monitor_with_that_reason():
    lines = portfolio() + [line(200, "Rare", "50", MAY, cost="1")]
    rare = by_name(build_products(lines, None))["Rare"]
    assert rare.action == "monitor" and any("too few" in r.lower() for r in rare.reasons)


def test_a_file_without_discount_figures_says_discounts_were_not_considered():
    assert any("discount" in x.lower() for x in by_name(build_products(portfolio(), None))["Star"].limits)


def test_every_label_has_evidence_rows():
    for p in build_products(portfolio(), None).products:
        assert p.reasons and p.source_rows
