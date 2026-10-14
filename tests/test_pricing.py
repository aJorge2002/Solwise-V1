"""M9.2: the pricing builder (insights/pricing.py). Pure: one saved sales upload in; price history per item, what
happened after price changes, why sales changed (volume, mix, price: adds up exactly), discounts, the "1% more"
arithmetic, and prices worth testing. Never guessed: without quantities the price sections say so."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from gambit.insights.pricing import build_pricing
from gambit.sales_import.contracts import SalesKind
from gambit.sales_store.store import SavedUpload, StoredLine


def upload(kind=SalesKind.DETAIL, start=date(2024, 1, 1), end=date(2024, 6, 30)):
    return SavedUpload("up1", "alice", None, kind, None, "Sales", "manual", "x" * 64, "{}", start, end, 0, 0, "2024-07-01")


class Rows:
    def __init__(self):
        self.lines, self.row = [], 2

    def sell(self, item, month, qty, price, *, times=1, discount=None, no_qty=False, refund=False):
        for _ in range(times):
            amount = Decimal(str(price)) * Decimal(str(qty))
            self.lines.append(StoredLine(self.row, -amount if refund else amount, date(2024, month, 10), None, None, None,
                                         None if discount is None else Decimal(str(discount)), None, None, refund,
                                         None if no_qty else Decimal(str(qty)), None, item, None, None, None, None, None,
                                         None))
            self.row += 1
        return self


def steady(rows, item="Latte", price="4.00", qty=10, months=range(1, 7)):
    for m in months:
        rows.sell(item, m, qty, price)
    return rows


def history(view, item):
    return next(h for h in view.items if h.item == item)


def test_no_upload_or_a_summary_says_why():
    assert "sales file" in build_pricing(None, []).reason.lower()
    assert "summary" in build_pricing(upload(SalesKind.SUMMARY), Rows().sell("Latte", 1, 1, 4).lines).reason.lower()


def test_price_history_is_amount_over_quantity_per_month_and_a_5_percent_move_is_a_change():
    rows = steady(Rows(), months=range(1, 3))
    rows.sell("Latte", 3, 10, "4.20")  # +5.00%: a change
    rows.sell("Latte", 4, 10, "4.40")  # +4.76%: not a change
    h = history(build_pricing(upload(), rows.lines), "Latte")
    assert [(m.month, m.price, m.quantity) for m in h.months] == [
        ("2024-01", Decimal("4.00"), Decimal("10")), ("2024-02", Decimal("4.00"), Decimal("10")),
        ("2024-03", Decimal("4.20"), Decimal("10")), ("2024-04", Decimal("4.40"), Decimal("10"))]
    assert [m.changed for m in h.months] == [False, False, True, False]


def test_what_happened_after_a_change_uses_the_same_number_of_months_each_side_up_to_3():
    rows = steady(Rows(), months=range(1, 3))
    for m, q in ((3, 9), (4, 9), (5, 9), (6, 9)):
        rows.sell("Latte", m, q, "4.40")
    change = build_pricing(upload(), rows.lines).changes[0]
    assert change.item == "Latte" and change.month == "2024-03" and change.direction == "up"
    assert change.before == (Decimal("10"), Decimal("10")) and change.after == (Decimal("9"), Decimal("9"))


@pytest.mark.parametrize("extra", [Decimal("0"), Decimal("3.33")])
def test_volume_mix_and_price_add_up_exactly_to_the_change_in_sales(extra):
    rows = Rows()
    rows.sell("Latte", 2, 10, "4.00").sell("Muffin", 2, 10, "3.00").sell("Gone", 2, 1, "9.99")
    rows.sell("Latte", 5, 14, Decimal("4.40") + extra).sell("Muffin", 5, 7, "3.10").sell("New", 5, 3, "2.50")
    view = build_pricing(upload(), rows.lines)
    split = view.split
    assert (split.first, split.last) == ("2024-02", "2024-05")
    assert split.volume + split.mix + split.price + split.new - split.dropped == split.last_sales - split.first_sales
    assert split.new == Decimal("7.50") and split.dropped == Decimal("9.99")
    assert split.price > 0


def test_the_split_uses_full_months_only():
    rows = steady(Rows(), months=range(1, 7))
    split = build_pricing(upload(start=date(2024, 1, 15), end=date(2024, 6, 20)), rows.lines).split
    assert (split.first, split.last) == ("2024-02", "2024-05")


def test_discounts_share_average_and_items():
    rows = Rows().sell("Muffin", 1, 1, "3.00", times=3, discount="1.00").sell("Muffin", 1, 1, "4.00")
    rows.sell("Latte", 1, 1, "4.00", times=6)
    d = build_pricing(upload(), rows.lines).discounts
    assert d.rows_share == "30.0%"  # 3 of 10 rows
    assert d.average == "25.0%"  # 3.00 off 12.00 before discount
    assert d.items[0].item == "Muffin" and d.items[0].rows_share == "75.0%"


def test_the_one_percent_arithmetic_is_one_percent_of_last_full_months_sales():
    rows = steady(Rows(), price="4.00", qty=100)
    view = build_pricing(upload(), rows.lines)
    latte = next(a for a in view.one_percent if a.item == "Latte")
    assert latte.month == "2024-06" and latte.extra == Decimal("4.00")  # 1% of 400.00
    assert "not a forecast" in view.one_percent_note


def test_without_quantities_the_price_sections_say_so_and_discounts_still_show():
    rows = Rows().sell("Latte", 1, 1, "4.00", times=3, no_qty=True, discount="0.50")
    view = build_pricing(upload(), rows.lines)
    assert view.items == () and view.changes == () and view.split is None
    assert "quantity" in view.no_quantity.lower()
    assert view.discounts is not None


def test_an_item_with_a_missing_quantity_is_never_given_a_price():
    rows = steady(Rows(), months=range(1, 4)).sell("Latte", 2, 1, "4.00", no_qty=True)
    assert all(h.item != "Latte" for h in build_pricing(upload(), rows.lines).items)


def test_refunds_are_left_out_of_prices():
    rows = steady(Rows(), months=range(1, 3)).sell("Latte", 2, 1, "4.00", refund=True)
    h = history(build_pricing(upload(), rows.lines), "Latte")
    assert [m.price for m in h.months] == [Decimal("4.00"), Decimal("4.00")]


def test_worth_testing_a_rise_that_kept_its_quantity_within_10_percent():
    held = steady(Rows(), qty=10, months=range(1, 4))
    for m in (4, 5, 6):
        held.sell("Latte", m, 9, "4.40")  # -10%: held
    lost = steady(Rows(), qty=10, months=range(1, 4))
    for m in (4, 5, 6):
        lost.sell("Latte", m, 8, "4.40")  # -20%: not held
    assert any(t.rule == "rise_held" and t.item == "Latte" for t in build_pricing(upload(), held.lines).worth_testing)
    assert not any(t.rule == "rise_held" for t in build_pricing(upload(), lost.lines).worth_testing)


def test_worth_testing_a_top_item_with_no_change_in_6_months():
    six = build_pricing(upload(), steady(Rows(), months=range(1, 7)).lines)
    five = build_pricing(upload(), steady(Rows(), months=range(1, 6)).lines)
    assert any(t.rule == "no_change" and t.item == "Latte" for t in six.worth_testing)
    assert not any(t.rule == "no_change" for t in five.worth_testing)


def test_worth_testing_an_item_discounted_on_more_than_30_percent_of_its_sales():
    def view(discounted):
        rows = Rows().sell("Muffin", 1, 1, "3.00", times=discounted, discount="0.50")
        rows.sell("Muffin", 1, 1, "3.00", times=10 - discounted)
        return build_pricing(upload(), rows.lines)
    assert any(t.rule == "often_discounted" for t in view(4).worth_testing)
    assert not any(t.rule == "often_discounted" for t in view(3).worth_testing)  # exactly 30%


def test_worth_testing_is_worded_as_testing_never_as_an_instruction():
    rows = steady(Rows(), months=range(1, 7))
    for t in build_pricing(upload(), rows.lines).worth_testing:
        assert "consider testing" in t.text.lower() and "raise your price" not in t.text.lower()


def test_findings_and_figures_carry_formula_and_rows():
    held = steady(Rows(), qty=10, months=range(1, 4))
    for m in (4, 5, 6):
        held.sell("Latte", m, 10, "4.40")
    view = build_pricing(upload(), held.lines)
    assert view.findings and all(f.area_key == "pricing" for f in view.findings)
    for f in list(view.findings) + list(view.worth_testing):
        assert f.formula and "row" in f.source


def test_price_history_uses_the_price_before_discounts_so_more_discounting_is_not_a_price_change():
    rows = Rows()
    rows.sell("Muffin", 1, 1, "3.00", times=4).sell("Muffin", 1, 1, "2.40", times=1, discount="0.60")
    rows.sell("Muffin", 2, 1, "3.00", times=2).sell("Muffin", 2, 1, "2.40", times=3, discount="0.60")
    h = history(build_pricing(upload(), rows.lines), "Muffin")
    assert [m.price for m in h.months] == [Decimal("3.00"), Decimal("3.00")]
    assert not any(m.changed for m in h.months)


# ---------------------------------------------------------------- accuracy milestone (2026-10-13): no false "unchanged"


def test_small_monthly_rises_that_add_up_are_never_called_unchanged():
    """Five 4% rises: no single month reaches 5%, but the price ends 21.67% higher (100.00 -> 121.67). Key worked by
    hand: 100 x 1.04^5 = 121.6653 -> 121.67 at cents (each month is rounded to cents before the next rise)."""
    rows, price = Rows(), Decimal("100.00")
    for m in range(1, 7):
        rows.sell("Latte", m, 10, price)
        price = (price * Decimal("1.04")).quantize(Decimal("0.01"))
    view = build_pricing(upload(), rows.lines)
    assert [mp.price for mp in history(view, "Latte").months][-1] == Decimal("121.67")
    assert not any(m.changed for m in history(view, "Latte").months)  # the monthly flag is unchanged by design
    assert not any(t.rule == "no_change" for t in view.worth_testing)
    assert not any("has not changed" in t.text for t in view.worth_testing)


def test_a_steady_price_says_what_was_measured_not_that_it_never_changed():
    view = build_pricing(upload(), steady(Rows(), price="4.00", months=range(1, 7)).lines)
    idea = next(t for t in view.worth_testing if t.rule == "no_change")
    assert "has not changed" not in idea.text
    assert "within 5%" in idea.text and "$4.00" in idea.text and "6 months" in idea.text


def test_the_one_percent_note_states_its_cost_assumption_instead_of_claiming_no_cost():
    view = build_pricing(upload(), steady(Rows(), price="4.00", qty=100).lines)
    assert "adds no cost" not in view.one_percent_note
    assert "card fees" in view.one_percent_note
