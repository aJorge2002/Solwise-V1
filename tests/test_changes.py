"""Month-on-month "what changed" (capability step 2) and per-product warning signals (step 4)."""

import calendar
from datetime import date
from decimal import Decimal

from gambit.insights.changes import build_changes, build_signals
from gambit.sales_store.store import StoredLine

D = Decimal


def line(row, item, amount, day, *, qty=1, refund=False, discount=None, cost=None):
    return StoredLine(row, D(amount), day, None, None, None, None if discount is None else D(discount), None, None, refund,
                      None if qty is None else D(qty), None, item, None, f"O{row}", None, None, None, None,
                      None if cost is None else D(cost))


def split(total, n):
    """total in n parts, exact to the cent (the last part takes the remainder)."""
    per = (D(total) / n).quantize(D("0.01"))
    return [per] * (n - 1) + [D(total) - per * (n - 1)]


class Rows:
    def __init__(self):
        self.n, self.lines = 0, []

    def add(self, item, day, net, *, n=3, qty=1, discount=None, cost=None, refund=None):
        nets = split(net, n)
        discounts = split(discount, n) if discount is not None else [None] * n
        costs = split(cost, n) if cost is not None else [None] * n
        for amount, d, c in zip(nets, discounts, costs):
            self.n += 1
            self.lines.append(line(self.n, item, str(amount), day, qty=qty, cost=None if c is None else str(c),
                                   discount=None if d is None else str(d)))
        if refund:
            self.n += 1
            self.lines.append(line(self.n, item, "-" + str(refund), day, qty=None, refund=True))
        return self


def month(m, day=None, year=2026):
    """A date in month m: its last day unless one is given (a month counts as complete when the file reaches its last day)."""
    return date(year, m, day or calendar.monthrange(year, m)[1])


# ---------------------------------------------------------------- what changed

def test_the_last_two_complete_months_are_compared_with_amount_and_percent():
    r = Rows().add("Star", month(4), "100").add("Star", month(5, 31), "150").add("Dud", month(4), "100").add("Dud", month(5, 31), "80")
    c = build_changes(r.lines)
    assert (c.month, c.before) == ("May 2026", "April 2026")
    assert c.total_now == D("230") and c.total_before == D("200") and c.change == D("30") and c.change_percent == D("15")


def test_a_month_the_file_only_partly_covers_is_not_compared():
    r = Rows().add("A", month(3), "100").add("A", month(4, 30), "200").add("A", month(5, 5), "5").add("B", month(5, 5), "5")
    assert build_changes(r.lines).month == "April 2026"


def test_movers_list_the_biggest_rises_and_falls_with_their_rows():
    r = (Rows().add("Star", month(4), "100").add("Star", month(5, 31), "180").add("Dud", month(4), "100").add("Dud", month(5, 31), "60")
         .add("Flat", month(4), "50").add("Flat", month(5, 31), "50"))
    c = build_changes(r.lines)
    assert [m.name for m in c.rises] == ["Star"] and c.rises[0].change == D("80") and c.rises[0].rows
    assert [m.name for m in c.falls] == ["Dud"] and c.falls[0].change == D("-40")


def test_fewer_than_two_complete_months_gives_nothing():
    assert build_changes(Rows().add("A", month(5, 31), "100").lines) is None
    assert build_changes([]) is None


def test_refunds_and_discounts_are_compared_only_when_the_file_has_them():
    r = Rows().add("A", month(4), "100", discount="10", refund=10).add("A", month(5, 31), "100", discount="30", refund=30)
    c = build_changes(r.lines)
    assert c.refunds_before == D("10") and c.refunds_now == D("30") and c.discounts_before == D("10") and c.discounts_now == D("30")
    plain = build_changes(Rows().add("A", month(4), "100").add("A", month(5, 31), "120").lines)
    assert plain.refunds_now is None and plain.discounts_now is None   # absent is not zero


# ---------------------------------------------------------------- signals

def kinds(signals):
    return {(s.kind, s.product) for s in signals}


def steady():
    r = Rows()
    for item in ("A", "B", "C", "D", "E"):
        for m in (3, 4, 5):
            r.add(item, month(m), "100", qty=2, cost="40", discount="5", refund=5)
    return r


def test_a_steady_portfolio_raises_no_signals():
    assert build_signals(steady().lines) == []


def test_a_refund_spike_is_flagged_for_that_product_only():
    r = steady()
    r.add("A", month(6), "100", refund=40).add("B", month(6), "100", refund=5)
    found = [s for s in build_signals(r.lines) if s.kind == "refund_spike"]
    assert [s.product for s in found] == ["A"] and "A" in found[0].text and found[0].rows and found[0].formula


def test_a_discount_jump_is_flagged():
    r = steady()
    r.add("B", month(6), "100", discount="40", qty=2, cost="40", refund=5)
    assert ("discount_spike", "B") in kinds(build_signals(r.lines))


def test_sales_concentrated_in_three_products_are_flagged():
    r = Rows()
    for item, net in (("A", "400"), ("B", "300"), ("C", "200"), ("D", "50"), ("E", "50")):
        r.add(item, month(4), net)
    s = [x for x in build_signals(r.lines) if x.kind == "concentration"]
    assert len(s) == 1 and "90.0%" in s[0].text


def test_a_month_that_stands_out_needs_six_months_of_data():
    def build(months):
        r = Rows()
        for m in range(1, months + 1):
            r.add("A", month(m), "300" if m == months else "100")
        return r.lines
    assert any(s.kind == "seasonality" for s in build_signals(build(6)))
    assert not any(s.kind == "seasonality" for s in build_signals(build(5)))


def test_a_rising_unit_cost_is_flagged():
    r = steady()
    r.add("C", month(6), "100", qty=2, cost="60", discount="5", refund=5)       # 10 a unit against 6.67
    assert ("cost_drift", "C") in kinds(build_signals(r.lines))


def test_too_few_sales_means_no_product_signal():
    r = steady()
    r.add("A", month(6), "100", n=1, refund=90)
    assert not any(s.kind == "refund_spike" for s in build_signals(r.lines))
