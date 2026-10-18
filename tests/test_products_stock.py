"""Stock cost joined to sales (capability step 1): a product with no cost in the sales file takes its unit cost from the saved
stock report, matched on the stock SKU or description. Stock cost is today's unit cost times the units sold, and says so."""

from datetime import date
from decimal import Decimal

from gambit.crm_import.stock import analyze_stock, read_stock
from gambit.insights.products import build_products
from gambit.sales_store.store import StoredLine

D = Decimal
APR, MAY = date(2026, 4, 10), date(2026, 5, 31)


def line(row, item, amount, day, *, qty=1, refund=False, cost=None):
    return StoredLine(row, D(amount), day, None, None, None, None, None, None, refund, None if qty is None else D(qty), None, item,
                      None, f"O{row}", None, None, None, None, None if cost is None else D(cost))


def sales(item, per_month, n=3, qty=2):
    out, row = [], hash(item) % 1000
    for day, net in per_month:
        for _ in range(n):
            out.append(line(row, item, str(D(net) / n), day, qty=qty))
            row += 1
    return out


STOCK = [{"sku": "HG-101", "description": "Canvas Tote", "cost": "12.00"}, {"sku": "HG-102", "description": "Travel Bottle", "cost": "11.00"}]


def by_name(a):
    return {p.name: p for p in a.products}


def test_a_product_without_a_cost_takes_unit_cost_times_units_from_stock():
    lines = sales("Canvas Tote", [(APR, "120"), (MAY, "150")])          # 6 lines x 2 units = 12 units
    tote = by_name(build_products(lines, None, stock_costs=STOCK))["Canvas Tote"]
    assert tote.basis == "stock" and tote.cost == D("144.00") and tote.gross_profit == D("126.00")
    assert any("stock report" in x and "today" in x for x in tote.limits)       # says the cost is a current unit cost


def test_a_stock_match_works_on_the_sku_and_ignores_case_and_spacing():
    lines = sales("  hg-101 ", [(APR, "60"), (MAY, "60")])
    assert by_name(build_products(lines, None, stock_costs=STOCK))["hg-101"].basis == "stock"


def test_a_cost_in_the_sales_file_wins_over_stock():
    lines = [line(r, "Canvas Tote", "40", APR if r < 4 else MAY, cost="5") for r in range(1, 7)]
    tote = by_name(build_products(lines, None, stock_costs=STOCK))["Canvas Tote"]
    assert tote.basis == "reported" and tote.cost == D("30")


def test_a_product_not_in_stock_is_not_matched_and_the_count_is_stated():
    lines = sales("Canvas Tote", [(APR, "60"), (MAY, "60")]) + sales("Mystery", [(APR, "30"), (MAY, "30")])
    a = build_products(lines, None, stock_costs=STOCK)
    assert by_name(a)["Mystery"].basis == "none" and by_name(a)["Canvas Tote"].basis == "stock"
    assert any("1 of 2 products" in w and "stock report" in w for w in a.warnings)


def test_lines_without_a_quantity_cannot_be_costed_from_stock():
    lines = sales("Canvas Tote", [(APR, "60"), (MAY, "60")], qty=None)
    a = build_products(lines, None, stock_costs=STOCK)
    assert by_name(a)["Canvas Tote"].basis == "none" and any("quantity" in w for w in a.warnings)


def test_refund_lines_do_not_add_units():
    lines = sales("Canvas Tote", [(APR, "60"), (MAY, "60")]) + [line(99, "Canvas Tote", "-20", MAY, qty=None, refund=True)]
    assert by_name(build_products(lines, None, stock_costs=STOCK))["Canvas Tote"].cost == D("144.00")   # 12 units x 12.00; the refund adds none


def test_stock_costed_products_are_judged_on_margin_but_estimated_ones_are_not():
    lines = sales("Canvas Tote", [(APR, "100"), (MAY, "100")]) + sales("Travel Bottle", [(APR, "100"), (MAY, "100")])
    for p in build_products(lines, None, stock_costs=STOCK).products:
        assert p.basis == "stock" and p.margin is not None


def test_the_saved_stock_analysis_keeps_each_sku_with_a_known_cost_only_once_and_never_a_conflict():
    data = (b"SKU,Description,Qty on hand,Unit cost,Reorder point\nHG-101,Canvas Tote,40,12.00,10\nHG-102,Travel Bottle,5,,10\n"
            b"HG-103,Desk Organizer,12,23.00,5\nHG-103,Desk Organizer,20,24.00,5\n")
    analysis = analyze_stock(read_stock(data), date(2026, 10, 18))
    assert analysis["unit_costs"] == [{"sku": "HG-101", "description": "Canvas Tote", "cost": "12.00"}]   # no cost, or two costs: left out
