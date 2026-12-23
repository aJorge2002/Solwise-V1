"""M9.1 Retention: who is active, at risk or lapsed, who to contact first, new vs returning sales by month, and whether
new customers come back. Pure: one saved sales upload in, a view out; nothing is stored or sent.

The cut-offs follow the business's own rhythm (owner decision D2, 2026-10-12): the typical gap is the median number of
days between a customer's consecutive purchase dates, over customers who bought on 2+ days. Active: last purchase within
1.5 x the gap of the file's last date; at risk: within 3 x; lapsed: longer. With fewer than 5 repeat customers the gap
is not trusted and fixed windows are used: active within 30 days, at risk within 60, lapsed after.
Sales with no customer (walk-ins) are left out of every figure; their share of net sales is stated.
(The insights package allows no "/" operator: division goes through the Decimal context.)"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, getcontext
from statistics import median

from gambit.insights.patterns import money_text
from gambit.insights.sales_basis import basis_of
from gambit.insights.sales_lines import same_names
from gambit.sales_import.contracts import SalesKind
from gambit.sales_store.store import SavedUpload, StoredLine

MIN_REPEAT_CUSTOMERS = 5
ACTIVE_X, AT_RISK_X = Decimal("1.5"), Decimal("3")
FIXED_ACTIVE_DAYS, FIXED_AT_RISK_DAYS = 30, 60
FIXED_GAP = 20  # the gap the fixed windows correspond to (30 = 1.5 x 20, 60 = 3 x 20)
CONTACT_FIRST = 10
AT_RISK_SPEND_SHARE = Decimal("0.10")
CAME_BACK_SHARE = Decimal("0.20")
MIN_NEW_CUSTOMERS = 5
MIN_GROUP_MONTHS = 3
MAX_ROWS = 20
ZERO = Decimal("0")


@dataclass(frozen=True, slots=True)
class Fig:
    label: str
    value: str
    formula: str
    source: str


@dataclass(frozen=True, slots=True)
class Finding:
    area_key: str
    area_title: str
    text: str
    formula: str
    source: str


@dataclass(frozen=True, slots=True)
class Customer:
    name: str
    status: str  # "active" | "at_risk" | "lapsed" for repeat customers; "one_visit" for a single purchase day;
                 # "no_purchase" when the file only holds this customer's refunds (they are in no count of customers)
    first: date
    last: date
    days_since: int
    visits: int
    spend: Decimal
    rows: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Month:
    month: str
    new: Decimal
    returning: Decimal


@dataclass(frozen=True, slots=True)
class Group:
    month: str
    size: int
    came_back: tuple[str, ...]  # share who bought again in each later month, in order


@dataclass(frozen=True, slots=True)
class RetentionView:
    reason: str | None  # why there is no retention analysis, or None
    as_of: date | None = None
    typical_gap: int | None = None
    rhythm: str | None = None  # "own" | "fixed"
    rhythm_note: str = ""
    active_days: int | None = None
    at_risk_days: int | None = None
    walk_in_share: Fig | None = None
    figures: tuple[Fig, ...] = ()
    findings: tuple[Finding, ...] = ()
    customers: tuple[Customer, ...] = ()
    contact_first: tuple[Customer, ...] = ()
    by_month: tuple[Month, ...] = ()
    groups: tuple[Group, ...] = ()
    groups_note: str = ""
    months: tuple[str, ...] = ()


def _div(a: Decimal, b: Decimal) -> Decimal:
    return getcontext().divide(a, b)


def _pct1(fraction: Decimal) -> str:
    return f"{(fraction * 100).quantize(Decimal('0.1')) + 0}%"


def _rows_text(rows: Sequence[int]) -> str:
    rows = sorted(rows)
    shown = ", ".join(str(r) for r in rows[:MAX_ROWS])
    more = f" and {len(rows) - MAX_ROWS} more" if len(rows) > MAX_ROWS else ""
    return f"Sales file rows {shown}{more} ({len(rows)} row{'s' if len(rows) != 1 else ''})"


def _name(l: StoredLine) -> str | None:
    if l.customer_name:
        return l.customer_name
    return f"Customer {l.customer_code:04d}" if l.customer_code is not None else None


def _month(d: date) -> str:
    return d.strftime("%Y-%m")


def build_retention(upload: SavedUpload | None, lines: Sequence[StoredLine]) -> RetentionView:
    if upload is None:
        return RetentionView("Retention needs a sales file with one row per sale, including dates and customer names.")
    if upload.kind is SalesKind.SUMMARY:
        return RetentionView("This is a summary report (one row per period), so it cannot show who came back. A detail "
                             "export (one row per sale, with customer names) can.")
    lines = same_names(lines)
    dated = [l for l in lines if l.sale_date is not None]
    named = [l for l in dated if _name(l) is not None]
    if not named:
        return RetentionView("This file has no customer names or codes, so it cannot show who came back. Export "
                             "sales with the customer column included.")
    as_of = max(l.sale_date for l in dated)
    start = min(l.sale_date for l in dated)

    net = sum((l.amount for l in lines), ZERO)
    noun = basis_of(upload).sales_noun   # "net sales", or what the amount column really holds
    walk_ins = [l for l in lines if _name(l) is None]
    walk_in_share = None
    if net > 0:
        walk_in_share = Fig("Sales with no customer named (left out below)",
                            _pct1(_div(sum((l.amount for l in walk_ins), ZERO), net)),
                            f"{noun} on rows with no customer / {noun}", _rows_text([l.source_row for l in walk_ins]))

    by_customer: dict[str, list[StoredLine]] = defaultdict(list)
    for l in named:
        by_customer[l.customer_name or _name(l)].append(l)
    visit_dates = {name: sorted({l.sale_date for l in rows if not l.refund}) for name, rows in by_customer.items()}

    gaps = [(b - a).days for days in visit_dates.values() if len(days) > 1 for a, b in zip(days, days[1:])]
    repeaters = sum(1 for days in visit_dates.values() if len(days) > 1)
    if repeaters >= MIN_REPEAT_CUSTOMERS:
        gap = max(1, round(median(gaps)))
        rhythm = "own"
        active_days = int(ACTIVE_X * gap)  # floor: a customer is active up to and including this many days
        at_risk_days = int(AT_RISK_X * gap)
        note = (f"Your customers typically come back every {gap} day{'s' if gap != 1 else ''} (the middle value of the "
                f"days between {repeaters} repeat customers' visits), so active means bought in the last {active_days} "
                f"days and at risk means {active_days + 1} to {at_risk_days} days.")
    else:
        gap, rhythm, active_days, at_risk_days = FIXED_GAP, "fixed", FIXED_ACTIVE_DAYS, FIXED_AT_RISK_DAYS
        note = (f"With fewer than {MIN_REPEAT_CUSTOMERS} repeat customers your own visit rhythm cannot be trusted yet, "
                f"so fixed windows are used: active means bought in the last {active_days} days, at risk means "
                f"{active_days + 1} to {at_risk_days} days.")

    customers = []
    for name, rows in by_customer.items():
        days = visit_dates[name] or sorted({l.sale_date for l in rows})
        since = (as_of - days[-1]).days
        if len(visit_dates[name]) < 2:
            status = "one_visit" if visit_dates[name] else "no_purchase"  # never had a habit to lose: counted in "do new customers come back", not lapsed
        else:
            status = "active" if since <= active_days else "at_risk" if since <= at_risk_days else "lapsed"
        customers.append(Customer(name, status, days[0], days[-1], since, len(visit_dates[name]),
                                  sum((l.amount for l in rows), ZERO), tuple(l.source_row for l in rows)))
    customers.sort(key=lambda c: (-c.spend, c.name))
    slipping = [c for c in customers if c.status in ("at_risk", "lapsed")]
    contact = tuple(slipping[:CONTACT_FIRST])

    counts = {s: [c for c in customers if c.status == s] for s in ("active", "at_risk", "lapsed", "one_visit")}
    bought = sum(1 for c in customers if c.status != "no_purchase")
    figures = []
    for status, label in (("active", "Active customers"), ("at_risk", "At risk"), ("lapsed", "Lapsed"),
                          ("one_visit", "Bought once")):
        group = counts[status]
        figures.append(Fig(label, f"{len(group)} of {bought}",
                           "customers who bought on one day only" if status == "one_visit" else
                           f"repeat customers whose last purchase was {_window(status, active_days, at_risk_days)} "
                           f"before {as_of.isoformat()}", _rows_text([r for c in group for r in c.rows])))

    findings: list[Finding] = []
    slipping_spend = sum((c.spend for c in slipping), ZERO)
    if net > 0 and slipping and _div(slipping_spend, net) > AT_RISK_SPEND_SHARE:
        share = _div(slipping_spend, net)
        findings.append(Finding("customer_retention", "Customer Retention",
                                f"{len(slipping)} customer{'s' if len(slipping) != 1 else ''} who spent "
                                f"{money_text(slipping_spend)} in this file ({_pct1(share)} of {noun}) are at risk "
                                f"or have lapsed.", f"spend of at-risk and lapsed customers / {noun}",
                                _rows_text([r for c in slipping for r in c.rows])))

    # new customers: first seen more than one typical gap after the file starts (earlier ones may be old regulars),
    # and long enough ago (2 gaps) to have had the chance to come back
    window = 2 * gap
    new = [c for c in customers if c.visits and (c.first - start).days > gap and (as_of - c.first).days >= window]
    if len(new) >= MIN_NEW_CUSTOMERS:
        back = [c for c in new if any(0 < (d - c.first).days <= window for d in visit_dates[c.name])]
        share = _div(Decimal(len(back)), Decimal(len(new)))
        if share < CAME_BACK_SHARE:
            findings.append(Finding("customer_retention", "Customer Retention",
                                    f"Most new customers did not come back: {len(back)} of {len(new)} ({_pct1(share)}) "
                                    f"bought again within {window} days of their first purchase.",
                                    f"new customers with another purchase within {window} days / new customers "
                                    f"(first seen more than {gap} days after the file starts)",
                                    _rows_text([r for c in new for r in c.rows])))

    months_all = sorted({_month(l.sale_date) for l in named})
    first_month = {c.name: _month(c.first) for c in customers}
    totals: dict[str, list[Decimal]] = {m: [ZERO, ZERO] for m in months_all}
    for name, rows in by_customer.items():
        for l in rows:
            m = _month(l.sale_date)
            totals[m][0 if m == first_month[name] else 1] += l.amount
    by_month = tuple(Month(m, new_amount, returning) for m, (new_amount, returning) in totals.items())

    groups: tuple[Group, ...] = ()
    groups_note = ""
    if len(months_all) < MIN_GROUP_MONTHS:
        groups_note = f"Monthly groups need at least {MIN_GROUP_MONTHS} months of sales; this file has {len(months_all)}."
    else:
        bought_in = {name: {_month(d) for d in days} for name, days in visit_dates.items()}
        built = []
        for m in months_all:
            members = [c.name for c in customers if c.visits and first_month[c.name] == m]
            if not members:
                continue
            later = [x for x in months_all if x > m]
            built.append(Group(m, len(members), tuple(
                _pct1(_div(Decimal(sum(1 for n in members if x in bought_in[n])), Decimal(len(members)))) for x in later)))
        groups = tuple(built)

    return RetentionView(None, as_of, gap, rhythm, note, active_days, at_risk_days, walk_in_share, tuple(figures),
                         tuple(findings), tuple(customers), contact, by_month, groups, groups_note, tuple(months_all))


def _window(status: str, active_days: int, at_risk_days: int) -> str:
    if status == "active":
        return f"within {active_days} days"
    if status == "at_risk":
        return f"{active_days + 1} to {at_risk_days} days"
    return f"more than {at_risk_days} days"
