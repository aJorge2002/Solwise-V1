"""Public-company financial analysis.

This package normalises company-facts documents (the XBRL "company facts" JSON shape) into
traceable revenue evidence and applies deterministic workspace rules to them. It has NO live data
source: the SEC EDGAR integration was discontinued, so only the fictional demo companies have data.
Live companies show an honest "no data source" state; nothing is converted, estimated or invented.
"""

from gambit.finance.companies import (
    Company,
    COMPANIES,
    normalize_cik,
    company_for,
    supported_ciks,
)
from gambit.finance.sec_facts import (
    RevenueFact,
    FactsOutcome,
    REVENUE_TAGS,
    extract_revenue_facts,
)

__all__ = [
    "Company",
    "COMPANIES",
    "normalize_cik",
    "company_for",
    "supported_ciks",
    "RevenueFact",
    "FactsOutcome",
    "REVENUE_TAGS",
    "extract_revenue_facts",
]
