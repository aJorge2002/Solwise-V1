"""Fictional public companies for demo mode, so the analysis workspace can be shown offline.

Like ``discovery.demo``, every name carries "(demo)", tickers end in "-D", accession numbers use
an all-zero filer prefix and no record has a source URL, so demo data can never be mistaken for a
real company or a real SEC filing. The payloads have the shape of the SEC company-facts API and
run through the same ``extract_revenue_facts`` normaliser as live data. They are only ever shown
in demo mode; a real company is never given invented figures.
"""

from __future__ import annotations

from typing import Any

DEMO_NOTICE = "Fictional sample companies with synthetic filings created by Solwise. Not real SEC data."
_REVENUE = "RevenueFromContractWithCustomerExcludingAssessedTax"


def _fact(start: str, end: str, val: int, fy: int, fp: str, form: str, accn: str, filed: str) -> dict[str, Any]:
    return {"start": start, "end": end, "val": val, "fy": fy, "fp": fp, "form": form, "accn": accn, "filed": filed}


def _annual(year: int, val: int, filed_fy: int, form: str, accn: str, filed: str) -> dict[str, Any]:
    return _fact(f"{year}-01-01", f"{year}-12-31", val, filed_fy, "FY", form, accn, filed)


_QUARTERS = {"Q1": ("01-01", "03-31"), "Q2": ("04-01", "06-30"), "Q3": ("07-01", "09-30")}


def _quarter(year: int, fp: str, val: int, filed_fy: int, accn: str, filed: str) -> dict[str, Any]:
    start, end = _QUARTERS[fp]
    return _fact(f"{year}-{start}", f"{year}-{end}", val, filed_fy, fp, "10-Q", accn, filed)


def _northwind() -> list[dict[str, Any]]:
    # Four fiscal years. FY2022 was first filed as 468.9M, then amended (10-K/A) and carried in later
    # comparatives as 466.1M, so the normaliser records a conflict. Quarters cover 2023 and 2024.
    k21, k22, k22a, k23, k24 = (f"0000000000-{y}-00010{n}" for y, n in (("22", 1), ("23", 1), ("23", 5), ("24", 1), ("25", 1)))
    facts = [
        _annual(2021, 412_300_000, 2021, "10-K", k21, "2022-02-24"),
        _annual(2021, 412_300_000, 2022, "10-K", k22, "2023-02-23"),
        _annual(2022, 468_900_000, 2022, "10-K", k22, "2023-02-23"),
        _annual(2022, 466_100_000, 2022, "10-K/A", k22a, "2023-06-14"),
        _annual(2022, 466_100_000, 2023, "10-K", k23, "2024-02-22"),
        _annual(2023, 503_700_000, 2023, "10-K", k23, "2024-02-22"),
        _annual(2023, 503_700_000, 2024, "10-K", k24, "2025-02-20"),
        _annual(2024, 521_400_000, 2024, "10-K", k24, "2025-02-20"),
    ]
    quarters = {2023: (118_200_000, 121_000_000, 126_400_000), 2024: (122_900_000, 124_100_000, 125_000_000)}
    for year, values in quarters.items():
        for n, (fp, value) in enumerate(zip(("Q1", "Q2", "Q3"), values), start=1):
            filed = f"{year}-{('04', '07', '10')[n - 1]}-27"
            facts.append(_quarter(year, fp, value, year, f"0000000000-{str(year)[2:]}-00020{n}", filed))
    return facts


def _brightline() -> list[dict[str, Any]]:
    # A recent listing: one fiscal year only, so no year-over-year comparison is possible.
    return [_annual(2024, 88_250_000, 2024, "10-K", "0000000000-25-000301", "2025-03-27")]


def _payload(name: str, revenue: list[dict[str, Any]] | None) -> dict[str, Any]:
    us_gaap: dict[str, Any] = {
        # A non-revenue concept is always present, so a company with no revenue still parses.
        "Assets": {"label": "Assets (synthetic)", "units": {"USD": []}},
    }
    if revenue is not None:
        us_gaap[_REVENUE] = {"label": "Revenue (synthetic)", "units": {"USD": revenue}}
    return {"cik": 0, "entityName": f"{name} (synthetic)", "facts": {"us-gaap": us_gaap}}


# key -> (ticker, display name, builder of the synthetic revenue facts or None)
DEMO_COMPANIES: dict[str, tuple[str, str, Any]] = {
    "demo-northwind": ("NWO-D", "Northwind Outfitters (demo)", _northwind),
    "demo-brightline": ("BLK-D", "Brightline Kitchen Co. (demo)", _brightline),
    "demo-harborview": ("HVF-D", "Harborview Freight (demo)", None),
}


def demo_payload(key: str) -> dict[str, Any] | None:
    """The synthetic company-facts document for a demo company, or None for an unknown key."""
    entry = DEMO_COMPANIES.get(key)
    if entry is None:
        return None
    _ticker, name, builder = entry
    return _payload(name, builder() if builder else None)
