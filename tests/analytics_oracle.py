"""Generated files with known answers, recounted independently and compared with what Solwise says (2026-12-22).

The hand-keyed benchmark (``accuracy_cases.py``) checks 31 files and 122 figures, too few to say anything about 99.99%: with
no error seen, 95% confidence in that rate needs about 30,000 figures. Each ``case_*`` function here draws one random file,
works out every answer from the numbers it drew (``Fraction`` and integers only, never a Solwise calculation), feeds the file
to the real reader and engine, and records one check per figure. The files are synthetic: this measures the arithmetic, the
reading of the layouts drawn here and the wording of figures, not every file an owner may have.

Used by ``tests/test_analytics_oracle.py`` (a fixed sample in the suite) and ``scripts/accuracy_oracle.py`` (the long run)."""

from __future__ import annotations

import calendar
import csv
import io
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

TODAY = date(2026, 12, 22)


@dataclass
class Checks:
    total: Counter = field(default_factory=Counter)
    wrong: list[tuple[str, str, str, str, str]] = field(default_factory=list)   # family, figure, expected, got, file

    def same(self, family: str, figure: str, expected: Any, got: Any, source: str = "") -> None:
        self.total[family] += 1
        if expected != got:
            self.wrong.append((family, figure, repr(expected), repr(got), source))

    def merge(self, other: "Checks") -> None:
        self.total.update(other.total)
        self.wrong.extend(other.wrong)


# ---------------------------------------------------------------- exact helpers (no Solwise code)

def half_even(value: Fraction, places: int) -> Decimal:
    scaled = value * 10 ** places
    whole, rest = divmod(scaled.numerator, scaled.denominator)
    twice = rest * 2
    if twice > scaled.denominator or (twice == scaled.denominator and whole % 2):
        whole += 1
    return Decimal(whole).scaleb(-places)


def pct(value: Fraction, places: int = 2) -> str:
    return f"{half_even(value * 100, places):.{places}f}%"


def usd(cents: int | Fraction) -> str:
    amount = half_even(Fraction(cents) / 100, 2)
    return f"{'-' if amount < 0 else ''}${abs(amount):,.2f}"


def dec(cents: int) -> Decimal:
    return Decimal(cents).scaleb(-2)


def plain(value: Fraction, places: int = 2) -> str:
    return f"{half_even(value, places):.{places}f}"


def written(rng: random.Random, cents: int, style: str) -> str:
    """One amount the way an export writes it."""
    body = f"{abs(cents) // 100}.{abs(cents) % 100:02d}"
    if style != "plain":
        body = f"{abs(cents) // 100:,}.{abs(cents) % 100:02d}"
    if style == "dollar":
        body = "$" + body
    if cents >= 0:
        return body
    return f"({body})" if style in ("grouped", "dollar") and rng.random() < 0.6 else "-" + body


def table(rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(rows)
    return out.getvalue().encode("utf-8")


def month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def amount(rng: random.Random, top: int = 5_000_000) -> int:
    return rng.randint(1, 10 ** rng.randint(2, 9) if top > 10 ** 8 else top)


# ---------------------------------------------------------------- profit and loss

PL_LINES = {"revenue": ("Product sales", "Service revenue", "Subscription revenue"),
            "revenue_adjustment": ("Refunds", "Sales returns"),
            "cogs": ("Materials", "Direct labour"),
            "opex": ("Rent", "Advertising", "Wages", "Software"),
            "other_income": ("Interest income",), "other_expense": ("Interest expense",), "tax": ("Income tax",)}


def case_pl(rng: random.Random, checks: Checks) -> None:
    from gambit.books.report import analyze_to_report
    from gambit.insights.patterns import notable_patterns
    from gambit.insights.viewmodel import _display, build_dashboard

    months = rng.randint(1, 6)
    first = rng.randint(1, 12 - months + 1)
    year = rng.randint(2020, 2026)
    periods = [(date(year, m, 1), month_end(year, m)) for m in range(first, first + months)]
    picked = {c: rng.sample(names, rng.randint(1, len(names))) for c, names in PL_LINES.items()}
    size = rng.choice((10_000, 1_000_000, 90_000_000))
    cells: dict[tuple[int, str, str], int] = {}
    rows = [["period_start", "period_end", "account", "category", "subcategory", "amount", "currency", "unit_scale", "line_role",
             "accounting_basis"]]
    for p, (start, end) in enumerate(periods):
        for category, names in picked.items():
            for name in names:
                small = category not in ("revenue", "opex", "cogs")
                value = 0 if small and rng.random() < 0.2 else rng.randint(1, size // (20 if small else 1))
                cells[p, category, name] = value
                rows.append([start.isoformat(), end.isoformat(), name, category, "", f"{value // 100}.{value % 100:02d}", "USD", "1",
                             "detail", "accrual"])
    data = table(rows)
    source = data.decode()
    report = analyze_to_report(data)
    metrics = {m["id"]: m for m in report["metrics"]}
    totals: list[dict[str, int]] = []
    for p, (start, end) in enumerate(periods):
        pid = f"P{start.isoformat()}_{end.isoformat()}"
        s = {c: sum(v for (q, k, _n), v in cells.items() if q == p and k == c) for c in PL_LINES}
        net = s["revenue"] - s["revenue_adjustment"]
        gross = net - s["cogs"]
        operating = gross - s["opex"]
        expenses = s["cogs"] + s["opex"] + s["other_expense"]
        profit = operating + s["other_income"] - s["other_expense"] - s["tax"]
        t = {"total_revenue": s["revenue"], "revenue_adjustments": s["revenue_adjustment"], "net_revenue": net,
             "cost_of_goods_sold": s["cogs"], "gross_profit": gross, "operating_expenses": s["opex"], "operating_profit": operating,
             "other_income": s["other_income"], "other_expenses": s["other_expense"], "total_expenses": expenses,
             "tax_expense": s["tax"], "net_profit": profit}
        totals.append(t)
        for key, cents in t.items():
            m = metrics.get(f"{key}.v1:{pid}") or {}
            checks.same("pl money", key, usd(cents), _display(m) if m.get("status") == "ok" else m.get("status"), source)
        for key, top in (("gross_margin", gross), ("operating_margin", operating), ("net_margin", profit)):
            m = metrics.get(f"{key}.v1:{pid}") or {}
            checks.same("pl percent", key, pct(Fraction(top, net)) if net > 0 else "invalid",
                        _display(m) if m.get("status") == "ok" else m.get("status"), source)
        for (q, category, name), cents in cells.items():
            if q != p or category not in ("cogs", "opex", "other_expense"):
                continue
            slug = name.casefold().replace(" ", "-")
            m = metrics.get(f"expense_category_contribution.v1:{pid}:{category}:{slug}") or {}
            checks.same("pl percent", f"share of {name}", pct(Fraction(cents, expenses)) if expenses > 0 else "invalid",
                        _display(m) if m.get("status") == "ok" else m.get("status"), source)
        if p:
            before = totals[p - 1]["net_revenue"]
            prev = f"P{periods[p - 1][0].isoformat()}_{periods[p - 1][1].isoformat()}"
            m = metrics.get(f"revenue_percentage_change.v1:{prev}:{pid}") or {}
            checks.same("pl percent", "net revenue change", pct(Fraction(net - before, before)) if before > 0 else "invalid",
                        _display(m) if m.get("status") == "ok" else m.get("status"), source)
    if len(periods) > 1 and all(t["net_revenue"] > 0 for t in totals[-2:]):
        a, b = totals[-2], totals[-1]
        label = f"{periods[-1][0].isoformat()} to {periods[-1][1].isoformat()}"
        fell = [p.text for p in notable_patterns(report) if p.rule == "revenue_decline" and label in p.text.split(" and ", 1)[-1][:40]]
        change = Fraction(b["net_revenue"] - a["net_revenue"], a["net_revenue"])
        if change < 0 and fell:
            checks.same("pl wording", "net revenue fell", True, f"fell {pct(-change)} " in fell[0], source)
        view = build_dashboard(report, notable_patterns(report))
        card = next(k for k in view["kpis"] if k["label"] == "Net revenue")
        checks.same("pl wording", "net revenue card", ("+" if change >= 0 else "-") + pct(abs(change)), card["change"].split(" vs ")[0], source)


# ---------------------------------------------------------------- sales

ITEMS = ("Latte", "Muffin", "Beans", "Total Gym Pass", "Tea", "Cold Brew")
PEOPLE = ("Ann Lee", "Bob Ray", "Total Wine", "Cy Dunn", "Di Fox", "Ed Orr", "Flo Kay", "Gus Poe")
STYLES = ("plain", "grouped", "dollar")


def spelled(rng: random.Random, name: str, loose: bool) -> str:
    return rng.choice((name, name, name, name.upper(), name.lower())) if loose else name


@dataclass
class Sale:
    row: int
    day: date
    item: str
    person: str | None
    qty: int
    cents: int            # the row's amount; negative for a refund
    discount: int
    cost: int
    refund: bool


def draw_sales(rng: random.Random) -> tuple[bytes, list[Sale]]:
    start = date(rng.randint(2021, 2025), rng.randint(1, 12), 1) + timedelta(days=rng.choice((0, 0, 0, rng.randint(1, 27))))
    span = rng.randint(20, 330)
    style, loose = rng.choice(STYLES), rng.random() < 0.3
    items, people = ITEMS[:rng.randint(1, len(ITEMS))], PEOPLE[:rng.randint(1, len(PEOPLE))]
    price = {i: rng.choice((rng.randint(5, 99), rng.randint(100, 9_999), rng.randint(10_000, 300_000))) for i in items}
    sales: list[Sale] = []
    person_first = rng.random() < 0.5
    head = ["Customer", "Date"] if person_first else ["Date", "Customer"]
    rows = [head + ["Item", "Quantity", "Discount", "Product Cost", "Status", "Amount"]]
    days = [start + timedelta(days=d) for d in sorted(rng.randint(0, span) for _ in range(rng.randint(3, 70)))]
    days[0] = start
    if rng.random() < 0.6:
        days[-1] = month_end(days[-1].year, days[-1].month)
    for day in days:
        item = rng.choice(items)
        if rng.random() < 0.05:
            price[item] = max(1, price[item] * rng.randint(90, 115) // 100)
        qty = rng.randint(1, 40)
        listed = qty * price[item] + (rng.randint(-qty // 2, qty // 2) if price[item] < 100 else 0)   # a price below a cent apart
        listed = max(qty, listed)
        discount = listed * rng.randint(5, 40) // 100 if rng.random() < 0.25 else 0
        refund = rng.random() < 0.08
        person = rng.choice(people) if rng.random() < 0.85 or person_first else None
        cents = -(listed - discount) if refund else listed - discount
        cost = 0 if refund else listed * rng.randint(20, 90) // 100
        sale = Sale(len(rows) + 1, day, item, person, qty, cents, 0 if refund else discount, cost, refund)
        who, what = spelled(rng, person, loose) if person else "", spelled(rng, item, loose)
        lead = [who, day.isoformat()] if person_first else [day.isoformat(), who]
        rows.append(lead + [what, str(qty), written(rng, sale.discount, style), "" if refund else written(rng, cost, style),
                            "Refunded" if refund else "Completed", written(rng, cents, style)])
        sales.append(sale)
    if rng.random() < 0.3:   # the export's own total row
        total = rng.choice(("Total", "Grand Total", "TOTAL:", "Subtotal"))
        rows.append([total, "", "", str(sum(s.qty for s in sales)), "", "", "", written(rng, sum(s.cents for s in sales), style)])
    return table(rows), sales


def comparable_months(sales: list[Sale]) -> list[tuple[int, int]]:
    """The two months to compare, or none: months with sales, less a last one cut short and a first one that starts later than the
    file's longest quiet spell, and only when the two are neighbours."""
    days = sorted({s.day for s in sales})
    months = sorted({(d.year, d.month) for d in days})
    if len(months) > 1 and days[-1] != month_end(days[-1].year, days[-1].month):
        months.pop()
    quiet = max([(b - a).days for a, b in zip(days, days[1:])] or [0])
    if len(months) > 1 and days[0].day - 1 > quiet:
        months.pop(0)
    pair = months[-2:]
    return pair if len(pair) == 2 and (month_end(*pair[0]) + timedelta(days=1)) == date(*pair[1], 1) else []


def case_sales(rng: random.Random, checks: Checks) -> None:
    from gambit.insights.changes import build_changes
    from gambit.insights.pricing import build_pricing
    from gambit.insights.products import build_products
    from gambit.insights.retention import build_retention
    from gambit.insights.sales_overview import build_overview
    from gambit.sales_import.contracts import ImportStatus, SalesOptions
    from gambit.sales_import.reader import import_sales
    from gambit.sales_store.store import SavedUpload, StoredLine

    data, sales = draw_sales(rng)
    source = data.decode()
    result = import_sales(data, SalesOptions(today=TODAY, exact_copies="each"))
    checks.same("sales read", "status", ImportStatus.READY, result.status, source)
    if result.status is not ImportStatus.READY:
        return
    codes: dict[str, int] = {}
    lines = [StoredLine(l.source_row, l.amount, l.sale_date, l.period_start, l.period_end, l.gross_amount, l.discount, l.tax, l.tip,
                        l.refund, l.quantity, l.unit_price, l.item, l.item_category, l.order_id, l.channel, l.location,
                        codes.setdefault(l.customer_name, len(codes) + 1) if l.customer_name else None, l.customer_name,
                        l.product_cost, l.shipping, l.order_total) for l in result.lines]
    checks.same("sales read", "rows", len(sales), result.counts.rows_read, source)
    lo, hi = min(s.day for s in sales), max(s.day for s in sales)
    upload = SavedUpload("u", "o", None, result.kind, result.layout, "", "layout", "", '{"evidence": {"refunds_provided": true}}',
                         lo, hi, len(sales), 0, "2026-12-22")
    net = sum(s.cents for s in sales)
    over = build_overview(upload, lines)
    figures = {f.figure_id: f.value for f in over.totals}
    checks.same("sales totals", "net", dec(net), figures["net_sales"], source)
    checks.same("sales totals", "gross", dec(sum(s.cents for s in sales if not s.refund)), figures["gross_sales"], source)
    checks.same("sales totals", "refunds", dec(sum(s.cents for s in sales if s.refund)), figures["refunds"], source)
    clear = any(s.discount > 100 for s in sales) or not any(s.discount for s in sales) or b"$" in data
    if not clear:   # no unit price and every discount $1 or less: cents and rates look the same, so the owner is told instead
        checks.same("sales read", "unclear discounts are said", True, any(p.code == "discount_unclear" for p in result.problems), source)
    elif "discounts" in figures:
        checks.same("sales totals", "discounts", dec(sum(s.discount for s in sales)), figures.get("discounts"), source)
    by_month: dict[str, int] = defaultdict(int)
    by_item: dict[str, int] = defaultdict(int)
    by_person: dict[str, int] = defaultdict(int)
    for s in sales:
        by_month[s.day.strftime("%Y-%m")] += s.cents
        by_item[s.item] += s.cents
        if s.person:
            by_person[s.person] += s.cents
    checks.same("sales ranked", "by month", [(k, dec(v)) for k, v in sorted(by_month.items())], [(r.label, r.amount) for r in over.by_month], source)
    fold = lambda ranked: sorted((r.label.casefold(), r.amount) for r in ranked)   # noqa: E731
    checks.same("sales ranked", "items", sorted((k.casefold(), dec(v)) for k, v in by_item.items()), fold(over.top_items), source)
    checks.same("sales ranked", "customers", sorted((k.casefold(), dec(v)) for k, v in by_person.items()), fold(over.top_customers), source)
    visits = {p: sorted({s.day for s in sales if s.person == p and not s.refund}) for p in by_person}
    repeat = sum(1 for d in visits.values() if len(d) > 1)
    if by_person:
        checks.same("sales customers", "repeat customers", repeat, over.repeat_customers.value if over.repeat_customers else None, source)
    if net:
        nobody = sum(s.cents for s in sales if not s.person)
        got = over.no_customer_share.value if over.no_customer_share else None
        checks.same("sales percent", "no customer share", half_even(Fraction(nobody * 100, net), 1), got, source)

    # retention, by its documented rules
    if by_person:
        kept = build_retention(upload, lines)
        gaps = sorted((b - a).days for d in visits.values() for a, b in zip(d, d[1:]))
        if repeat >= 5:
            mid = len(gaps) // 2
            middle = Fraction(gaps[mid]) if len(gaps) % 2 else Fraction(gaps[mid - 1] + gaps[mid], 2)
            gap = max(1, int(half_even(middle, 0)))
            active, risk = gap * 3 // 2, gap * 3
        else:
            gap, active, risk = 20, 30, 60
        checks.same("retention", "typical gap", gap, kept.typical_gap, source)
        states = Counter()
        for p, d in visits.items():
            if not d:
                states["no_purchase"] += 1
            elif len(d) == 1:
                states["one_visit"] += 1
            else:
                since = (hi - d[-1]).days
                states["active" if since <= active else "at_risk" if since <= risk else "lapsed"] += 1
        got = Counter(c.status for c in kept.customers)
        for state in ("active", "at_risk", "lapsed", "one_visit"):
            checks.same("retention", state, states[state], got[state], source)
        named = [s for s in sales if s.person]
        arrived = {p: min((d[0] for d in [visits[p]] if d), default=min(s.day for s in named if s.person == p)) for p in by_person}
        for m in kept.by_month:
            here = [s for s in named if s.day.strftime("%Y-%m") == m.month]
            new = sum(s.cents for s in here if arrived[s.person].strftime("%Y-%m") == m.month)
            checks.same("retention", "new and returning", (dec(new), dec(sum(s.cents for s in here) - new)), (m.new, m.returning), source)

    # months side by side, and prices
    whole = comparable_months(sales)
    in_month = lambda ym, rows: [s for s in rows if (s.day.year, s.day.month) == ym]   # noqa: E731
    view = build_changes(lines)
    checks.same("month change", "can be compared", bool(whole), view is not None, source)
    if whole and view is not None:
        was, now = (sum(s.cents for s in in_month(ym, sales)) for ym in whole[-2:])
        name = lambda ym: f"{calendar.month_name[ym[1]]} {ym[0]}"   # noqa: E731
        checks.same("month change", "months", (name(whole[-2]), name(whole[-1])), (view.before, view.month), source)
        checks.same("month change", "totals", (dec(was), dec(now)), (view.total_before, view.total_now), source)
        checks.same("month change", "percent", half_even(Fraction((now - was) * 100, was), 1) if was > 0 else None, view.change_percent, source)

    priced = build_pricing(upload, lines)
    sold = [s for s in sales if not s.refund]
    history = {h.item.casefold(): h for h in priced.items}
    for item in {s.item for s in sold}:
        h = history.get(item.casefold())
        months = sorted({(s.day.year, s.day.month) for s in sold if s.item == item})
        checks.same("prices", "months with a price", len(months), len(h.months) if h else 0, source)
        if h is None or len(h.months) != len(months) or not clear:
            continue
        previous = None
        for ym, got_month in zip(months, h.months):
            rows = [s for s in in_month(ym, sold) if s.item == item]
            price = Fraction(sum(s.cents + s.discount for s in rows), sum(s.qty for s in rows))
            checks.same("prices", "average price", half_even(price / 100, 2), got_month.price, source)
            moved = previous is not None and abs(price - previous) / previous >= Fraction(5, 100)
            checks.same("prices", "price changed", moved, got_month.changed, source)
            previous = price
    if priced.split is not None:
        s = priced.split
        checks.same("prices", "split adds up", s.last_sales - s.first_sales, s.volume + s.mix + s.price + s.new - s.dropped, source)

    # products
    table_ = {r.name.casefold(): r for r in build_products(lines, None).products}
    profits = {}
    for item in by_item:
        rows = [s for s in sales if s.item == item]
        good = [s for s in rows if not s.refund]
        r = table_.get(item.casefold())
        checks.same("products", "listed", True, r is not None, source)
        if r is None:
            continue
        checks.same("products", "net and units", (dec(by_item[item]), sum(s.qty for s in good) if good else None), (r.net_sales, r.units), source)
        if good:
            profits[item] = by_item[item] - sum(s.cost for s in good)
            checks.same("products", "gross profit", dec(profits[item]), r.gross_profit, source)
            if by_item[item] > 0:
                checks.same("products", "margin", half_even(Fraction(profits[item] * 100, by_item[item]), 1),
                            round(r.margin * 100, 1) if r.margin is not None else None, source)


# ---------------------------------------------------------------- summary sales file (one row per item, with a total row)

def case_sales_summary(rng: random.Random, checks: Checks) -> None:
    from gambit.sales_import.contracts import Field, SalesKind, SalesOptions
    from gambit.sales_import.reader import import_sales

    items = list(ITEMS[:rng.randint(2, len(ITEMS))])
    cents = {i: rng.randint(100, 900_000) for i in items}
    style = rng.choice(STYLES)
    rows = [["Item", "Net sales"]] + [[i, written(rng, cents[i], style)] for i in items]
    label = rng.choice(("Total", "Grand Total", "Subtotal", "Sub-total", "TOTAL:", "Totals", "Total sales"))
    if rng.random() < 0.8:
        rows.append([label, written(rng, sum(cents.values()), style)])
    data = table(rows)
    result = import_sales(data, SalesOptions(kind=SalesKind.SUMMARY, header_row=1, columns={0: Field.ITEM, 1: Field.AMOUNT},
                                             period=(date(2026, 1, 1), date(2026, 1, 31)), today=TODAY))
    checks.same("summary file", "net", dec(sum(cents.values())), result.counts.net_sales, data.decode())
    checks.same("summary file", "items", sorted(items), sorted(l.item for l in result.lines), data.decode())


# ---------------------------------------------------------------- balance sheet

BALANCE = {"current_asset": ("Current assets", ("Cash at bank", "Accounts receivable", "Inventory")),
           "non_current_asset": ("Non-current assets", ("Equipment", "Vehicles")),
           "current_liability": ("Current liabilities", ("Accounts payable", "Credit card")),
           "non_current_liability": ("Non-current liabilities", ("Bank loan",)),
           "equity": ("Equity", ("Share capital", "Retained earnings"))}


def case_balance(rng: random.Random, checks: Checks) -> None:
    from gambit.balance.api import analyze_balance_sheet, to_dict
    from gambit.balance.model import BalanceOptions

    dates = [date(2025, 12, 31), date(2024, 12, 31)][:rng.randint(1, 2)]
    style = rng.choice(STYLES)
    size = rng.choice((10_000, 5_000_000, 800_000_000))
    v = {(k, n): [rng.randint(1, size) for _ in dates] for k, (_h, names) in BALANCE.items() for n in names}
    off = rng.random() < 0.15
    for d in range(len(dates)):   # retained earnings makes it balance (or miss by a few cents)
        side = lambda *keys: sum(x[d] for (k, _n), x in v.items() if k in keys)   # noqa: E731
        v["equity", "Retained earnings"][d] = 0
        v["equity", "Retained earnings"][d] = side("current_asset", "non_current_asset") - side("current_liability", "non_current_liability", "equity") + (rng.randint(1, 500) if off else 0)
    rows = [["Balance Sheet"] + [d.isoformat() for d in dates]]
    blank = [""] * len(dates)

    def total(label: str, *keys: str) -> None:
        rows.append([label] + [written(rng, sum(x[d] for (k, _n), x in v.items() if k in keys), style) for d in range(len(dates))])

    for key, (heading, names) in BALANCE.items():
        rows.append([heading] + blank)
        rows.extend([n] + [written(rng, c, style) for c in v[key, n]] for n in names)
        total(f"Total {heading.lower()}", key)
        if key == "non_current_asset":
            total("Total assets", "current_asset", "non_current_asset")
        if key == "non_current_liability":
            total("Total liabilities", "current_liability", "non_current_liability")
    data = table(rows)
    source = data.decode()
    out = to_dict(analyze_balance_sheet(data, BalanceOptions(unit_scale=1, currency="USD")))
    checks.same("balance", "status", "ready", out["status"], source)
    if out["status"] != "ready":
        return
    for d, day in enumerate(dates):
        got = next(x for x in out["dates"] if x["as_at"] == day.isoformat())
        s = {k: sum(x[d] for (q, _n), x in v.items() if q == k) for k in BALANCE}
        ca, cl, eq = s["current_asset"], s["current_liability"], s["equity"]
        assets, owed = ca + s["non_current_asset"], cl + s["non_current_liability"]
        checks.same("balance", "check", "not_balanced" if off else "balanced", got["balance_check"], source)
        checks.same("balance", "difference", plain(Fraction(assets - owed - eq, 100)), got["difference"], source)
        m = got["metrics"]
        for key, cents in (("total_assets", assets), ("total_liabilities", owed), ("equity", eq), ("working_capital", ca - cl),
                           ("cash_position", v["current_asset", "Cash at bank"][d])):
            checks.same("balance", key, plain(Fraction(cents, 100)), m[key]["value"], source)
        loan = s["non_current_liability"]
        for key, a, b in (("current_ratio", ca, cl), ("quick_ratio", ca - v["current_asset", "Inventory"][d], cl),
                          ("debt_to_equity", loan, eq), ("equity_ratio", eq, assets)):
            checks.same("balance", key, plain(Fraction(a, b), 6) if b > 0 else None, m[key]["value"], source)


# ---------------------------------------------------------------- cash flow

CASH = {"operating": ("Receipts from customers", "Payments to suppliers", "Other"), "investing": ("Equipment", "Other"),
        "financing": ("Loan drawdown", "Other")}


def case_cashflow(rng: random.Random, checks: Checks) -> None:
    from gambit.crm_import.cashflow import analyze_cashflow, read_cashflow

    months = rng.randint(2, 6)
    style = rng.choice(STYLES)
    v = {(s, n): [rng.randint(-900_000, 900_000) for _ in range(months)] for s, names in CASH.items() for n in names}
    if rng.random() < 0.3:   # two sections with the same amount on a line of the same name
        v["investing", "Other"] = list(v["operating", "Other"])
    moved = [sum(x[m] for x in v.values()) for m in range(months)]
    opening = [rng.randint(100_000, 9_000_000)]
    for m in range(months):
        opening.append(opening[-1] + moved[m])
    broken = rng.randrange(months) if rng.random() < 0.3 else None
    gap = rng.randint(1, 5_000) if broken is not None else 0
    closing = [opening[m + 1] + (gap if m == broken else 0) for m in range(months)]
    w = lambda xs: [written(rng, x, style) for x in xs]   # noqa: E731
    heads = [f"2025-{m + 1:02d}" for m in range(months)]
    rows = [["Statement of cash flows"] + heads, ["Opening cash"] + w(opening[:months])]
    for section, names in CASH.items():
        rows.append([f"Cash flows from {section} activities"] + [""] * months)
        rows.extend([n] + w(v[section, n]) for n in names)
        rows.append([f"Net cash from {section} activities"] + w([sum(v[section, n][m] for n in names) for m in range(months)]))
    rows.append(["Closing cash"] + w(closing))
    data = table(rows)
    source = data.decode()
    out = analyze_cashflow(read_cashflow(data))
    checks.same("cash flow", "months", heads, [m["period"] for m in out["months"]], source)
    texts = [f["text"] for f in out["flags"] if f["code"] == "does_not_add_up"]
    for m, got in enumerate(out["months"]):
        for section, names in CASH.items():
            checks.same("cash flow", section, plain(Fraction(sum(v[section, n][m] for n in names), 100)), got[section], source)
        checks.same("cash flow", "status", "difference" if m == broken else "balanced", got["status"], source)
        checks.same("cash flow", "difference", plain(Fraction(gap if m == broken else 0, 100)), got["difference"], source)
    if broken is not None:
        checks.same("cash flow", "difference in words", True, any(f"({_words(gap)} apart)" in t for t in texts), source)


def _words(cents: int) -> str:
    return f"{cents // 100:,}" if cents % 100 == 0 else f"{cents // 100:,}.{cents % 100:02d}"


# ---------------------------------------------------------------- receivables aging

def case_aging(rng: random.Random, checks: Checks) -> None:
    from gambit.crm_import.aging import analyze_aging, read_aging

    style = rng.choice(STYLES)
    if rng.random() < 0.5:   # summary with buckets
        edges = rng.choice(((30, 60, 90), (30, 60, 90, 120), (60, 120), (45, 90), (15, 30, 45)))
        lows = [1] + [e + 1 for e in edges]
        heads = ["Current"] + [f"{a}-{b}" for a, b in zip(lows, edges)] + [f"Over {edges[-1]}"]
        people = PEOPLE[:rng.randint(2, len(PEOPLE))]
        v = {p: [rng.choice((0, rng.randint(1, 900_000))) for _ in heads] for p in people}
        for x in v.values():
            x[0] += 1
        rows = [["A/R Aging Summary"], ["As of December 31, 2025"], ["Customer", *heads, "Total"]]
        rows += [[p, *(written(rng, c, style) for c in x), written(rng, sum(x), style)] for p, x in v.items()]
        rows.append(["TOTAL", *(written(rng, sum(x[i] for x in v.values()), style) for i in range(len(heads))),
                     written(rng, sum(map(sum, v.values())), style)])
        owed = sum(map(sum, v.values()))
        late = owed - sum(x[0] for x in v.values())
        straddles = any(a <= 90 < b for a, b in zip(lows, edges)) or edges[-1] < 90
        spans = [i for i, (a, b) in enumerate(zip(lows, edges), 1) if a <= 90 < b] + ([len(heads) - 1] if edges[-1] < 90 else [])
        beyond = [i for i, a in enumerate(lows, 1) if a > 90]
        unknown = straddles and any(x[i] for x in v.values() for i in spans)
        old = None if unknown else plain(Fraction(sum(x[i] for x in v.values() for i in beyond), 100))
    else:                     # detail with due dates
        as_of = date(2025, 12, 31)
        heads = []
        v = {}
        rows = [["A/R Aging Detail"], ["As of December 31, 2025"], ["Customer", "Invoice", "Due Date", "Open Balance"]]
        owed = late = beyond_90 = 0
        for n in range(rng.randint(2, 30)):
            p, cents = rng.choice(PEOPLE), rng.randint(1, 900_000)
            due = as_of - timedelta(days=rng.randint(-60, 200))
            rows.append([p, f"INV-{1000 + n}", due.isoformat(), written(rng, cents, style)])
            v.setdefault(p, []).append(cents)
            owed += cents
            late += cents if due < as_of else 0
            beyond_90 += cents if (as_of - due).days > 90 else 0
        rows.append(["TOTAL", "", "", written(rng, owed, style)])
        old = plain(Fraction(beyond_90, 100))
    data = table(rows)
    source = data.decode()
    out = analyze_aging(read_aging(data))
    checks.same("aging", "outstanding", plain(Fraction(owed, 100)), out["outstanding"], source)
    checks.same("aging", "customers", len(v), out["parties"], source)
    checks.same("aging", "past due", plain(Fraction(late, 100)), out["overdue"]["amount"], source)
    checks.same("aging", "past due share", plain(Fraction(late, owed), 6), out["overdue"]["share"], source)
    checks.same("aging", "over 90 days", old, out["over_90"], source)
    checks.same("aging", "total row", "agrees", out["total_row"]["status"], source)
    top = sorted((sum(x) for x in v.values()), reverse=True)[:5]
    checks.same("aging", "largest balances", [plain(Fraction(c, 100)) for c in top], [r["amount"] for r in out["concentration"]], source)


# ---------------------------------------------------------------- stock

def case_stock(rng: random.Random, checks: Checks) -> None:
    from gambit.crm_import.stock import analyze_stock, read_stock

    n = rng.randint(2, 30)
    places = rng.choice((2, 2, 3, 4))
    lines = [(f"SKU-{i:03d}", rng.randint(0, 3000), rng.randint(1, 10 ** (places + 3)), rng.randint(0, 800)) for i in range(n)]
    value = lambda q, c: Fraction(q * c, 10 ** places)   # noqa: E731
    rows = [["SKU", "Description", "On Hand", "Unit Cost", "Reorder Point", "Stock Value"]]
    rows += [[s, f"Part {s[-3:]}", str(q), f"{Decimal(c).scaleb(-places):.{places}f}", str(r), plain(value(q, c))] for s, q, c, r in lines]
    total = sum((value(q, c) for _s, q, c, _r in lines), Fraction(0))
    rows.append(["Total", "", str(sum(q for _s, q, _c, _r in lines)), "", "", plain(total)])
    data = table(rows)
    source = data.decode()
    out = analyze_stock(read_stock(data), TODAY)
    checks.same("stock", "value", plain(total), out["value"]["total"], source)
    checks.same("stock", "units", str(sum(q for _s, q, _c, _r in lines)), out["units_on_hand"], source)
    checks.same("stock", "at or below reorder", [s for s, q, _c, r in lines if q <= r], [b["sku"] for b in out["below_reorder"]], source)
    checks.same("stock", "false alarms", [], [f["text"] for f in out["flags"]], source)
    checks.same("stock", "unit costs", [Fraction(c, 10 ** places) for _s, _q, c, _r in lines], [Fraction(u["cost"]) for u in out["unit_costs"]], source)


# ---------------------------------------------------------------- CRM pipeline and targets

def case_pipeline(rng: random.Random, checks: Checks) -> None:
    from gambit.crm_import.pipeline import analyze_pipeline, read_pipeline

    stages = {"Proposal": "open", "Negotiation": "open", "Closed Won": "won", "Closed Lost": "lost"}
    style = rng.choice(STYLES)
    rows = [["Deal Name", "Deal Stage", "Amount", "Probability"]]
    deals = []
    for i in range(rng.randint(2, 40)):
        stage, chance = rng.choice(list(stages)), rng.randint(2, 99)
        kind = rng.random()
        cents = None if kind < 0.1 else rng.randint(1, 90) * 100_000 if kind < 0.3 else rng.randint(1, 9_000_000)
        text = "tbc" if cents is None else f"{cents // 100_000}k" if kind < 0.3 else written(rng, cents, style)
        rows.append([f"Deal {i}", stage, text, f"{chance}%"])
        deals.append((stages[stage], cents, chance))
    if rng.random() < 0.3:
        rows.append(["Total", "", written(rng, sum(c or 0 for _g, c, _p in deals), style), ""])
    data = table(rows)
    source = data.decode()
    out = analyze_pipeline(read_pipeline(data), TODAY)
    checks.same("pipeline", "deals", len(deals), out["deal_count"], source)
    for group in ("open", "won", "lost"):
        here = [c for g, c, _p in deals if g == group]
        got = out["groups"][group]
        checks.same("pipeline", group, (len(here), plain(Fraction(sum(c or 0 for c in here), 100)), here.count(None)),
                    (got["count"], got["known_amount"], got["unknown_amount"]), source)
    both = [(c, p) for g, c, p in deals if g == "open" and c is not None]
    checks.same("pipeline", "weighted", plain(Fraction(sum(c * p for c, p in both), 10_000)) if both else None, out["open_weighted"]["value"], source)
    won, lost = (sum(1 for g, _c, _p in deals if g == k) for k in ("won", "lost"))
    checks.same("pipeline", "win rate", plain(Fraction(won, won + lost), 4) if won + lost else None, out["win_rate"]["rate"], source)


def case_targets(rng: random.Random, checks: Checks) -> None:
    from gambit.crm_import.targets import analyze_targets, read_targets

    done = rng.randint(1, 4)     # quarters that have happened; the sheet always has four columns
    style = rng.choice(STYLES)
    rows = [["Rep", "Annual Target", "Q1 Act", "Q2 Act", "Q3 Act", "Q4 Act", "Comm Rate", "Comm Earned"]]
    reps = []
    for p in PEOPLE[:rng.randint(1, len(PEOPLE))]:
        target = rng.randint(1, 400) * 400_000
        actual = [rng.randint(1, target // 2) for _ in range(done)]
        rate = rng.randint(1, 15)
        earned = int(half_even(Fraction(sum(actual) * rate, 100), 0))
        rows.append([p, written(rng, target, style), *(written(rng, a, style) for a in actual), *[""] * (4 - done), f"{rate}%", written(rng, earned, style)])
        reps.append((p, target, sum(actual), rate))
    rows.append(["Total", written(rng, sum(r[1] for r in reps), style), *[""] * 6])
    data = table(rows)
    source = data.decode()
    out = analyze_targets(read_targets(data))
    checks.same("targets", "reps", [r[0] for r in reps], [r["rep"] for r in out["reps"]], source)
    for (_p, target, actual, _rate), got in zip(reps, out["reps"]):
        due = Fraction(target * done, 4)
        checks.same("targets", "target to date", plain(due / 100), got["ytd_target"], source)
        checks.same("targets", "actual", plain(Fraction(actual, 100)), got["actual_ytd"], source)
        checks.same("targets", "attainment", plain(Fraction(actual) / due, 4), got["attainment"], source)
        checks.same("targets", "false alarms", [], [f["code"] for f in got["flags"]], source)
    everyone = sum((Fraction(t * done, 4) for _p, t, _a, _r in reps), Fraction(0))
    checks.same("targets", "team attainment", plain(Fraction(sum(r[2] for r in reps)) / everyone, 4), out["team"]["attainment"], source)


# ---------------------------------------------------------------- statements and exports in the layouts owners upload

SECTIONS = (("revenue", "Income", "Total Income"), ("cogs", "Cost of Goods Sold", "Total Cost of Goods Sold"),
            ("opex", "Expenses", "Total Expenses"), ("other_income", "Other Income", "Total Other Income"),
            ("other_expense", "Other Expenses", "Total Other Expenses"))


def as_workbook(data: bytes) -> bytes:
    """The same table saved as an Excel workbook and read back by Solwise's own reader."""
    from xlsx_support import csv_rows_to_xlsx
    from gambit.spreadsheet import xlsx
    return xlsx.sheet_to_csv(csv_rows_to_xlsx(data), 0)


def case_pl_file(rng: random.Random, checks: Checks) -> None:
    """A wide statement: a column per month, headings, subtotals, printed totals, sometimes a blank cell, thousands or Excel."""
    from gambit.books.report import analyze_to_report
    from gambit.books_import.contracts import ImportOptions, ImportStatus
    from gambit.books_import.importer import import_statement
    from gambit.insights.viewmodel import _display

    months, year = rng.randint(1, 12), rng.randint(2020, 2026)
    first = rng.randint(1, 13 - months)
    span = [(year, m) for m in range(first, first + months)]
    look = rng.choice(("%b %Y", "%B %Y", "%Y-%m", "%b-%y"))
    style, scale = rng.choice(STYLES), rng.choice((1, 1, 1000))
    size = rng.choice((10_000, 1_000_000, 90_000_000))
    v = {(c, n): [0 if c not in ("revenue", "cogs", "opex") and rng.random() < 0.2 else rng.randint(1, size) for _ in span]
         for c, names in PL_LINES.items() for n in rng.sample(names, rng.randint(1, len(names)))}
    hole = (rng.choice([k for k in v if k[0] == "opex"]), rng.randrange(months)) if rng.random() < 0.2 else None
    s = {c: [sum(x[m] for (k, _n), x in v.items() if k == c) for m in range(months)] for c in PL_LINES}
    net = [a - b for a, b in zip(s["revenue"], s["revenue_adjustment"])]
    gross = [a - b for a, b in zip(net, s["cogs"])]
    operating = [a - b for a, b in zip(gross, s["opex"])]
    profit = [o + i - e - t_ for o, i, e, t_ in zip(operating, s["other_income"], s["other_expense"], s["tax"])]
    w = lambda xs: [written(rng, x, style) for x in xs]   # noqa: E731
    rows = [["Harbor Design Co"], ["Profit and Loss"], []] if rng.random() < 0.5 else []
    rows.append([rng.choice(("Account", ""))] + [date(y, m, 1).strftime(look) for y, m in span])
    totals = rng.random() < 0.7 and hole is None
    for category, heading, total in SECTIONS:
        rows.append([heading] + [""] * months)
        for (c, name), x in v.items():
            if c == category:
                cells = w(x)
                if hole and hole[0] == (c, name):
                    cells[hole[1]] = ""
                rows.append([name] + cells)
        if category == "revenue":
            rows.extend([n] + w([-a for a in x]) for (c, n), x in v.items() if c == "revenue_adjustment")
        if totals:
            rows.append([total] + w(net if category == "revenue" else s[category]))
            if category == "cogs":
                rows.append(["Gross Profit"] + w(gross))
    rows.append(["Income tax"] + w(s["tax"]))
    if totals:
        rows.append(["Net Income"] + w(profit))
    data = table(rows)
    if rng.random() < 0.3:
        data = as_workbook(data)
    source = data.decode()
    options = dict(currency="USD", unit_scale=scale, accounting_basis="accrual")
    result = import_statement(data, ImportOptions(**options))
    if not totals and [c.id for c in result.clarifications if c.blocking] == ["category:income tax"]:
        # with no total to close "Other Expenses", whether tax belongs to it is a fair question: answered as the owner would
        result = import_statement(data, ImportOptions(**options, category_overrides={"Income tax": "tax"}))
    checks.same("pl file", "read", (ImportStatus.READY, []), (result.status, [c.id for c in result.clarifications if c.blocking]), source)
    if result.canonical_csv is None:
        return
    metrics = {m["id"]: m for m in analyze_to_report(result.canonical_csv)["metrics"]}
    for i, (y, m) in enumerate(span):
        pid = f"P{date(y, m, 1).isoformat()}_{month_end(y, m).isoformat()}"
        show = lambda key: (lambda x: _display(x) if x.get("status") == "ok" else x.get("status"))(metrics.get(f"{key}.v1:{pid}") or {})   # noqa: E731, B023
        unknown = hole is not None and hole[1] == i
        for key, x, needs in (("net_revenue", net, False), ("gross_profit", gross, False), ("operating_expenses", s["opex"], True),
                              ("operating_profit", operating, True), ("net_profit", profit, True)):
            checks.same("pl file", key, "missing" if needs and unknown else usd(x[i] * scale), show(key), source)
        for key, x, needs in (("gross_margin", gross, False), ("net_margin", profit, True)):
            want = "missing" if needs and unknown else pct(Fraction(x[i], net[i])) if net[i] > 0 else "invalid"
            checks.same("pl file", key, want, show(key), source)


DATES = {"iso": "%Y-%m-%d", "us": "%m/%d/%Y", "uk": "%d/%m/%Y", "named": "%d %b %Y", "long": "%B %d, %Y", "stamp": "%Y-%m-%d 14:05:09"}


def case_sales_file(rng: random.Random, checks: Checks) -> None:
    """A sales export with unit prices, gross, discount and refund columns, any date style, sometimes from Excel."""
    from gambit.sales_import.contracts import ImportStatus, SalesOptions
    from gambit.sales_import.reader import import_sales

    look, style, after = rng.choice(list(DATES)), rng.choice(STYLES), rng.random() < 0.5
    rows = [["Order ID", "Order Date", "Customer", "Product", "Quantity", "Unit Price", "Gross Sales", "Discount", "Refund Amount", "Net Sales"]]
    truth = []
    start = date(rng.randint(2021, 2025), rng.randint(1, 12), rng.randint(1, 28))
    for n in range(rng.randint(3, 40)):
        day, qty, price = start + timedelta(days=rng.randint(0, 300)), rng.randint(1, 20), rng.randint(200, 90_000)
        gross = qty * price
        off = gross * rng.randint(5, 40) // 100 if n == 0 or rng.random() < 0.3 else 0
        back = rng.randint(100, gross - off) if n == 1 or rng.random() < 0.15 else 0
        kept = gross - off - (back if after else 0)
        who, what = rng.choice(PEOPLE), rng.choice(ITEMS)
        rows.append([f"A{n:04d}", day.strftime(DATES[look]), who, what, str(qty), *(written(rng, c, style) for c in (price, gross, off, back, kept))])
        truth.append((day, who, what, qty, gross - off, off, back))
    data = table(rows)
    if rng.random() < 0.3:
        data = as_workbook(data)
    source = data.decode()
    result = import_sales(data, SalesOptions(today=TODAY, date_order={"us": "MDY", "uk": "DMY"}.get(look)))
    checks.same("sales file", "read", (ImportStatus.READY, []), (result.status, [q.question_id for q in result.questions if q.blocking]), source)
    if result.status is not ImportStatus.READY:
        return
    sold, given = [l for l in result.lines if not l.refund], [l for l in result.lines if l.refund]
    checks.same("sales file", "net", dec(sum(x[4] - x[6] for x in truth)), result.counts.net_sales, source)
    checks.same("sales file", "refunds", dec(-sum(x[6] for x in truth)), sum((l.amount for l in given), Decimal(0)), source)
    checks.same("sales file", "discounts", dec(sum(x[5] for x in truth)), sum((l.discount for l in sold), Decimal(0)), source)
    for x, l in zip(truth, sold):
        checks.same("sales file", "line", (x[0], x[1], x[2], Decimal(x[3]), dec(x[4])), (l.sale_date, l.customer_name, l.item, l.quantity, l.amount), source)


FAMILIES = {"pl": case_pl, "pl_file": case_pl_file, "sales_file": case_sales_file, "sales": case_sales, "summary": case_sales_summary, "balance": case_balance, "cashflow": case_cashflow,
            "aging": case_aging, "stock": case_stock, "pipeline": case_pipeline, "targets": case_targets}


def run(seed: int, cases: int, families: tuple[str, ...] = tuple(FAMILIES)) -> Checks:
    """``cases`` files of every family. A crash is a wrong answer, never a skipped one. The same seed draws the same files."""
    checks = Checks()
    for name in families:
        for n in range(cases):
            try:
                FAMILIES[name](random.Random(f"{name}:{seed}:{n}"), checks)
            except Exception as error:  # noqa: BLE001 - recorded with the seed that reproduces it
                checks.same(name, "no crash", "", f"{type(error).__name__}: {error}", f"{name}:{seed}:{n}")
    return checks
