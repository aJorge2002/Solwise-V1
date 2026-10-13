"""The public Apple example: five short questions that reveal Apple's reported FY2024 and FY2025
figures one step at a time (``/demo/apple?step=&guess=``), plus the summary and dashboard data.

Every number comes from ``gambit.finance.apple_example`` (the verified 10-K fixture); this module
only words and arranges it. Pure: no I/O. A guess is only ever compared with the answer to pick a
friendly line of feedback; a wrong guess never blocks the next step.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from gambit.finance import apple_example as apple

SHOW = "show"
LAST = 5


@dataclass(frozen=True)
class Option:
    key: str
    label: str


@dataclass
class Stage:
    number: int
    key: str
    nav: str  # short name for the progress indicator
    question: str
    options: tuple[Option, ...]
    correct: frozenset[str]  # empty when there is no right answer (step 1 asks what you want to know)
    headline: str
    why: str
    visual: dict[str, Any] = field(default_factory=dict)
    reported: list[dict[str, Any]] = field(default_factory=list)   # rows: label, values, citation
    calculations: list[dict[str, str]] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)  # interpretations, labelled "Worth checking"
    quotes: list[dict[str, Any]] = field(default_factory=list)
    feedback: dict[str, str] = field(default_factory=dict)


def _row(label: str, table: str, key: str) -> dict[str, Any]:
    c = apple.change(table, key)
    return {"label": label, "before": apple.millions(c.before), "after": apple.millions(c.after), "cite": apple.table_cite(table)}


def _quote(name: str, who: str = "Apple's explanation") -> dict[str, Any]:
    text, citation = apple.quote(name)
    return {"text": text, "cite": citation, "who": who}


def _growth(label: str, c: apple.Change, printed: int | None = None) -> dict[str, str]:
    result = apple.signed_pct(c.pct) + (f" (Apple rounds this to {printed}%)" if printed is not None else "")
    return {"label": label, "formula": f"({c.after:,} − {c.before:,}) ÷ {c.before:,}", "result": result}


def _pct_of_max(value: int, top: int) -> str:
    return f"{Decimal(value) * 100 / Decimal(top):.1f}"


def stages() -> list[Stage]:
    data = apple.load()
    years = data["years"]
    total, products, services = (apple.change("income", k) for k in ("total", "products", "services"))
    share_products = apple.share(products.after, total.after)
    share_services = apple.share(services.after, total.after)
    ranked = apple.ranked_changes("categories")
    top = max(abs(c.pct_exact) for c in ranked)
    biggest = ranked[0]
    shrank = [c for c in ranked if c.diff < 0]
    profit = apple.change("income", "net_income")
    printed = {"total": data["tables"]["categories"]["total"]["printed_change_pct"],
               "services": data["tables"]["categories"]["rows"]["services"]["printed_change_pct"]}

    focus = Stage(
        1, "focus", "Focus",
        "What would you like to find out about Apple?",
        (Option("growth", "Did it grow?"), Option("mix", "Where does its money come from?"), Option("change", "What changed most?")),
        frozenset(),
        "We'll compare Apple's last two fiscal years.",
        "Both years are 52 weeks long, so the comparison is fair. Every number comes from Apple's annual reports.",
        visual={"kind": "years", "years": [
            {"name": "FY2024", "ended": years["FY2024"]["ended_label"], "weeks": years["FY2024"]["weeks"]},
            {"name": "FY2025", "ended": years["FY2025"]["ended_label"], "weeks": years["FY2025"]["weeks"]}]},
        quotes=[_quote("weeks", "Apple's annual report")],
        caveats=["Apple's fiscal year ends on the last Saturday of September, so FY2025 is not the calendar year 2025.",
                 "Amounts are in US dollars. Apple reports them in millions; Solwise rounds them to billions for reading and shows the exact figure here."],
        feedback={"growth": "Good place to start: that's the very next question.",
                  "mix": "We'll get there in step 3. Growth comes first.",
                  "change": "That's step 4. Two quick questions first.",
                  SHOW: ""},
    )

    growth = Stage(
        2, "growth", "Growth",
        "Did Apple's revenue grow from FY2024 to FY2025?",
        (Option("yes", "Yes"), Option("no", "No")),
        frozenset({"yes"}),
        f"Yes. Revenue grew {total.pct}%, to {apple.billions(total.after)}.",
        f"Revenue is the money customers paid Apple. It rose by {apple.billions(total.diff)} in one year.",
        visual={"kind": "bars", "caption": "Total net sales", "cite": apple.table_cite("income"), "rows": [
            {"label": "FY2024", "value": apple.billions(total.before), "width": _pct_of_max(total.before, total.after)},
            {"label": "FY2025", "value": apple.billions(total.after), "width": "100.0", "key": True}]},
        reported=[_row("Total net sales", "income", "total")],
        calculations=[{"label": "Change", "formula": f"{total.after:,} − {total.before:,}", "result": apple.millions(total.diff)},
                      {"label": "Growth rate", "formula": f"{total.diff:,} ÷ {total.before:,}",
                       "result": f"{total.pct}% (Apple's own table rounds this to {printed['total']}%)"}],
        caveats=["\"Net sales\" is Apple's term for revenue.",
                 "The figures are not adjusted for inflation or currency changes."],
    )

    mix = Stage(
        3, "mix", "Sources",
        "Which brings Apple more revenue: products or services?",
        (Option("products", "Products"), Option("services", "Services")),
        frozenset({"products"}),
        f"Products. They brought in {share_products}% of revenue in FY2025.",
        f"But services grew much faster: {services.pct}% against {products.pct}%. "
        f"A big share and fast growth are different things.",
        visual={"kind": "stacked", "caption": "Share of total net sales", "cite": apple.table_cite("income"), "rows": [
            {"label": "FY2024", "products": str(apple.share(products.before, total.before)), "services": str(apple.share(services.before, total.before))},
            {"label": "FY2025", "products": str(share_products), "services": str(share_services), "key": True}],
            "note": f"Services added {apple.billions(services.diff)} in FY2025, more than the {apple.billions(products.diff)} products added."},
        reported=[_row("Products net sales", "income", "products"), _row("Services net sales", "income", "services")],
        calculations=[{"label": "Products' share, FY2025", "formula": f"{products.after:,} ÷ {total.after:,}", "result": f"{share_products}%"},
                      _growth("Products growth", products),
                      _growth("Services growth", services, printed["services"])],
        quotes=[_quote("services_footnote", "Apple's annual report")],
        caveats=["Some services come bundled with devices, so the line between the two categories is Apple's accounting choice."],
    )

    change = Stage(
        4, "change", "Change",
        "Which part of Apple's sales changed the most?",
        tuple(Option(key, row["label"]) for key, row in data["tables"]["categories"]["rows"].items()),
        frozenset({biggest.key}),
        f"{biggest.label}, up {biggest.pct}%. " + (f"{shrank[0].label} was the only part that shrank." if len(shrank) == 1 else ""),
        "Apple says services grew on advertising, the App Store and cloud services. That is Apple's explanation; the numbers alone don't prove why.",
        visual={"kind": "diverging", "caption": "Change in net sales, FY2025 vs FY2024", "cite": apple.table_cite("categories"), "rows": [
            {"label": c.label, "pct": apple.signed_pct(c.pct), "amount": ("+" if c.diff > 0 else "") + apple.billions(c.diff),
             "width": f"{abs(c.pct_exact) * 100 / top:.1f}", "down": c.diff < 0,
             "key": c.key == biggest.key} for c in ranked]},
        reported=[_row(apple.change("categories", k).label, "categories", k) for k in data["tables"]["categories"]["rows"]],
        calculations=[_growth(f"{c.label} change", c) for c in ranked],
        quotes=[_quote("services_why"), _quote("wearables_why")],
        checks=["Whether services keep growing faster than devices. Two years are too few to call it a trend."],
    )

    conclude = Stage(
        5, "conclude", "Conclusion",
        "Do these two years show that Apple will keep growing?",
        (Option("yes", "Yes"), Option("no", "No")),
        frozenset({"no"}),
        "No. They show what happened, not what will happen.",
        "Good analysis says what the evidence supports, and stops there.",
        visual={"kind": "verdict",
                "supported": [
                    {"tier": "calculated", "text": f"Revenue grew {total.pct}% in FY2025, to {apple.billions(total.after)}."},
                    {"tier": "calculated", "text": f"Products still bring in most of the revenue: {share_products}%."},
                    {"tier": "calculated", "text": f"Services grew fastest, up {services.pct}%."}],
                "unsupported": [
                    "Whether Apple will keep growing.",
                    "Why customers bought more, beyond Apple's own explanation.",
                    "Which product line earns the most profit. Apple reports gross margin only for products and services as two groups.",
                    "Whether Apple's stock is a good buy. Solwise does not give investment advice."]},
        reported=[_row("Net income", "income", "net_income")],
        calculations=[_growth("Net income change", profit)],
        quotes=[_quote("tax_charge_2024", "Apple's 2024 annual report")],
        caveats=[f"Net income rose {profit.pct}%, but FY2024 included a one-time tax charge, so that jump overstates the like-for-like change."],
    )
    return [focus, growth, mix, change, conclude]


def stage(number: int) -> Stage:
    return stages()[number - 1]


def parse_step(value: str | None) -> int:
    return int(value) if value in {str(n) for n in range(1, LAST + 1)} else 1


def parse_guess(current: Stage, value: str | None) -> str | None:
    """A known choice for this step, or "show"; anything else means the question is still open."""
    return value if value == SHOW or any(o.key == value for o in current.options) else None


def feedback(current: Stage, guess: str) -> tuple[str, str]:
    """(tone, text) for the line above the answer. Never scolds; "show" gets no verdict."""
    if current.feedback:
        return "neutral", current.feedback.get(guess, "")
    if guess == SHOW:
        return "neutral", ""
    if guess in current.correct:
        return "right", "You got it."
    return "other", "Not quite, and that's fine. Here's what happened."


def _kpi(label: str, c: apple.Change, note: str = "") -> dict[str, Any]:
    return {"label": label, "value": apple.billions(c.after), "before": apple.billions(c.before),
            "change": apple.signed_pct(c.pct), "down": c.diff < 0, "note": note}


def summary() -> dict[str, Any]:
    """The conclusion-first Apple summary: one headline, three findings, and the limits."""
    total, products, services = (apple.change("income", k) for k in ("total", "products", "services"))
    share = apple.share(products.after, total.after)
    return {
        "headline": f"Apple grew {total.pct}% in FY2025, led by services.",
        "lead": f"Revenue reached {apple.billions(total.after)}. Products still brought in most of it; services grew fastest.",
        "kpis": [_kpi("Revenue", total), _kpi("Products", products), _kpi("Services", services)],
        "findings": [
            {"tier": "calculated", "title": f"Revenue grew {total.pct}%",
             "text": f"From {apple.billions(total.before)} to {apple.billions(total.after)}, an increase of {apple.billions(total.diff)}.",
             "cite": apple.table_cite("income")},
            {"tier": "calculated", "title": f"Products are {share}% of revenue",
             "text": f"Products brought in {apple.billions(products.after)}; services {apple.billions(services.after)}.",
             "cite": apple.table_cite("income")},
            {"tier": "calculated", "title": f"Services grew fastest, up {services.pct}%",
             "text": f"Services added {apple.billions(services.diff)}, more than products' {apple.billions(products.diff)}.",
             "cite": apple.table_cite("categories")},
        ],
        "unsupported": stage(LAST).visual["unsupported"],
    }


def _rows(table: str) -> list[dict[str, Any]]:
    data = apple.load()["tables"][table]
    top = max(max(r["FY2024"], r["FY2025"]) for r in data["rows"].values())
    total_after = data["total"]["FY2025"]
    rows = []
    for key in data["rows"]:
        c = apple.change(table, key)
        rows.append({"key": key, "label": c.label, "before": apple.billions(c.before), "after": apple.billions(c.after),
                     "before_exact": apple.millions(c.before), "after_exact": apple.millions(c.after),
                     "diff": ("+" if c.diff > 0 else "") + apple.billions(c.diff), "pct": apple.signed_pct(c.pct),
                     "down": c.diff < 0, "share": f"{apple.share(c.after, total_after)}%",
                     "w_before": _pct_of_max(c.before, top), "w_after": _pct_of_max(c.after, top)})
    return rows


def dashboard() -> dict[str, Any]:
    """Every reported figure in the fixture, arranged for the optional Apple dashboard."""
    data = apple.load()
    total, products, services, profit = (apple.change("income", k) for k in ("total", "products", "services", "net_income"))
    margins = data["tables"]["gross_margin_pct"]["rows"]
    margin_total = margins["total"]
    margin_points = apple.one_decimal(Decimal(str(margin_total["FY2025"])) - Decimal(str(margin_total["FY2024"])))
    tax_text, tax_cite = apple.quote("tax_charge_2024")
    return {
        "kpis": [
            _kpi("Revenue", total), _kpi("Products", products), _kpi("Services", services),
            {"label": "Gross margin", "value": f"{margin_total['FY2025']}%", "before": f"{margin_total['FY2024']}%",
             "change": f"+{margin_points} pts" if margin_points > 0 else f"{margin_points} pts", "down": margin_points < 0, "note": ""},
            _kpi("Net income", profit, "FY2024 included a one-time tax charge, so this jump overstates the like-for-like change."),
        ],
        "categories": _rows("categories"), "segments": _rows("segments"),
        "margins": [{"label": r["label"], "before": f"{r['FY2024']}%", "after": f"{r['FY2025']}%",
                     "w_before": f"{r['FY2024']}", "w_after": f"{r['FY2025']}"} for r in margins.values()],
        "cites": {name: apple.table_cite(name) for name in ("income", "categories", "segments", "gross_margin_pct")},
        "tax": {"text": tax_text, "cite": tax_cite},
        "sources": [apple.cite({"source": key, "page": 1}) for key in data["sources"]],
        "verification": data["verification"],
    }
