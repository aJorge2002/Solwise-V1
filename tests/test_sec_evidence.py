"""Company-facts evidence: the pilot-company registry and the pure company-facts normaliser.

All offline. The SEC EDGAR client and its cache were removed when that integration was discontinued.
Fixtures under tests/fixtures/sec/ are synthetic (see that folder's README) — these tests never
assert that any real company's revenue has been verified.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gambit.finance import companies, sec_facts
from gambit.finance.companies import CompanyError

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sec"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- company registry

def test_registry_has_three_to_five_supported_companies_with_canonical_ciks():
    assert 3 <= len(companies.COMPANIES) <= 5
    for cik, company in companies.COMPANIES.items():
        assert cik == company.cik
        assert len(cik) == companies.CIK_LENGTH and cik.isdigit()
        assert company.ticker and company.name and company.name != company.ticker


@pytest.mark.parametrize(
    "value, expected",
    [(320193, "0000320193"), ("320193", "0000320193"), ("0000320193", "0000320193"),
     ("CIK0000320193", "0000320193"), ("cik320193", "0000320193"), ("  789019  ", "0000789019")],
)
def test_normalize_cik_accepts_the_usual_forms(value, expected):
    assert companies.normalize_cik(value) == expected


@pytest.mark.parametrize("bad", ["", "abc", "12345678901", "-5", "12.0", None, True, 3.14])
def test_normalize_cik_rejects_malformed_identifiers(bad):
    with pytest.raises(CompanyError):
        companies.normalize_cik(bad)


def test_company_for_resolves_supported_and_rejects_unsupported():
    apple = companies.company_for(320193)
    assert apple.ticker == "AAPL" and apple.cik == "0000320193"
    assert companies.company_for("CIK0000789019").ticker == "MSFT"
    with pytest.raises(CompanyError):
        companies.company_for(1)  # well-formed but not in the registry


# ---------------------------------------------------------------- normalisation

def test_valid_facts_parse_with_full_provenance():
    outcome = sec_facts.extract_revenue_facts(load("synthetic_facts_valid.json"))
    assert outcome.has_revenue
    annual = [f for f in outcome.facts if f.fiscal_period == "FY" and f.tag == sec_facts.REVENUE_TAGS[0]]
    fy2022 = next(f for f in annual if f.fiscal_year == 2022)
    assert fy2022.value == 1200.0 and fy2022.unit == "USD"
    assert fy2022.form == "10-K" and fy2022.accession == "0000000000-23-000001"
    assert fy2022.start == "2022-01-01" and fy2022.end == "2022-12-31" and fy2022.frame == "CY2022"
    # quarterly present
    assert {f.fiscal_period for f in outcome.facts if f.form == "10-Q"} == {"Q1", "Q2", "Q3"}


def test_exact_duplicate_facts_are_deduped_but_restatements_are_flagged_not_merged():
    outcome = sec_facts.extract_revenue_facts(load("synthetic_facts_valid.json"))
    # the exact-duplicate FY2022 row is deduped
    assert any(s["reason"] == "duplicate_fact" for s in outcome.skipped)
    # the FY2021 restatement (1000 vs 1010) is recorded as a conflict, both values retained
    assert outcome.conflicts, "expected a restatement conflict"
    conflict = outcome.conflicts[0]
    assert sorted(conflict["values"]) == [1000.0, 1010.0]
    fy2021_primary = [f for f in outcome.facts
                      if f.fiscal_year == 2021 and f.tag == sec_facts.REVENUE_TAGS[0]]
    assert {f.value for f in fy2021_primary} == {1000.0, 1010.0}  # neither silently dropped


def test_preferred_tag_names_the_series_without_merging_tags():
    outcome = sec_facts.extract_revenue_facts(load("synthetic_facts_valid.json"))
    assert outcome.preferred_tag() == sec_facts.REVENUE_TAGS[0]
    assert sec_facts.REVENUE_TAGS[0] in outcome.tags_present and "Revenues" in outcome.tags_present
    # the older-tag fact is kept distinct, not folded into the primary series
    older = outcome.facts_for_tag("Revenues")
    assert len(older) == 1 and older[0].value == 995.0


def test_missing_zero_nonusd_and_missing_date_are_handled_distinctly():
    outcome = sec_facts.extract_revenue_facts(load("synthetic_facts_messy.json"))
    reasons = {s["reason"] for s in outcome.skipped}
    assert "missing_or_invalid_value" in reasons   # null value skipped
    assert "missing_end_date" in reasons           # 2020 entry has no end
    assert "non_usd_unit" in reasons               # EUR flagged, never converted
    # a real reported zero is KEPT (distinct from missing)
    zeros = [f for f in outcome.facts if f.value == 0.0]
    assert len(zeros) == 1 and zeros[0].fiscal_year == 2021
    # the unsupported concept (GrossProfit) never becomes a revenue fact
    assert all(f.tag in sec_facts.REVENUE_TAGS for f in outcome.facts)


def test_a_document_with_no_supported_revenue_concept_yields_insufficient_evidence():
    outcome = sec_facts.extract_revenue_facts(load("synthetic_facts_no_revenue.json"))
    assert not outcome.has_revenue
    assert any(s["reason"] == "no_revenue_tags" for s in outcome.skipped)
    assert outcome.preferred_tag() is None


@pytest.mark.parametrize("bad", [None, [], "string", 42, {"facts": "x"}, {"facts": {"us-gaap": 1}}])
def test_malformed_documents_do_not_raise_and_report_a_reason(bad):
    outcome = sec_facts.extract_revenue_facts(bad)
    assert not outcome.has_revenue and outcome.skipped
