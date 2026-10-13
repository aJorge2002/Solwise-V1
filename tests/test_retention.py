"""M9.1: the retention builder (insights/retention.py). Pure: one saved sales upload in, who is active, at risk or
lapsed (from the business's own visit rhythm), who to contact first, new vs returning sales by month, and whether new
customers come back. Walk-ins are left out and their share is stated."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from gambit.insights.retention import build_retention
from gambit.sales_import.contracts import SalesKind
from gambit.sales_store.store import SavedUpload, StoredLine

START = date(2024, 1, 1)


def upload(kind=SalesKind.DETAIL):
    return SavedUpload("up1", "alice", None, kind, None, "Sales", "manual", "x" * 64, "{}", START, date(2024, 6, 30), 0, 0,
                       "2024-07-01")


class Rows:
    def __init__(self):
        self.lines, self.row = [], 2

    def buy(self, name, day, amount="10.00", *, code=None, refund=False):
        self.lines.append(StoredLine(self.row, Decimal(amount), START + timedelta(days=day), None, None, None, None, None,
                                     None, refund, None, None, "Latte", None, None, None, None, code, name))
        self.row += 1
        return self


def regulars(rows, n=5, every=10, until=150, spend="10.00"):
    """n customers who each buy every ``every`` days from day 0 to ``until``: typical gap = every."""
    for i in range(n):
        for day in range(0, until + 1, every):
            rows.buy(f"Regular {i}", day, spend)
    return rows


def status_of(view, name):
    return next(c.status for c in view.customers if c.name == name)


def test_no_upload_or_a_summary_file_says_why_there_is_no_retention():
    assert "sales file" in build_retention(None, []).reason.lower()
    assert "summary" in build_retention(upload(SalesKind.SUMMARY), Rows().buy("Ann", 0).lines).reason.lower()


def test_a_file_with_no_customers_says_so():
    rows = Rows().buy(None, 0).buy(None, 5)
    assert "customer" in build_retention(upload(), rows.lines).reason.lower()


def test_the_typical_gap_is_the_median_days_between_repeat_purchases():
    view = build_retention(upload(), regulars(Rows()).lines)
    assert view.typical_gap == 10 and view.rhythm == "own"


def test_cut_offs_are_1_5x_and_3x_the_typical_gap_exactly():
    rows = regulars(Rows(), until=150)  # last date in the file: day 150; gap 10 -> active <= 15, at risk <= 30
    rows.buy("Edge active", 135).buy("Edge active", 125)
    rows.buy("Just at risk", 134).buy("Just at risk", 124)
    rows.buy("Edge at risk", 120).buy("Edge at risk", 110)
    rows.buy("Just lapsed", 119).buy("Just lapsed", 109)
    view = build_retention(upload(), rows.lines)
    assert status_of(view, "Edge active") == "active"   # 15 days = 1.5 x 10
    assert status_of(view, "Just at risk") == "at_risk"  # 16 days
    assert status_of(view, "Edge at risk") == "at_risk"  # 30 days = 3 x 10
    assert status_of(view, "Just lapsed") == "lapsed"    # 31 days


def test_with_fewer_than_5_repeat_customers_fixed_30_and_60_day_windows_are_used_and_said():
    rows = Rows().buy(None, 100)  # the file's last sale: day 100
    for name, last in (("Thirty", 70), ("Thirty one", 69), ("Sixty", 40), ("Sixty one", 39)):
        rows.buy(name, last - 5).buy(name, last)
    view = build_retention(upload(), rows.lines)
    assert view.rhythm == "fixed" and "fewer than 5" in view.rhythm_note
    assert [status_of(view, n) for n in ("Thirty", "Thirty one", "Sixty", "Sixty one")] == [
        "active", "at_risk", "at_risk", "lapsed"]


def test_a_customer_who_bought_once_is_not_lapsed_and_is_never_on_the_contact_list():
    rows = regulars(Rows(), until=150).buy("Once long ago", 3, "500.00")
    view = build_retention(upload(), rows.lines)
    assert status_of(view, "Once long ago") == "one_visit"
    assert "Once long ago" not in [c.name for c in view.contact_first]
    assert any(f.label == "Bought once" and f.value.startswith("1 of") for f in view.figures)


def test_who_to_contact_first_is_at_risk_and_lapsed_by_past_spend_top_10():
    rows = regulars(Rows(), until=200)
    for i in range(12):
        rows.buy(f"Gone {i:02d}", 10, str(100 + i)).buy(f"Gone {i:02d}", 20, "1.00")
    view = build_retention(upload(), rows.lines)
    names = [c.name for c in view.contact_first]
    assert len(names) == 10 and names[0] == "Gone 11" and "Gone 00" not in names and "Gone 01" not in names
    assert all(c.status in ("at_risk", "lapsed") for c in view.contact_first)


def test_walk_ins_are_left_out_and_their_share_is_stated():
    rows = regulars(Rows(), n=5, until=40)  # 5 x 5 visits x 10.00 = 250.00
    rows.buy(None, 3, "250.00")
    view = build_retention(upload(), rows.lines)
    assert view.walk_in_share.value == "50.0%"
    assert all(c.name for c in view.customers)


def test_codes_are_used_when_names_were_deleted():
    rows = Rows().buy(None, 0, code=7).buy(None, 10, code=7)
    view = build_retention(upload(), rows.lines)
    assert [c.name for c in view.customers] == ["Customer 0007"]


def test_new_and_returning_sales_by_month_add_up_to_named_sales():
    rows = Rows().buy("Ann", 0, "10.00").buy("Ann", 40, "20.00").buy("Bo", 41, "5.00")
    view = build_retention(upload(), rows.lines)
    months = {m.month: (m.new, m.returning) for m in view.by_month}
    assert months == {"2024-01": (Decimal("10.00"), Decimal("0")), "2024-02": (Decimal("5.00"), Decimal("20.00"))}


def test_monthly_groups_need_3_months_and_show_who_bought_again():
    short = build_retention(upload(), Rows().buy("Ann", 0).buy("Ann", 40).lines)
    assert short.groups == () and "3 months" in short.groups_note
    rows = Rows().buy("Ann", 0).buy("Ann", 35).buy("Bo", 1).buy("Cy", 61)
    view = build_retention(upload(), rows.lines)
    january = view.groups[0]
    assert january.month == "2024-01" and january.size == 2
    assert january.came_back == ("50.0%", "0.0%")  # Feb: Ann of Ann+Bo; Mar: nobody


def test_spend_at_risk_over_10_percent_of_sales_is_a_finding():
    rows = regulars(Rows(), until=150)  # 5 x 16 x 10 = 800 active
    rows.buy("Big gone", 10, "150.00").buy("Big gone", 20, "1.00")
    finding = [f for f in build_retention(upload(), rows.lines).findings if "at risk or have lapsed" in f.text]
    assert finding and finding[0].area_key == "customer_retention"
    small = regulars(Rows(), until=150).buy("Small gone", 10, "5.00").buy("Small gone", 20, "1.00")
    assert not [f for f in build_retention(upload(), small.lines).findings if "at risk or have lapsed" in f.text]


def test_most_new_customers_not_coming_back_is_a_finding():
    rows = regulars(Rows(), until=150)
    for i in range(6):
        rows.buy(f"Once {i}", 50 + i)  # new (well after the file starts), one visit each, long ago enough to have come back
    texts = [f.text for f in build_retention(upload(), rows.lines).findings]
    assert any("did not come back" in t for t in texts)


def test_every_figure_and_finding_has_a_formula_and_rows():
    rows = regulars(Rows(), until=150).buy("Big gone", 10, "150.00").buy("Big gone", 20, "1.00")
    view = build_retention(upload(), rows.lines)
    for f in list(view.figures) + list(view.findings):
        assert f.formula and "row" in f.source, f
