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
    "Total revenue (gross)": "Every sale your statement lists, before anything is taken off. The big, hopeful number.",
    "Revenue adjustments": "Money handed back or knocked off your sales, like refunds and returns. They shrink what you really earned.",
    "Net revenue": "What you really earned from sales once refunds and returns are taken off. Revenue is not profit, so you cannot spend all of it.",
    "Net revenue change": "How much your net revenue went up or down between two periods, in money. Solwise only works it out when the two periods are fair to compare.",
    "Net revenue change (%)": "The same change as a percentage of the earlier period, so you can see how big it is compared to where you started.",
    "Cost of goods sold": "What it cost you to make or buy the things you sold, like stock, materials or ingredients. Also called cost of sales.",
    "Gross profit": "Net revenue minus cost of goods sold. It is what is left from your sales after paying for the goods, before the everyday bills.",
    "Gross margin": "Gross profit as a percentage of net revenue. It tells you how much of every sale is left after paying for what you sold.",
    "Operating expenses": "The everyday costs of keeping the doors open that are not cost of goods sold, like rent, wages, software and marketing.",
    "Operating profit": "Gross profit minus operating expenses. It shows what the business makes from its normal trading, before other income, other expenses and tax.",
    "Operating margin": "Operating profit as a percentage of net revenue. It shows how much of each sale is left after the everyday bills too.",
    "Other income": "Money that comes in from outside your normal sales, like interest you received.",
    "Other expenses": "Costs that sit outside your normal trading, like interest you paid.",
    "Tax expense": "The tax your statement records. Solwise keeps it out of total expenses (before tax) so you can see costs without it.",
    "Total expenses (before tax)": "Cost of goods sold, operating expenses and other expenses added up. Tax is not in here.",
    "Net profit": "What is left after every cost and tax, the true bottom line. If it is negative, that is a loss.",
    "Net margin": "Net profit as a percentage of net revenue. It tells you how much of each sale you really keep.",
    "Expense category total": "Everything in one expense group of your file added up, like Payroll or Rent.",
    "Expense category contribution": "How big one expense group is, as a percentage of total expenses (before tax). It shows where most of your money goes.",
    "Expense category change": "How much one expense group went up or down between two periods, in money.",
    "Period comparability": "Whether two periods can fairly sit side by side: the same kind of period, the same accounting basis (cash or accrual) and no overlap. Solwise never stretches a period to make it fit.",
    "Reconciliation check": "Solwise adding up the lines in your file to see whether they match the total your file states, down to the cent.",
    # the six-area page
    "Marketing spend": "All the marketing and advertising lines in your profit and loss added together.",
    "Net sales": "What you sold according to your sales file, after refunds. Discounts are already off, and tax and tips are not counted.",
    "Discounts": "Money taken off the price when the sale happened. Net sales already has it taken off.",
    "Repeat customers": "Named customers who bought on two or more different days. They are the ones who came back.",
    "Average price": "What one item sold for on average: its sales divided by how many were sold. Solwise only works it out when every sale of that item records a quantity.",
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
