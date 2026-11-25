"""The six areas behind the dashboard (M8): what a saved P&L report and a saved sales upload can say in each of the owner's six areas,
what they cannot, and which file would answer the rest. Pure: nothing is stored, nothing is sent anywhere.

Every figure comes from a number the engine or the sales overview already calculated, except two small ones (owner
decision D4, 2026-10-12): marketing spend as a share of net revenue, and average price per item where quantities were
read. Each carries its formula and its source. Missing data is said in words, never shown as zero.
(The insights package allows no "/" operator: division goes through the Decimal context.)"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, getcontext

from gambit.insights.patterns import _Index, currency_context, money_text, notable_patterns, percent_text, report_currency
from gambit.insights.pricing import build_pricing
from gambit.insights.retention import build_retention
from gambit.insights.glossary import terms_in
from gambit.insights.viewmodel import pattern_parts
from gambit.insights.sales_overview import Figure, Ranked, build_overview
from gambit.sales_import.contracts import SalesKind
from gambit.sales_store.store import SavedUpload, StoredLine

AREA_ORDER = ("customer_retention", "revenue", "marketing", "operational_efficiency", "demand_forecasting", "pricing")
TITLES = {
    "customer_retention": "Customer Retention", "revenue": "Revenue", "marketing": "Marketing",
    "operational_efficiency": "Operational Efficiency", "demand_forecasting": "Demand Forecasting", "pricing": "Pricing",
}
# Which kinds of file can say something in each area.
SOURCES = {
    "customer_retention": {"sales"}, "revenue": {"pl", "sales"}, "marketing": {"pl"},
    "operational_efficiency": {"pl"}, "demand_forecasting": {"sales"}, "pricing": {"pl", "sales"},
}
UNLOCK = {
    "pl": "Upload a profit and loss statement (CSV or Excel).",
    "sales": "Upload a sales export with one row per sale, including dates and customer names (CSV or Excel).",
}
LATER = {
    "revenue": "Why sales changed (price, volume or mix) is on the full pricing analysis.",
    "marketing": "Whether marketing pays for itself needs dated campaigns or a sales channel column; not in the beta.",
    "operational_efficiency": "Cost per order needs a profit and loss and a sales file covering the same months.",
}
PATTERN_AREAS = {
    "net_loss": "operational_efficiency", "revenue_decline": "revenue", "margin_compression": "pricing",
    "expenses_outpace_revenue": "operational_efficiency", "expense_group_increase": "operational_efficiency",
}
FORMULAS = {
    "net_revenue": "total revenue - refunds, returns and discounts",
    "gross_margin": "gross profit / net revenue",
    "operating_margin": "operating profit / net revenue",
    "net_margin": "net profit / net revenue",
    "revenue_percentage_change": "(net revenue this period - net revenue the period before) / net revenue the period before",
}
MARKETING_WORDS = ("marketing", "advertis", "promotion", "ads")
TOP_CUSTOMER_SHARE = Decimal("0.20")  # D2: one customer over 20% of net sales
TOP_ITEM_SHARE = Decimal("0.40")  # D2: one item over 40% of net sales
REPEAT_SHARE = Decimal("0.20")  # D2: repeat customers under 20%
MIN_CUSTOMERS = 5  # fewer named customers than this says too little about repeat buying
FORECAST_MONTHS = 12
MAX_FINDINGS = 3
ZERO = Decimal("0")


@dataclass(frozen=True, slots=True)
class AreaFigure:
    label: str
    value: str
    formula: str
    source: str
    kind: str  # "pl" or "sales"


@dataclass(frozen=True, slots=True)
class Finding:
    area_key: str
    area_title: str
    text: str
    formula: str
    source: str
    impact: str | None = None  # V1 2A: P&L pattern findings carry the report's impact and next action
    next_action: str | None = None
    amount: Decimal | None = None  # the engine's own money figure the finding rests on; used only to rank findings


@dataclass(frozen=True, slots=True)
class Area:
    key: str
    title: str
    status: str  # "ready" | "partly" | "needs_file"
    figures: tuple[AreaFigure, ...]
    cannot: tuple[str, ...]
    unlock: str | None


@dataclass(frozen=True, slots=True)
class AreasView:
    findings: tuple[Finding, ...]
    areas: tuple[Area, ...]
    next_upload: str | None
    has_pl: bool
    has_sales: bool
    glossary: tuple[dict[str, str], ...] = ()  # V1 2A: fixed explanations of the words the page uses
    all_findings: tuple[Finding, ...] = ()  # every finding, ranked; findings is the top few


def _div(a: Decimal, b: Decimal) -> Decimal:
    return getcontext().divide(a, b)


def _impact_amount(report: dict[str, object], impact: object) -> Decimal | None:
    """The size, as a positive amount, of the engine money figure behind a finding's impact line; None when it holds none."""
    metric_id = impact.get("metric_id") if isinstance(impact, dict) else None
    if not metric_id:
        return None
    held = next((m for m in report["metrics"] if m["id"] == metric_id), None)  # type: ignore[union-attr, index]
    if held is None or held["status"] != "ok" or held["value_kind"] != "money":
        return None
    return abs(Decimal(str(held["value"])))


def _rank(findings: list[Finding]) -> list[Finding]:
    """Findings with a measured amount first, largest first; the rest keep their order (the sort is stable)."""
    return sorted(findings, key=lambda f: (f.amount is None, -(f.amount or Decimal(0))))


def _pct1(fraction: Decimal) -> str:
    return f"{(fraction * 100).quantize(Decimal('0.1'))}%"


def _rows_text(rows: Sequence[int], total: int) -> str:
    shown = ", ".join(str(r) for r in rows)
    more = f" and {total - len(rows)} more" if total > len(rows) else ""
    return f"Sales file rows {shown}{more} ({total} row{'s' if total != 1 else ''})"


def _refs_text(refs: Sequence[str], owner_refs: dict[str, str] | None = None) -> str:
    lines = sorted({r.split(":", 1)[1] for r in refs if r.startswith("line:")})
    if owner_refs is not None and lines:  # V1 2A: the owner's own cells, not the engine's line numbers
        return "Your profit and loss file: " + "; ".join(dict.fromkeys(owner_refs.get(l, l) for l in lines))
    return "Profit and loss report" + (f", lines {', '.join(lines)}" if lines else "")


# --------------------------------------------------------------------------- P&L


class _PL:
    def __init__(self, report: dict[str, object], owner_refs: dict[str, str] | None = None) -> None:
        self.owner_refs = owner_refs
        self.idx = _Index(report) if report.get("metrics") and report.get("result_status") != "blocked" else None
        periods = self.idx.periods if self.idx else []
        self.latest = periods[-1] if periods else None
        self.previous = periods[-2] if len(periods) > 1 else None
        if self.latest and self.previous:
            comparable = self.idx.metrics.get(
                f"period_comparability.v1:{self.previous['period_id']}:{self.latest['period_id']}", {})
            if comparable.get("value") is not True:
                self.previous = None
        self.figures: dict[str, list[AreaFigure]] = defaultdict(list)
        self.cannot: dict[str, list[str]] = defaultdict(list)
        if self.latest:
            self._revenue()
            self._efficiency()
            self._marketing()
            self._pricing()

    def ok(self, formula: str, period: dict | None, **kw):
        return self.idx.ok(formula, period["period_id"], **kw) if period else None

    def add(self, area: str, label: str, value: str, formula: str, refs: Sequence[str]) -> None:
        self.figures[area].append(AreaFigure(label, value, formula, _refs_text(refs, self.owner_refs), "pl"))

    def _revenue(self) -> None:
        latest = self.latest
        if (m := self.ok("net_revenue", latest)) is not None:
            self.add("revenue", f"Net revenue ({latest['label']})", money_text(Decimal(str(m["value"]))),
                     FORMULAS["net_revenue"], m["evidence_refs"])
        if self.previous and (m := self.ok("revenue_percentage_change", latest,
                                            cmp=self.previous["period_id"])) is not None:
            change = Decimal(str(m["value"]))
            word = "Up" if change >= 0 else "Down"
            self.add("revenue", f"Change from {self.previous['label']}", f"{word} {percent_text(abs(change))}",
                     FORMULAS["revenue_percentage_change"], m["evidence_refs"])

    def _efficiency(self) -> None:
        for formula, name in (("gross_margin", "Gross margin"), ("operating_margin", "Operating margin"),
                              ("net_margin", "Net margin")):
            if (m := self.ok(formula, self.latest)) is not None:
                self.add("operational_efficiency", f"{name} ({self.latest['label']})",
                         percent_text(Decimal(str(m["value"]))), FORMULAS[formula], m["evidence_refs"])

    def _marketing(self) -> None:
        period = self.latest["period_id"]
        groups = [(key, label) for key, label in self.idx.group_keys(period)
                  if key.startswith("opex:") and any(w in key for w in MARKETING_WORDS)]
        found = [m for key, _ in groups if (m := self.ok("expense_category_total", self.latest, subject_key=key))]
        if not found:
            self.cannot["marketing"].append("Your profit and loss has no marketing or advertising line, so Solwise "
                                            "cannot say what you spend on it. If you do spend on marketing, give it its "
                                            "own line (for example \"Marketing\" or \"Advertising\").")
            return
        total = sum((Decimal(str(m["value"])) for m in found), ZERO)
        refs = [r for m in found for r in m["evidence_refs"]]
        self.add("marketing", f"Marketing spend ({self.latest['label']})", money_text(total),
                 "sum of the marketing and advertising expense lines", refs)
        revenue = self.ok("net_revenue", self.latest)
        if revenue is not None and Decimal(str(revenue["value"])) > 0:
            share = _div(total, Decimal(str(revenue["value"])))
            self.add("marketing", "Marketing spend as a share of net revenue", percent_text(share),
                     "marketing spend / net revenue", refs + list(revenue["evidence_refs"]))

    def _pricing(self) -> None:
        now = self.ok("gross_margin", self.latest)
        before = self.ok("gross_margin", self.previous) if self.previous else None
        if now is not None and before is not None:
            self.add("pricing", "Gross margin, previous period then latest",
                     f"{percent_text(Decimal(str(before['value'])))} then {percent_text(Decimal(str(now['value'])))}",
                     f"gross profit / net revenue, in {self.previous['label']} and then in {self.latest['label']}",
                     list(before["evidence_refs"]) + list(now["evidence_refs"]))
        elif now is not None:
            self.add("pricing", f"Gross margin ({self.latest['label']})", percent_text(Decimal(str(now["value"]))),
                     FORMULAS["gross_margin"], now["evidence_refs"])


# --------------------------------------------------------------------------- sales


def _customer(l: StoredLine) -> str | None:
    if l.customer_name:
        return l.customer_name
    return f"Customer {l.customer_code:04d}" if l.customer_code is not None else None


class _Sales:
    def __init__(self, upload: SavedUpload, lines: Sequence[StoredLine]) -> None:
        self.upload, self.lines = upload, lines
        self.overview = build_overview(upload, lines)
        self.figures: dict[str, list[AreaFigure]] = defaultdict(list)
        self.cannot: dict[str, list[str]] = defaultdict(list)
        self.findings: list[Finding] = []
        totals = {f.figure_id: f for f in self.overview.totals}
        self.net = totals["net_sales"].value if lines else ZERO
        self.noun = self.overview.basis.sales_noun   # "net sales", or what the amount column really holds
        if not lines:
            return
        self._revenue(totals["net_sales"])
        self._retention()
        self._demand()
        self._pricing(totals.get("discounts"))

    def add(self, area: str, label: str, value: str, formula: str, rows: Sequence[int], total: int) -> None:
        self.figures[area].append(AreaFigure(label, value, formula, _rows_text(rows, total), "sales"))

    def find(self, area: str, text: str, formula: str, rows: Sequence[int], total: int) -> None:
        self.findings.append(Finding(area, TITLES[area], text, formula, _rows_text(rows, total)))

    def _share(self, ranked: Ranked) -> Decimal | None:
        return _div(ranked.amount, self.net) if self.net > 0 else None

    def _revenue(self, net: Figure) -> None:
        self.add("revenue", f"{net.label} in this file", money_text(net.value), net.formula, net.source_rows, net.rows_total)
        items = self.overview.top_items
        if items:
            top = items[0]
            share = self._share(top)
            value = money_text(top.amount) + (f" ({_pct1(share)} of {self.noun})" if share is not None else "")
            self.add("revenue", f"Top item: {top.label}", value, "sum of amount on this item's rows", top.source_rows,
                     top.rows_total)
            if share is not None and len(items) > 1 and share > TOP_ITEM_SHARE:
                self.find("revenue", f"{top.label} makes up {_pct1(share)} of {self.noun}, so a lot rides on one item.",
                          f"this item's sales / {self.noun}", top.source_rows, top.rows_total)

    def _retention(self) -> None:
        customers = self.overview.top_customers
        if customers:
            top = customers[0]
            share = self._share(top)
            if share is not None:
                self.add("customer_retention", f"Biggest customer: {top.label}", f"{_pct1(share)} of {self.noun}",
                         f"this customer's sales / {self.noun}", top.source_rows, top.rows_total)
                if len(customers) > 1 and share > TOP_CUSTOMER_SHARE:
                    self.find("customer_retention", f"{top.label} accounts for {_pct1(share)} of {self.noun}. Losing "
                              "one customer would show quickly.", f"this customer's sales / {self.noun}",
                              top.source_rows, top.rows_total)
        repeat = self.overview.repeat_customers
        named = {name for l in self.lines if (name := _customer(l)) is not None}
        if repeat is not None and named:
            share = _div(Decimal(repeat.value), Decimal(len(named)))
            self.add("customer_retention", "Repeat customers", f"{repeat.value} of {len(named)} ({_pct1(share)})",
                     repeat.formula + ", out of all named customers", repeat.source_rows, repeat.rows_total)
            if len(named) >= MIN_CUSTOMERS and share < REPEAT_SHARE:
                self.find("customer_retention", f"Only {_pct1(share)} of your customers came back to buy on another day "
                          f"({repeat.value} of {len(named)}).", repeat.formula, repeat.source_rows, repeat.rows_total)
        if (none := self.overview.no_customer_share) is not None and named:
            self.add("customer_retention", "Sales with no customer named", f"{none.value}%", none.formula,
                     none.source_rows, none.rows_total)
        self.cannot["customer_retention"].extend(self.overview.cannot_support)

    def _demand(self) -> None:
        if self.upload.kind is SalesKind.SUMMARY:
            self.cannot["demand_forecasting"].extend(self.overview.cannot_support)
            return
        months = [m for m in self.overview.by_month if len(m.label) == 7]  # "YYYY-MM": sales with a date
        if not months:
            self.cannot["demand_forecasting"].append("The sales in this file have no dates, so monthly demand cannot "
                                                     "be shown.")
            return
        rows = tuple(r for m in months for r in m.source_rows)[:20]
        total = sum(m.rows_total for m in months)
        self.add("demand_forecasting", "Months of sales held", f"{len(months)} month{'s' if len(months) != 1 else ''}",
                 "distinct calendar months with a dated sale", rows, total)
        last = months[-1]
        self.add("demand_forecasting", f"Sales in {last.label}", money_text(last.amount),
                 "sum of amount on this month's rows", last.source_rows, last.rows_total)
        if len(months) < FORECAST_MONTHS:
            self.cannot["demand_forecasting"].append(
                f"A forecast needs at least {FORECAST_MONTHS} months of sales; this file has {len(months)} "
                f"month{'s' if len(months) != 1 else ''}. Upload a longer export to see one.")
        else:
            self.cannot["demand_forecasting"].append("The forecast itself comes in a later update; the monthly "
                                                     "baseline it needs is here.")

    def _pricing(self, discounts: Figure | None) -> None:
        if discounts is not None:
            self.add("pricing", "Discounts given", money_text(discounts.value), discounts.formula,
                     discounts.source_rows, discounts.rows_total)
        groups: dict[str, list[StoredLine]] = defaultdict(list)
        for l in self.lines:
            if l.item and not l.refund:
                groups[l.item].append(l)
        ranked = sorted(groups.items(), key=lambda kv: (-sum((l.amount for l in kv[1]), ZERO), kv[0]))
        for item, rows in ranked[:3]:
            if any(l.quantity is None or l.quantity <= 0 for l in rows):
                continue  # never guessed: every row needs a quantity
            amount = sum((l.amount for l in rows), ZERO)
            qty = sum((l.quantity for l in rows), ZERO)
            source = [l.source_row for l in rows]
            self.add("pricing", f"Average price: {item}", money_text(_div(amount, qty)),
                     "sum of amount / sum of quantity, on this item's rows", source[:20], len(source))


# --------------------------------------------------------------------------- the page


def build_areas(report: dict[str, object] | None, report_id: str | None, upload: SavedUpload | None,
                lines: Sequence[StoredLine], sales_currency: str = "USD",
                owner_refs: dict[str, str] | None = None) -> AreasView:
    with currency_context(report_currency(report)):  # each file's figures in its own currency, never converted
        pl = _PL(report, owner_refs) if report is not None else None
    with currency_context(sales_currency):
        sales = _Sales(upload, lines) if upload is not None else None
    held = {k for k, v in (("pl", pl), ("sales", sales)) if v is not None}
    areas = []
    for key in AREA_ORDER:
        figures = (pl.figures.get(key, []) if pl else []) + (sales.figures.get(key, []) if sales else [])
        produced = {f.kind for f in figures}
        status = "needs_file" if not produced else "ready" if produced >= SOURCES[key] else "partly"
        cannot = (pl.cannot.get(key, []) if pl else []) + (sales.cannot.get(key, []) if sales else [])
        if key in LATER:
            cannot.append(LATER[key])
        missing = [kind for kind in ("pl", "sales") if kind in SOURCES[key] and kind not in held]
        unlock = " ".join(UNLOCK[k] for k in missing) or None
        areas.append(Area(key, TITLES[key], status, tuple(figures), tuple(dict.fromkeys(cannot)), unlock))

    findings: list[Finding] = []
    if pl is not None and pl.idx is not None:
        for pattern in notable_patterns(report):
            area = PATTERN_AREAS.get(pattern.rule, "operational_efficiency")
            refs = [r for mid in pattern.metric_ids for r in pl.idx.metrics.get(mid, {}).get("evidence_refs", [])]
            parts = pattern_parts(report, pattern)
            findings.append(Finding(area, TITLES[area], pattern.text, pattern.rule_text, _refs_text(refs, owner_refs),
                                    parts["impact"]["text"], parts["next_action"],
                                    _impact_amount(report, parts["impact"])))
    if sales is not None:
        with currency_context(sales_currency):
            findings.extend(Finding(f.area_key, f.area_title, f.text, f.formula, f.source)
                            for f in build_retention(upload, lines).findings)  # M9.1
            findings.extend(Finding(f.area_key, f.area_title, f.text, f.formula, f.source)
                            for f in build_pricing(upload, lines).findings)  # M9.2
        findings.extend(sales.findings)

    if not held:
        next_upload = "Start with a profit and loss statement and a sales export: together they cover all six areas."
    elif "sales" not in held:
        next_upload = ("A sales export (one row per sale, with dates and customer names) would add Customer Retention "
                       "and Demand Forecasting, and more for Revenue and Pricing.")
    elif "pl" not in held:
        next_upload = "A profit and loss statement would add Marketing and Operational Efficiency, and margins for Pricing."
    else:
        next_upload = None
    findings = _rank(findings)
    shown = findings[:MAX_FINDINGS]
    texts: list[object] = [next_upload]
    for f in shown:
        texts += [f.text, f.formula, f.source, f.impact, f.next_action]
    for a in areas:
        texts += [a.title, a.unlock, *a.cannot] + [x for fig in a.figures for x in (fig.label, fig.formula)]
    return AreasView(tuple(shown), tuple(areas), next_upload, "pl" in held, "sales" in held, tuple(terms_in(texts)),
                     all_findings=tuple(findings))
