"""The verified Apple FY2024/FY2025 fixture and the arithmetic the public Apple example shows.

Deterministic, offline tests. The figures were read from Apple's official Form 10-K PDFs; these
tests prove the fixture is internally consistent (every total adds up, every change rounds to the
percentage Apple printed) and that every number and quote names an official source and page.

``test_fixture_matches_the_official_pdfs`` re-reads the PDFs themselves when they are available
locally (set GAMBIT_APPLE_10K_DIR to a folder holding fy2024-10k.pdf and fy2025-10k.pdf, and have
pdftotext installed); otherwise it is skipped with the reason shown."""

from __future__ import annotations

import os
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from gambit.finance import apple_example as apple

DATA = apple.load()
TABLES = DATA["tables"]
OFFICIAL_HOSTS = ("https://s2.q4cdn.com/470004039/", "https://www.sec.gov/Archives/edgar/data/320193/")


# ---------------------------------------------------------------- the fixture adds up


def test_the_two_years_are_apples_fiscal_2024_and_2025_both_52_weeks():
    assert apple.BEFORE == "FY2024" and apple.AFTER == "FY2025"
    assert DATA["years"]["FY2024"]["ended"] == "2024-09-28" and DATA["years"]["FY2025"]["ended"] == "2025-09-27"
    assert {y["weeks"] for y in DATA["years"].values()} == {52}
    assert DATA["currency"] == "USD" and DATA["unit"] == "millions"


@pytest.mark.parametrize("year", ["FY2024", "FY2025"])
def test_products_and_services_add_up_to_total_net_sales(year):
    income = TABLES["income"]["rows"]
    assert income["products"][year] + income["services"][year] == income["total"][year]


@pytest.mark.parametrize("year", ["FY2024", "FY2025"])
def test_the_product_categories_add_up_to_products_and_all_categories_to_the_total(year):
    rows = TABLES["categories"]["rows"]
    products = sum(r[year] for r in rows.values() if r["kind"] == "products")
    assert products == TABLES["income"]["rows"]["products"][year]
    assert rows["services"][year] == TABLES["income"]["rows"]["services"][year]
    assert sum(r[year] for r in rows.values()) == TABLES["categories"]["total"][year] == TABLES["income"]["rows"]["total"][year]


@pytest.mark.parametrize("year", ["FY2024", "FY2025"])
def test_the_regions_add_up_to_total_net_sales(year):
    rows = TABLES["segments"]["rows"]
    assert sum(r[year] for r in rows.values()) == TABLES["segments"]["total"][year] == TABLES["income"]["rows"]["total"][year]


@pytest.mark.parametrize("table", ["categories", "segments"])
def test_every_computed_change_rounds_to_the_percentage_apple_printed(table):
    for key, row in TABLES[table]["rows"].items():
        change = apple.change(table, key)
        assert apple.whole_percent(change.pct_exact) == row["printed_change_pct"], key
    total = TABLES[table]["total"]
    assert apple.whole_percent(apple.Change("Total", total["FY2024"], total["FY2025"]).pct_exact) == total["printed_change_pct"]


@pytest.mark.parametrize("line", ["products", "services", "total"])
def test_gross_margin_percentages_match_the_dollar_figures(line):
    pct = TABLES["gross_margin_pct"]["rows"][line]
    dollars = TABLES["gross_margin_pct"]["gross_margin_dollars"]
    income = TABLES["income"]["rows"]
    for year in ("FY2024", "FY2025"):
        margin = income["gross_margin"][year] if line == "total" else dollars[line][year]
        assert apple.share(margin, income[line][year]) == Decimal(str(pct[year])), (line, year)
    for year in ("FY2024", "FY2025"):
        assert dollars["products"][year] + dollars["services"][year] == income["gross_margin"][year]


# ---------------------------------------------------------------- the arithmetic the example shows


def test_revenue_grew_25126_million_or_6_point_4_percent():
    growth = apple.change("income", "total")
    assert (growth.before, growth.after, growth.diff) == (391_035, 416_161, 25_126)
    assert growth.pct == Decimal("6.4") and growth.grew


def test_services_grew_faster_and_added_more_dollars_than_products():
    products, services = apple.change("income", "products"), apple.change("income", "services")
    assert products.pct == Decimal("4.1") and services.pct == Decimal("13.5")
    assert services.diff == 12_989 and products.diff == 12_137 and services.diff > products.diff


def test_products_are_about_three_quarters_of_revenue():
    income = TABLES["income"]["rows"]
    assert apple.share(income["products"]["FY2025"], income["total"]["FY2025"]) == Decimal("73.8")
    assert apple.share(income["services"]["FY2025"], income["total"]["FY2025"]) == Decimal("26.2")
    assert apple.share(income["products"]["FY2024"], income["total"]["FY2024"]) == Decimal("75.4")


def test_services_changed_most_by_both_measures_and_only_wearables_shrank():
    changes = {key: apple.change("categories", key) for key in TABLES["categories"]["rows"]}
    assert max(changes, key=lambda k: changes[k].pct_exact) == "services"
    assert max(changes, key=lambda k: changes[k].diff) == "services"
    assert [k for k, c in changes.items() if c.diff < 0] == ["wearables"]
    assert [c.pct for c in apple.ranked_changes("categories")] == [
        Decimal("13.5"), Decimal("12.4"), Decimal("5.0"), Decimal("4.2"), Decimal("-3.6")]


def test_net_income_comparison_carries_the_2024_tax_charge_caveat():
    profit = apple.change("income", "net_income")
    assert (profit.before, profit.after, profit.pct) == (93_736, 112_010, Decimal("19.5"))
    assert "$10.2 billion" in DATA["quotes"]["tax_charge_2024"]["text"]


def test_percentages_round_half_up_not_to_even():
    assert apple.one_decimal(Decimal("0.25")) == Decimal("0.3")
    assert apple.whole_percent(Decimal("12.5")) == 13 and apple.whole_percent(Decimal("-3.5")) == -4


def test_money_is_written_for_people_with_the_exact_figure_kept():
    assert apple.billions(416_161) == "$416.2 billion"
    assert apple.billions(25_126) == "$25.1 billion"
    assert apple.billions(-1_319) == "-$1.3 billion"
    assert apple.millions(416_161) == "$416,161 million"


# ---------------------------------------------------------------- every figure names its source


def test_every_table_and_quote_cites_an_official_document_and_a_page():
    for name, item in [*TABLES.items(), *DATA["quotes"].items()]:
        cite = apple.cite(item)
        assert cite.page > 0 and cite.title.startswith("Apple Inc. Form 10-K"), name
        assert cite.pdf_url.startswith(OFFICIAL_HOSTS[0]) and cite.sec_url.startswith(OFFICIAL_HOSTS[1]), name
        assert cite.label.endswith(f"page {cite.page}"), name


def test_quotes_are_short_enough_to_quote():
    for name, quote in DATA["quotes"].items():
        assert len(quote["text"].split()) <= 30, name


# ---------------------------------------------------------------- optional: re-read the PDFs


PDF_DIR = os.environ.get("GAMBIT_APPLE_10K_DIR")
PDFTOTEXT = shutil.which("pdftotext")


@pytest.mark.skipif(not PDF_DIR or not PDFTOTEXT, reason="set GAMBIT_APPLE_10K_DIR (with the two 10-K PDFs) and install pdftotext to re-verify against the PDFs")
def test_fixture_matches_the_official_pdfs():
    def page_text(doc, page):
        pdf = Path(PDF_DIR) / ("fy2025-10k.pdf" if doc == "fy2025_10k" else "fy2024-10k.pdf")
        text = subprocess.run([PDFTOTEXT, "-raw", "-f", str(page + 3), "-l", str(page + 3), str(pdf), "-"],
                              capture_output=True, text=True, check=True).stdout
        assert f"Form 10-K | {page}" in text, (doc, page)  # the printed page number is the one cited
        return " ".join(text.split())

    def money(n):
        return f"{n:,}"

    for table in ("categories", "segments"):
        spec = TABLES[table]
        text = page_text(spec["source"], spec["page"])
        for row in spec["rows"].values():
            label = row["label"] + (" (1)" if row["label"] == "Services" else "")
            pct = "--" if row["printed_change_pct"] == 0 else (f"({-row['printed_change_pct']})" if row["printed_change_pct"] < 0 else str(row["printed_change_pct"]))
            assert f"{label} " in text and money(row["FY2025"]) in text and money(row["FY2024"]) in text, row
            assert f"{money(row['FY2025'])} {pct} %" in text, row
        older = page_text(spec["also_in"]["source"], spec["also_in"]["page"])
        for row in spec["rows"].values():
            assert money(row["FY2024"]) in older, row
    income = page_text("fy2025_10k", 29)
    for key in ("products", "services", "total", "gross_margin", "operating_income", "net_income"):
        row = TABLES["income"]["rows"][key]
        assert f"{money(row['FY2025'])}" in income and f"{money(row['FY2024'])}" in income, key
    margins = page_text("fy2025_10k", 24)
    for row in TABLES["gross_margin_pct"]["rows"].values():
        assert f"{row['FY2025']}% {row['FY2024']}%" in margins, row
    for name, quote in DATA["quotes"].items():
        assert quote["text"] in page_text(quote["source"], quote["page"]), name
