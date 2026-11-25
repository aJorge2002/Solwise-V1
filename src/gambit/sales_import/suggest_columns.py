"""Deterministic sales-column suggestions (step 3, 2026-10-14). Pure: no AI, no credit, nothing saved.

This is not a vendor layout. A heading is proposed for a role only when it is the single heading in the file whose
normalised text (case, spacing) is on that role's short fixed list. Two plausible headings (Subtotal and Total, Created at
and Paid at) or none leave the role unresolved, and the candidates are named so the owner can choose. The owner always
confirms the whole table on the check page before anything is read with it. Contact columns are never proposed."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from gambit.books_import.grid import Grid
from gambit.sales_import.contacts import contact_columns
from gambit.sales_import.contracts import Field
from gambit.sales_import.layouts import PLAIN_HEADINGS, plain_heading, prefer_plain

_WORDS: Mapping[Field, frozenset[str]] = MappingProxyType({
    Field.SALE_DATE: frozenset({"date", "order date", "sale date", "transaction date", "payment date", "paid at", "paid date",
                                "created", "created at", "created date", "created (utc)"}),
    Field.AMOUNT: frozenset({"amount", "total", "order total", "order total amount", "subtotal", "order subtotal",
                             "order subtotal amount", "net sales", "net revenue"}),
    Field.REFUND_AMOUNT: frozenset({"refunded amount", "amount refunded", "order refund amount", "refund amount",
                                    "refund total", "refunds", "total refunds"}),
    Field.STATUS: frozenset({"status", "financial status", "order status", "payment status"}),
    Field.ORDER_ID: frozenset({"order id", "order number", "order no", "order #", "id", "transaction id", "charge id",
                               "payment id", "receipt number"}),
    # the plain headings the layout recogniser already knows, so a file that misses the layout still gets them filled in
    **{role: frozenset(h for h, f in PLAIN_HEADINGS.items() if f is role)
       for role in (Field.CUSTOMER_NAME, Field.ITEM, Field.QUANTITY, Field.UNIT_PRICE)},
})
# These headings identify a timestamp, but not when money became a sale. Keep them visible as candidates for the owner
# instead of preselecting a reporting date that may put revenue in the wrong period.
_OWNER_ONLY: Mapping[Field, frozenset[str]] = MappingProxyType({
    Field.SALE_DATE: frozenset({"created", "created at", "created date", "created (utc)"}),
})
# Roles worth telling the owner about when nothing at all matched (the others are simply optional).
_REPORT_WHEN_MISSING = (Field.AMOUNT, Field.SALE_DATE, Field.REFUND_AMOUNT)
_ORDER = (Field.SALE_DATE, Field.AMOUNT, Field.REFUND_AMOUNT, Field.STATUS, Field.ORDER_ID, Field.CUSTOMER_NAME, Field.ITEM,
          Field.QUANTITY, Field.UNIT_PRICE)


@dataclass(frozen=True, slots=True)
class Unresolved:
    role: Field
    candidates: tuple[str, ...]   # the headings that could fit, in file order; empty when none did


@dataclass(frozen=True, slots=True)
class Proposal:
    header_row: int
    columns: Mapping[int, Field]
    unresolved: tuple[Unresolved, ...]


def _norm(heading: str) -> str:
    """Case, spacing, separators and a currency mark ("Net Sales ($)"), as the layout recogniser normalises them."""
    return plain_heading(heading)


def propose(grid: Grid, header_row: int) -> Proposal:
    if not 1 <= header_row <= len(grid.rows):
        return Proposal(header_row, MappingProxyType({}), tuple(Unresolved(r, ()) for r in _REPORT_WHEN_MISSING))
    headings = grid.rows[header_row - 1]
    dropped = set(contact_columns(headings, grid.rows[header_row:]))
    columns: dict[int, Field] = {}
    unresolved: list[Unresolved] = []
    normalised = [_norm(h) for h in headings]
    for role in _ORDER:
        found = [i for i, h in enumerate(normalised) if i not in dropped and h in _WORDS[role]]
        # a product name over its SKU, a customer name over an id: not two equal candidates
        kept = prefer_plain([normalised[i] for i in found], [role] * len(found))
        found = [i for i, f in zip(found, kept) if f is not None]
        owner_only = _OWNER_ONLY.get(role, frozenset())
        if len(found) == 1 and _norm(headings[found[0]]) not in owner_only:
            columns[found[0]] = role
        elif found or role in _REPORT_WHEN_MISSING:
            unresolved.append(Unresolved(role, tuple(headings[i].strip() for i in found)))
    return Proposal(header_row, MappingProxyType(columns), tuple(unresolved))
