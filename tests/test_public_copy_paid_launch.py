"""2026-11-09: public copy caught up with the paid launch: no "free beta" Terms, a page description that matches the
brief-first home page, Privacy no longer dated to the beta, and About saying up front that business search is paused."""

from __future__ import annotations

import re

import pytest
from test_financial_upload_web import FinEnv, text


@pytest.fixture
def client(tmp_path):
    return FinEnv(tmp_path).app.test_client()


def _description(html: str) -> str:
    match = re.search(r'<meta name="description" content="([^"]*)"', html)
    assert match, "page has no description"
    return match.group(1)


@pytest.mark.parametrize("path", ["/terms", "/privacy", "/about"])
def test_public_pages_describe_the_brief_not_an_upload(client, path):
    description = _description(client.get(path).get_data(as_text=True))
    assert "Upload your profit and loss" not in description
    assert "starting point for your business" in description


def test_terms_cover_paid_plans_not_a_free_beta(client):
    page = client.get("/terms")
    body = " ".join(text(page).split())
    assert "The beta is free" not in body and "private beta" not in body
    for words in ("Plans and payment", "renews automatically", "You can cancel any time", "end of the period you paid for",
                  "never charged automatically"):
        assert words in body, words
    assert 'href="/pricing"' in page.get_data(as_text=True)


def test_privacy_is_not_dated_to_the_beta(client):
    body = text(client.get("/privacy"))
    assert "Written for the private beta" not in body and "four setup questions" not in body
    assert "During the beta" not in body


def test_about_says_business_search_is_paused_first(client):
    body = text(client.get("/about"))
    assert body.index("Business search is paused") < body.index("Where the data comes from")
    assert "your own answers and your own files" in body
