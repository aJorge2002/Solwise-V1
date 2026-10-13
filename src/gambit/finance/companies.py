"""The fixed registry of pilot public companies shown in Gambit's company search.

Like ``discovery.overpass.CATEGORIES`` and ``AREAS``, this is a closed, hand-curated list: a user
can only ever select a company *key* (its CIK, a stable public identifier), never free text. Each
entry pairs the CIK with a human display name and a ticker.

No live financial data source is connected (the SEC EDGAR integration was discontinued), so these
companies are searchable but have no financial figures.

Identity constraint: the CIK is an identifier assigned by the SEC. It is kept here as source-specific
metadata (and as the stable key existing company URLs use), not as a universal company identifier.
Other data providers may identify companies differently; no mapping between a CIK and any other
provider's identifier exists or should be assumed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_CIK_DIGITS = re.compile(r"^\d{1,10}$")
CIK_LENGTH = 10  # the SEC's zero-padded canonical width


class CompanyError(ValueError):
    """A company identifier is malformed or not in the supported registry."""


@dataclass(frozen=True)
class Company:
    """One supported company. ``cik`` is the canonical zero-padded 10-digit identifier."""

    cik: str
    ticker: str
    name: str


def normalize_cik(value: str | int) -> str:
    """Return the canonical zero-padded 10-digit CIK, or raise CompanyError.

    Accepts an int, a bare digit string ("320193"), or an already-prefixed form ("CIK0000320193",
    case-insensitive). Rejects anything that is not 1..10 digits once the optional prefix is removed.
    """
    if isinstance(value, bool):  # bool is an int subclass; never a valid CIK
        raise CompanyError("A CIK must be digits, not a boolean.")
    if isinstance(value, int):
        if value < 0:
            raise CompanyError("A CIK cannot be negative.")
        digits = str(value)
    elif isinstance(value, str):
        text = value.strip()
        if text[:3].upper() == "CIK":
            text = text[3:]
        digits = text
    else:
        raise CompanyError("A CIK must be a string or an integer.")
    if not _CIK_DIGITS.fullmatch(digits):
        raise CompanyError("A CIK must be 1 to 10 digits.")
    return digits.zfill(CIK_LENGTH)


# The pilot set (3-5 companies, per the approved plan). CIKs are public identifiers.
# Their revenue coverage was never verified against live data, and no live source is connected now.
COMPANIES: dict[str, Company] = {
    company.cik: company
    for company in (
        Company(normalize_cik(320193), "AAPL", "Apple Inc."),
        Company(normalize_cik(789019), "MSFT", "Microsoft Corporation"),
        Company(normalize_cik(21344), "KO", "The Coca-Cola Company"),
        Company(normalize_cik(320187), "NKE", "NIKE, Inc."),
        Company(normalize_cik(909832), "COST", "Costco Wholesale Corporation"),
    )
}


def supported_ciks() -> list[str]:
    """The canonical CIKs of every supported company, in registry order."""
    return list(COMPANIES)


def company_for(identifier: str | int) -> Company:
    """The supported Company for a CIK (any accepted form), or raise CompanyError.

    The identifier is normalised first, so "320193", "0000320193", "CIK0000320193" and the int
    320193 all resolve to Apple. An unknown but well-formed CIK is rejected, not fetched.
    """
    cik = normalize_cik(identifier)
    company = COMPANIES.get(cik)
    if company is None:
        raise CompanyError("That company is not in Solwise's supported list.")
    return company
