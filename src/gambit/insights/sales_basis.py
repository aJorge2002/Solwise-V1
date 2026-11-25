"""What a saved sales upload's amounts mean, in one place (2026-10-17). Pure: no I/O.

Every view (overview cards, monthly and ranked tables, dashboard tiles, the chat's figures) names the amount through this one
object, so a figure is never called "net sales" in one place and "order total" in another. The meaning comes from how the file
was read (``matching_json``), never from a guess:

* ``standard``      the amount column is named as net sales (or the file has no shipping column to make it doubtful);
* ``unresolved``    a generic amount column (Price, Amount, Total) beside a Shipping column and the owner has not said whether
                    it includes tax and shipping: the amount is the recorded order total, shown with the assumption;
* ``order_total``   the owner said it includes tax and shipping: ``amount`` is the merchandise (total - tax - shipping);
* ``merchandise``   the owner said it is the goods only: tax and shipping are on top and are not subtracted again.

Refunds are *provided* only when the file has refund amounts, a refund column or refund rows; otherwise they are unavailable,
never zero."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class SalesBasis:
    kind: str                       # "standard" | "unresolved" | "order_total" | "merchandise"
    refunds_provided: bool | None   # None: an older upload that did not record it (the caller looks at the lines)

    @property
    def sales_label(self) -> str:
        """The name of the lead sales figure."""
        if self.kind == "unresolved":
            return "Recorded order total"
        if self.kind == "standard":
            return "Net sales"
        return "Merchandise sales" if self.refunds_provided is False else "Net sales"

    @property
    def sales_noun(self) -> str:
        """The same, as it reads inside a sentence ("... of net sales")."""
        return {"unresolved": "the recorded order total", "order_total": "merchandise sales",
                "merchandise": "merchandise sales"}.get(self.kind, "net sales")

    @property
    def note(self) -> str | None:
        """The assumption, in the owner's words, shown beside the amounts (None when nothing is in doubt)."""
        if self.kind == "unresolved":
            return ("The amounts below are the recorded order total from your file. Your file does not say whether that total "
                    "includes tax and shipping, so Solwise has not called it net sales. Tax and shipping are shown as listed and may already "
                    "be inside that total. Answer the question above and the amounts will be restated.")
        if self.kind == "order_total":
            return ("You said the amount column includes tax and shipping, so the amounts below are merchandise only: the "
                    "recorded order total minus tax minus shipping. Shipping is shown for reference and is not counted as sales or as a cost.")
        if self.kind == "merchandise":
            return "You said the amount column is the goods only, so tax and shipping were not taken off it again."
        return None


def basis_of(upload: Any) -> SalesBasis:
    """The meaning of a saved upload's amounts, from how it was read. Older uploads (no record of the question) are standard."""
    try:
        matching = json.loads(upload.matching_json)
    except (ValueError, AttributeError, TypeError):
        return SalesBasis("standard", None)
    evidence = matching.get("evidence") or {}
    provided = evidence.get("refunds_provided")
    columns = set((matching.get("columns") or {}).values())
    if provided is None and columns & {"refund_amount", "refund"}:
        provided = True
    asked = (evidence.get("amount_basis") or {}).get("asked")
    chosen = matching.get("amount_basis")
    kind = "standard" if not asked else chosen if chosen in ("order_total", "merchandise") else "unresolved"
    return SalesBasis(kind, provided)
