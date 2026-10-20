"""Which of the two CRM document types a table is, from its heading words only (never the cells)."""

from __future__ import annotations

from gambit.crm_import import aging, cashflow, pipeline, stock, targets
from gambit.crm_import.headers import find_header, read_rows

# A real pipeline export names the stage AND the deal; a targets sheet names a rep, a target and quarterly actuals.
_PIPELINE_ID = ("name", "deal_id")
DOC_KINDS = ("pipeline", "targets", "cashflow", "stock", "receivables", "payables")


def crm_kind(data: bytes, filename: str | None = None) -> str | None:
    """"pipeline", "targets", "receivables", "payables", "stock", "cashflow" or None. An aging report that does not say whose money
    it is comes back as "receivables"; its reader then asks the owner (``aging.read_aging`` status "needs_direction")."""
    grid = read_rows(data)
    if grid is None:
        return None
    found = find_header(grid, pipeline.SYNONYMS, pipeline.REQUIRED)
    if found is not None and any(f in found[1] for f in _PIPELINE_ID):
        return "pipeline"
    found = find_header(grid, targets.SYNONYMS, ("rep", "target"))
    if found is not None:
        headings = grid.rows[found[0]]
        if any(targets.QUARTER.match(targets.norm(h)) for h in headings):
            return "targets"
    if (found_aging := aging.aging_kind(data, filename)) is not None:
        return "receivables" if found_aging == "aging" else found_aging
    return stock.stock_kind(data) or cashflow.cashflow_kind(data)
