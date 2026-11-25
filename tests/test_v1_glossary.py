"""V1 foundation 2A.2: a plain-English glossary of the terms on the report and the six-area page.

Fixed written text (no AI, no network), opened by tap, click or keyboard through <details>/<summary> (works without
JavaScript), the same text on hover (title). Every term a page mentions has its explanation on that page; every
entry names a label the pages really show. Synthetic statements only."""

from __future__ import annotations

import html as htmllib
import io
import re

import pytest
from insights_support import DECLINING, NO_COGS
from test_financial_upload_web import FinEnv, text
from test_sales_web import SQUARE, check_of, overview_id

from gambit.books.metrics import FORMULAS
from gambit.insights.glossary import GLOSSARY, lookup, terms_in
from gambit.insights.viewmodel import KPI_SPECS

# Entries only shown when a finding or partial report cites that engine figure; each is an engine formula label, so a
# calculation table or a "Figures Solwise could calculate" row shows it whenever the engine produces it.
ENGINE_LABELS = {f.label for f in FORMULAS.values()} | {label for _, label in KPI_SPECS}


def test_a_label_is_matched_to_the_longest_term_on_a_word_boundary():
    assert lookup("Net revenue (2024-01-01 to 2024-12-31)")["term"] == "Net revenue"
    assert lookup("Net revenue change (%)")["term"] == "Net revenue change (%)"
    assert lookup("Net revenue change")["term"] == "Net revenue change"
    assert lookup("net margin")["term"] == "Net margin"
    assert lookup("Marketing spend as a share of net revenue")["term"] == "Marketing spend"
    assert lookup("Discounts given")["term"] == "Discounts" and lookup("Average price: Latte")["term"] == "Average price"
    assert lookup("Net revenues") is None and lookup("Payroll") is None and lookup(None) is None


def test_every_engine_figure_and_summary_card_label_has_an_explanation():
    for label in sorted(ENGINE_LABELS):
        assert lookup(label) is not None, label


def test_explanations_are_fixed_plain_text_with_no_figures():
    for term, explanation in GLOSSARY.items():
        assert explanation.strip() and explanation.endswith("."), term
        assert not re.search(r"\d|[$£€<>]", explanation), term  # no example amount could be read as the owner's
    assert terms_in(["Net profit fell"]) == terms_in(["Net profit fell"])  # same text, same list


def test_a_page_list_is_complete_including_terms_inside_explanations():
    found = {g["term"] for g in terms_in(["Gross margin fell"])}
    assert {"Gross margin", "Gross profit", "Net revenue", "Cost of goods sold"} <= found  # gross profit's own words


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def visible_text(page: str) -> str:
    body = page.split("<main", 1)[1] if "<main" in page else page
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)\b.*?</\1>", " ", body, flags=re.S)))


def explained_on(page: str) -> dict[str, str]:
    return {htmllib.unescape(t): htmllib.unescape(x)
            for t, x in re.findall(r"<dt>([^<]+)</dt><dd>([^<]+)</dd>", page.split('class="fin-glossary"', 1)[-1])}


def assert_every_mentioned_term_is_explained(page: str, *, may_have_none: bool = False) -> set[str]:
    words = visible_text(page)
    explained = explained_on(page)
    mentioned = {term for term in GLOSSARY if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", words, re.IGNORECASE)}
    assert mentioned or may_have_none, "no glossary term on the page"
    for term in mentioned:
        assert explained.get(term) == GLOSSARY[term], term
    return mentioned


def inline_terms(page: str) -> set[str]:
    """The glossary terms of the labels shown as tap-to-open terms."""
    labels = re.findall(r'<details class="term"><summary title="[^"]*">([^<]+)</summary>', page)
    return {lookup(htmllib.unescape(label))["term"] for label in labels}


def add_sales(env, client):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(SQUARE), "sales.csv")}
    url = check_of(client.post("/financials/upload", data=form, content_type="multipart/form-data"))
    return overview_id(client.post(url + "/analyse", data={"csrf": env.csrf(client)}))


def test_the_report_explains_every_term_it_mentions_and_labels_open_without_javascript(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    page = text(alice.get(f"/financials/reports/{report_id}"))
    assert_every_mentioned_term_is_explained(page)
    kpis = re.findall(r'<div class="kpi-label">(.*?)</div>', page, flags=re.S)
    assert len(kpis) == len(KPI_SPECS)
    for label in kpis:  # every summary card label is a tap-to-open term with its hover text
        assert label.startswith('<details class="term"><summary title="'), label
        term = re.search(r"<summary[^>]*>([^<]+)</summary>", label).group(1)
        assert htmllib.unescape(re.search(r'title="([^"]*)"', label).group(1)) == lookup(htmllib.unescape(term))["text"]
    calc_rows = re.findall(r'<caption class="quiet">Calculations</caption>.*?<tbody>(.*?)</tbody>', page, flags=re.S)
    labels = [cell for rows in calc_rows for cell in re.findall(r'<tr><th scope="row">(.*?)</th>', rows, flags=re.S)]
    assert labels
    for cell in labels:  # every figure in an evidence table opens its explanation too
        assert cell.startswith('<details class="term">'), cell[:120]
    assert "<script" not in page.split('id="fin-words-title"', 1)[1].split("</section>", 1)[0]
    assert env.model.calls == []  # GET never calls a model


def test_the_explanations_are_the_same_on_every_visit(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    first, second = (text(alice.get(f"/financials/reports/{report_id}")) for _ in range(2))
    assert explained_on(first) == explained_on(second) and inline_terms(first) == inline_terms(second)


def test_a_partial_report_explains_its_known_figures_and_missing_lines(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, NO_COGS))
    page = text(alice.get(f"/financials/reports/{report_id}"))
    mentioned = assert_every_mentioned_term_is_explained(page)
    assert "Cost of goods sold" in mentioned


def test_the_six_area_page_explains_its_terms_and_every_entry_is_used(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    add_sales(env, alice)
    tabs = [text(alice.get(f"/dashboard?tab={key}")) for key in
            ("overview", "revenue", "marketing", "customers", "efficiency", "busy", "pricing")]  # every dashboard tab
    # A tab may mention no glossary word (2026-10-16: each tab's guide holds only its own words); the dashboard as a whole must.
    mentioned = set().union(*(assert_every_mentioned_term_is_explained(page, may_have_none=True) for page in tabs))
    assert mentioned
    shown = set().union(*(inline_terms(page) for page in tabs))
    assert {"Net sales", "Repeat customers", "Marketing spend", "Gross margin"} <= shown
    assert env.model.calls == []
    partial = env.report_id(env.upload(alice, NO_COGS))
    used = mentioned | shown
    for rid in (report_id, partial):
        page = text(alice.get(f"/financials/reports/{rid}"))
        used |= inline_terms(page) | set(explained_on(page))
    unused = set(GLOSSARY) - used
    # Anything not met on these pages must be an engine figure label (shown whenever the engine produces it).
    assert all(any(label.casefold().startswith(term.casefold()) for label in ENGINE_LABELS) for term in unused), unused
