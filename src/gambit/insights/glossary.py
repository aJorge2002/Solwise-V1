"""Plain-English explanations of the terms on the financial report and the six-area page (V1 2A, 2026-10-12).

Fixed written text: no AI, no network, no figures. Each term is a label those pages actually show (a summary card, a
calculation row, a known figure or an area figure); a label is matched to the longest term it starts with, so
"Net revenue (2024)" is explained as "Net revenue" and "Net revenue change (%)" as itself. The wording follows the
engine's own formulas (``gambit.books.metrics.FORMULAS``) and the sales overview, so an explanation never says more
than the calculation does.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

GLOSSARY: dict[str, str] = {
    # the profit-and-loss report: engine formulas and summary cards
    "Total revenue (gross)": "All the sales your statement records, before refunds and other revenue adjustments are "
                             "taken off.",
    "Revenue adjustments": "Refunds, returns and other amounts your statement takes off sales. Net revenue is total "
                           "revenue minus these.",
    "Net revenue": "What you earned from sales after refunds and other revenue adjustments: total revenue minus revenue "
                   "adjustments. Revenue is not profit.",
    "Net revenue change": "Net revenue in the later period minus net revenue in the earlier one, in money. Only "
                          "worked out when the two periods can be compared.",
    "Net revenue change (%)": "The change in net revenue as a percentage of the earlier period's net revenue.",
    "Cost of goods sold": "What it cost you directly to make or buy what you sold, such as stock, materials or "
                          "ingredients. Also called cost of sales.",
    "Gross profit": "Net revenue minus cost of goods sold: what is left from sales after paying for what you sold, "
                    "before running costs.",
    "Gross margin": "Gross profit as a percentage of net revenue: how much of each sale is left after paying for what "
                    "you sold.",
    "Operating expenses": "The everyday costs of running the business that are not cost of goods sold, such as rent, "
                          "wages, software and marketing.",
    "Operating profit": "Gross profit minus operating expenses: what the business makes from its normal trading, before "
                        "other income, other expenses and tax.",
    "Operating margin": "Operating profit as a percentage of net revenue.",
    "Other income": "Money earned outside normal sales, such as interest received.",
    "Other expenses": "Costs outside the normal running of the business, such as interest paid.",
    "Tax expense": "Tax recorded in your statement. It is left out of total expenses (before tax).",
    "Total expenses (before tax)": "Cost of goods sold, operating expenses and other expenses added together. Tax is "
                                   "not included.",
    "Net profit": "What is left after every cost and tax: operating profit plus other income, minus other expenses and "
                  "tax. A negative net profit is a loss.",
    "Net margin": "Net profit as a percentage of net revenue: how much of each sale you keep as profit.",
    "Expense category total": "The sum of the lines in one expense group of your file, such as Payroll or Rent.",
    "Expense category contribution": "One expense group as a percentage of total expenses (before tax).",
    "Expense category change": "How much one expense group went up or down between two periods, in money.",
    "Period comparability": "Whether two periods can be set side by side: the same kind of period, the same accounting "
                            "basis (cash or accrual) and no overlap. Periods are never stretched to match.",
    "Reconciliation check": "Whether a total or subtotal stated in your file equals the sum of the lines under it, to "
                            "the cent.",
    # the six-area page
    "Marketing spend": "The sum of the marketing and advertising expense lines in your profit and loss statement.",
    "Net sales": "The sales in your sales file after refunds. Discounts are already taken off; tax and tips are not "
                 "included.",
    "Discounts": "Money taken off the price at the time of sale, as recorded in your sales file. Net sales already has "
                 "it taken off.",
    "Repeat customers": "Named customers who bought on two or more different days in your sales file.",
    "Average price": "An item's sales divided by the quantity sold, worked out only when every sale of it records a "
                     "quantity.",
}

_BY_LENGTH = sorted(GLOSSARY, key=len, reverse=True)
_ENDINGS = (" ", "(", ",", ":", ".")
_MENTION = {term: re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.IGNORECASE) for term in GLOSSARY}


def terms_in(texts: Iterable[object]) -> list[dict[str, str]]:
    """Every glossary entry a page needs: the terms its texts mention (any case, whole words), plus the terms those
    explanations mention in turn, so the page's list is complete. In glossary order; the same texts give the same list."""
    pending = [t for t in texts if isinstance(t, str)]
    found: set[str] = set()
    while pending:
        text = pending.pop()
        for term, pattern in _MENTION.items():
            if term not in found and pattern.search(text):
                found.add(term)
                pending.append(GLOSSARY[term])
    return [{"term": term, "text": GLOSSARY[term]} for term in GLOSSARY if term in found]


def lookup(label: object) -> dict[str, str] | None:
    """The glossary entry a shown label uses ({"term", "text"}), or None. Matching ignores case and needs the term to
    end where a word ends, so "Net revenue" never explains "Net revenues" or "Net revenue change"."""
    if not isinstance(label, str):
        return None
    shown = label.strip().casefold()
    for term in _BY_LENGTH:
        key = term.casefold()
        if shown == key or (shown.startswith(key) and shown[len(key):len(key) + 1] in _ENDINGS):
            return {"term": term, "text": GLOSSARY[term]}
    return None
