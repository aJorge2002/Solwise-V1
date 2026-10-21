"""Plan Builder kits and the owner's figures (2026-10-20). Pure: callers pass in the report and sales lines they loaded.

A kit is a ready-made plan for one common decision (research: NFIB SBET Sep 2026, Fed SBCS 2025/2026): price change, hiring,
equipment, marketing, a new product, cutting a cost, longer hours, a loan, or blank. Its blocks start from the owner's own
figures where Solwise has them (monthly sales, gross margin and the average sale, each labelled with its report and period),
from a sourced typical figure where one exists (labelled with the source), and otherwise from a plain guess marked as the
owner's estimate to change."""

from __future__ import annotations

import calendar
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from gambit.insights.chat import period_words
from gambit.workspace import plan_model as pm

NOTE_EXTRAS = ("Wages are about 74% of what an employee costs at firms with 1-49 workers (BLS, Employer Costs "
               "for Employee Compensation, June 2026), so about 35% on top for payroll taxes, insurance and benefits.")
NOTE_ORDERS = ("Demand for meals out falls about 0.7% for each 1% price rise (Andreyeva et al., American Journal "
               "of Public Health, 2010). Less price-sensitive businesses lose less.")
NOTE_LEADS = ("Search ads average about $70 a lead (LocaliQ 2025 benchmarks); this assumes about 3 in 10 leads "
              "become customers, so roughly $230 to win one.")
NOTE_VISITS = "Change it to how often a typical customer of yours comes back."


@dataclass
class Figures:
    """The owner's own numbers, monthly, with where each came from. None: Solwise does not have it."""
    currency: str = "USD"
    revenue: float | None = None       # net revenue a month
    margin: float | None = None        # gross margin, percent
    sale: float | None = None          # average sale
    orders: float | None = None        # sales a month
    pl_label: str = ""
    sales_label: str = ""
    labels: dict[str, str] = field(default_factory=dict)

    @property
    def summary(self) -> str:
        return "; ".join(x for x in (self.pl_label, self.sales_label) if x)


def _dec(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _months(start: date, end: date) -> float:
    """Whole calendar months when the span starts on a 1st and ends on a month's last day (a year is 12, leap or not);
    otherwise days / average month length."""
    if start.day == 1 and end.day == calendar.monthrange(end.year, end.month)[1]:
        return float(max(1, (end.year - start.year) * 12 + end.month - start.month + 1))
    return max(1.0, ((end - start).days + 1) / (365.25 / 12))


def figures_from(report: Mapping[str, Any] | None, upload: Any = None, lines: Iterable[Any] = (), currency: str = "USD") -> Figures:
    """Monthly revenue and gross margin from the latest analysed period of the profit and loss; the average sale and sales a
    month from the sales file (refunds left out; one sale per order id when the file has them)."""
    out = Figures(currency=currency or "USD")
    if report:
        periods = sorted((p for p in report.get("reporting_periods", []) if p.get("status") == "analyzed"),
                         key=lambda p: (p["start_date"], p["end_date"]))
        if periods:
            latest = periods[-1]
            metrics = {m["id"]: m for m in report.get("metrics", [])}
            def metric(formula: str) -> Decimal | None:
                m = metrics.get(f"{formula}.v1:{latest['period_id']}")
                return _dec(m["value"]) if m and m.get("status") == "ok" else None
            span = _months(date.fromisoformat(latest["start_date"]), date.fromisoformat(latest["end_date"]))
            revenue, margin = metric("net_revenue"), metric("gross_margin")
            label = f"your profit and loss, {period_words(latest)}"
            if revenue is not None and revenue > 0:
                out.revenue = pm.r2(float(revenue) / span)
                out.labels["revenue"] = f"{label[0].upper()}{label[1:]}: net revenue {float(revenue):,.0f} over {span:.0f} month{'s' if round(span) != 1 else ''}."
            if margin is not None and 0 < margin < 1:
                out.margin = round(float(margin) * 100, 1)
                out.labels["margin"] = f"{label[0].upper()}{label[1:]}: gross margin."
            if out.labels:
                out.pl_label = f"Profit and loss, {period_words(latest)}"
    if upload is not None and str(getattr(upload, "kind", "")) != "summary":   # a summary row is a total, not one sale
        sold = [l for l in lines if not getattr(l, "refund", False) and getattr(l, "amount", None) is not None and l.amount > 0]
        if sold:
            ids = {l.order_id for l in sold if getattr(l, "order_id", None)}
            # one sale per order id only when every line has one; otherwise each line is a sale
            count = len(ids) if ids and all(getattr(l, "order_id", None) for l in sold) else len(sold)
            total = sum((Decimal(l.amount) for l in sold), Decimal(0))
            span = _months(upload.date_from, upload.date_to)
            out.sale = pm.r2(float(total) / count)
            out.orders = round(count / span, 1)
            period = f"{upload.date_from.strftime('%b %Y')} to {upload.date_to.strftime('%b %Y')}"
            out.labels["sale"] = f"Your sales, {period}: {count:,} sales averaging this."
            out.labels["orders"] = f"Your sales, {period}: about this many sales a month."
            out.sales_label = f"Sales, {period}"
    return out


@dataclass(frozen=True)
class Kit:
    id: str
    title: str
    question: str
    blurb: str
    icon: str
    horizon: int = 24


KITS = (
    Kit("price", "Raise prices", "Should I raise my prices?", "See how many orders you can lose before a price rise stops paying.", "tag"),
    Kit("hire", "Hire help", "Can I afford to hire someone?", "Pay, payroll extras and the sales and hours a new person frees up.", "user"),
    Kit("equipment", "Buy equipment", "Will this machine pay for itself?", "A one-time cost against time saved, savings and capacity.", "tool", 36),
    Kit("marketing", "Marketing push", "Will ads bring in more than they cost?", "Spend against new customers who come back.", "megaphone"),
    Kit("product", "Add a product or service", "Is a new offer worth adding?", "Setup, launch marketing and what each sale earns.", "box"),
    Kit("cut", "Cut a cost", "Is switching worth the hassle?", "A monthly saving against the cost of switching.", "scissors"),
    Kit("hours", "Open longer", "Will staying open later pay?", "Extra sales against staff and running costs.", "clock"),
    Kit("loan", "Borrow to grow", "Can I afford this loan?", "Payments and interest against what the money lets you do.", "bank", 36),
    Kit("blank", "Start from scratch", "Something else", "An empty plan: snap on the blocks you need.", "plus"),
)
KIT_IDS = {k.id: k for k in KITS}


def _own(fig: Figures, name: str, typical: float) -> tuple[float, str, str]:
    """(value, source, note): the owner's figure when Solwise has it, else a guess to change."""
    value = getattr(fig, name)
    if value is not None:
        return value, "figures", fig.labels.get(name, "")
    return typical, "estimate", "Upload your reports for your own figure, or type yours."


def build_kit(kit_id: str, fig: Figures) -> tuple[dict[str, Any], dict[str, str]]:
    """(model, plan fields) for a kit. Plan fields are the Workspace plan's title and goal."""
    kit = KIT_IDS[kit_id]
    model = pm.new_model(currency=fig.currency, kit=kit.id, horizon=kit.horizon)
    model["figures"] = fig.summary

    def add(kind: str, name: str = "", **values: Any) -> None:
        src: dict[str, str] = {}
        notes: dict[str, str] = {}
        plain: dict[str, Any] = {}
        for key, value in values.items():
            if isinstance(value, tuple):
                plain[key], src[key], note = value
                if note:
                    notes[key] = note
            else:
                plain[key] = value
        pm.add_block(model, kind, plain, name=name, src=src, notes=notes)

    margin = _own(fig, "margin", 60)
    sale = _own(fig, "sale", 50)
    goal = ""
    if kit.id == "price":
        revenue = _own(fig, "revenue", 10000)
        add("price", "Price rise", revenue=revenue, change=5, orders=(-3.5, "typical", NOTE_ORDERS), margin=margin)
        add("one_time", "New menus, signs and price lists", amount=150, month=1)
        _steps(add, ("Choose which prices change", 1), ("Tell regular customers", 1), ("New prices live", 1), ("Check orders against the plan", 2))
        add("risk", likelihood="medium", impact="medium", title="Regular customers push back or buy less",
            response="Raise less price-sensitive items first and watch weekly orders for a month.")
        goal = "Raise prices about 5% while keeping orders within 3.5% of today."
    elif kit.id == "hire":
        orders = max(10, round((fig.orders or 300) * 0.1))
        add("hire", "New team member", hours=20, pay=20, extras=(35, "typical", NOTE_EXTRAS), start=2)
        add("one_time", "Hiring and training", amount=800, month=1)
        add("sales", "Customers we can now serve", orders=orders, sale=sale, margin=margin, ramp=3)
        add("time", "My time back", hours=10, value=30)
        _steps(add, ("Write the job post", 1), ("Interview and choose", 1), ("First day and training", 2), ("30-day check-in", 3))
        add("risk", likelihood="medium", impact="medium", title="It takes longer to find the right person",
            response="Ask staff and regular customers for referrals before posting widely.")
        add("risk", likelihood="high", impact="low", title="Training slows the team at first", response="Pair them with your best person for two weeks.")
        goal = "Hire a part-time team member who pays for themselves within a year."
    elif kit.id == "equipment":
        add("one_time", "Equipment", amount=8000, month=1)
        add("monthly", "Maintenance", amount=40, start=1, months=0)
        add("time", "Hours saved", hours=6, value=30)
        add("saving", "Lower repairs and supplies", amount=150, start=2)
        add("sales", "Extra capacity", orders=15, sale=sale, margin=margin, ramp=2)
        _steps(add, ("Get three quotes", 1), ("Order and schedule install", 1), ("Install and train", 2), ("First-month review", 3))
        add("risk", likelihood="low", impact="medium", title="Downtime while it is installed", response="Install on the slowest day of the week.")
        goal = "Buy equipment that pays for itself within three years."
    elif kit.id == "marketing":
        add("marketing", "Search ads", amount=500, start=1, months=6)
        add("one_time", "Design and setup", amount=300, month=1)
        add("customers", "New customers from ads", new=(2, "typical", NOTE_LEADS), sale=sale, visits=(4, "estimate", NOTE_VISITS),
            margin=margin, stays=12, win=6)
        _steps(add, ("Pick one offer and one audience", 1), ("Launch the ads", 1), ("Six-week check: cost per new customer", 2), ("Keep, change or stop", 3))
        add("risk", likelihood="medium", impact="high", title="Ads bring clicks but few buyers",
            response="Cap the weekly budget and stop after six weeks if new customers cost more than planned.")
        goal = "Win new customers who are worth more than they cost to win."
    elif kit.id == "product":
        add("product", "New offer", units=30, price=40, unit_cost=15, ramp=3)
        add("one_time", "Setup", amount=1500, month=1)
        add("marketing", "Launch marketing", amount=200, start=1, months=3)
        _steps(add, ("Test with ten customers", 1), ("Set the price", 1), ("Launch", 2), ("Three-month review", 4))
        add("risk", likelihood="medium", impact="medium", title="It takes sales away from what you already sell",
            response="Watch sales of your closest existing item for the first two months.")
        goal = "Launch a new offer that earns back its setup within a year."
    elif kit.id == "cut":
        add("saving", "Monthly saving", amount=300, start=2)
        add("one_time", "Cost of switching", amount=400, month=1)
        _steps(add, ("Compare three options", 1), ("Switch", 1), ("Check quality after a month", 2))
        add("risk", likelihood="medium", impact="medium", title="Quality or service drops", response="Keep the old option's contact for 60 days.")
        goal = "Cut a recurring cost without hurting quality."
    elif kit.id == "hours":
        add("sales", "Sales in the new hours", orders=60, sale=sale, margin=margin, ramp=3)
        add("hire", "Staff for the new hours", hours=12, pay=20, extras=(35, "typical", NOTE_EXTRAS), start=1)
        add("monthly", "Utilities and running costs", amount=150, start=1, months=0)
        _steps(add, ("Pick the hours to test", 1), ("Tell customers", 1), ("Eight-week check", 2))
        add("risk", likelihood="medium", impact="medium", title="Few customers come in the new hours",
            response="Test for eight weeks and count sales in those hours.")
        goal = "Find out whether longer hours bring in more than they cost."
    elif kit.id == "loan":
        add("loan", "Business loan", amount=25000, rate=9, years=5)
        add("one_time", "What the loan pays for", amount=25000, month=1)
        add("sales", "Growth it pays for", orders=60, sale=sale, margin=margin, ramp=4)
        _steps(add, ("Compare three lenders' total cost", 1), ("Sign and receive", 1), ("Put the money to work", 2), ("Quarterly review", 4))
        add("risk", likelihood="medium", impact="high", title="Growth comes slower than payments",
            response="Keep three months of payments in reserve before signing.")
        goal = "Borrow only if the growth it pays for covers the payments."
    return model, {"title": kit.title if kit.id != "blank" else "New plan", "goal": goal}


# Each kit milestone comes broken into a few smaller steps an owner can tick off (they become the task's checklist).
SUBSTEPS: dict[str, tuple[str, ...]] = {
    "Choose which prices change": ("List your 10 best sellers", "Mark the ones customers rarely compare", "Pick a new price for each"),
    "Tell regular customers": ("Write two sentences on why prices are changing", "Tell your regulars in person or by email",
                               "Update the website and menu board"),
    "New prices live": ("Change prices in the till or online shop", "Print new price labels", "Brief the team on what to say"),
    "Check orders against the plan": ("Compare orders with the month before", "Note any items that dropped sharply",
                                      "Enter the month's actual result here"),
    "Write the job post": ("List the must-have skills", "Set the pay and hours", "Post it in two places"),
    "Interview and choose": ("Shortlist three people", "Hold 20-minute interviews", "Check two references", "Make the offer"),
    "First day and training": ("Set up their schedule and access", "Write a one-page how-we-work sheet", "Pair them with your best person"),
    "30-day check-in": ("Ask what is working and what is not", "Compare extra sales with the plan", "Decide: keep, adjust or stop"),
    "Get three quotes": ("Write down what the machine must do", "Ask three suppliers for a price with delivery",
                         "Ask about warranty and servicing"),
    "Order and schedule install": ("Pick the quote with the best total cost", "Book the slowest day for install", "Arrange how you will pay"),
    "Install and train": ("Be there for the install", "Train everyone who will use it", "Write the cleaning and care steps down"),
    "First-month review": ("Count the hours it saved", "Compare running costs with the plan", "Enter the month's actual result here"),
    "Pick one offer and one audience": ("Choose the one product or service to push", "Describe the customer in one sentence",
                                        "Write the offer in under 15 words"),
    "Launch the ads": ("Set a weekly budget cap", "Write two versions of the ad", "Add a way to tell which customers came from the ads"),
    "Six-week check: cost per new customer": ("Count new customers from the ads", "Divide the spend by new customers",
                                              "Compare with what a customer is worth"),
    "Keep, change or stop": ("Keep the better ad version", "Stop if a customer costs more than they bring", "Record the decision and why"),
    "Test with ten customers": ("Offer it to ten regulars", "Ask what they would pay", "Write down what they liked and did not"),
    "Set the price": ("Work out the cost of one", "Check what others charge", "Pick a price that keeps a healthy margin"),
    "Launch": ("Add it to the till and website", "Tell customers it is new", "Track how many sell each week"),
    "Three-month review": ("Compare sales with the plan", "Check it did not take sales from older items", "Decide: grow, change or drop it"),
    "Compare three options": ("Write down what you pay now and for what", "Get two other prices for the same thing",
                              "Check the contract's notice period"),
    "Switch": ("Give notice to the old supplier", "Set up the new one", "Keep the old contact for 60 days"),
    "Check quality after a month": ("Ask the team if anything got worse", "Watch for customer complaints", "Enter the month's saving here"),
    "Pick the hours to test": ("Look at your busiest hours today", "Choose one extra block to try", "Check who can staff it"),
    "Tell customers": ("Update opening hours online and on the door", "Tell regulars in person", "Post it once on social media"),
    "Eight-week check": ("Count sales in the new hours", "Compare with staff and running costs", "Decide: keep, change or stop"),
    "Compare three lenders' total cost": ("Ask each for the total you will repay", "Check fees and early-repayment rules",
                                          "Make sure the payment fits your slowest month"),
    "Sign and receive": ("Read the contract's fine print", "Sign and keep a copy", "Set up the repayment"),
    "Put the money to work": ("Spend it only on what the plan says", "Keep receipts in one place", "Start tracking the growth it pays for"),
    "Quarterly review": ("Compare growth with the payments", "Check your cash reserve", "Enter the quarter's actual results here"),
}


def _steps(add: Any, *steps: tuple[str, int]) -> None:
    for title, month in steps:
        add("milestone", title=title, month=month, steps="\n".join(SUBSTEPS.get(title, ())))
