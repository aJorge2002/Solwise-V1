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


@pytest.mark.parametrize("path", ["/terms", "/privacy"])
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


def test_the_data_page_is_about_uploaded_files(client):
    body = " ".join(text(client.get("/your-data")).split())
    for words in ("What happens to your files", "up to 15 minutes", "Amazon Web Services in Oregon", "keeps the last 14",
                  "permitted agency members", "Your uploaded financial file itself is never sent", "Delete all my data"):
        assert words in body, words
    assert "TODO" not in body                       # owner TODOs live in a template comment, never on the page
    assert body.index("How to delete it") < body.index("Public business listings")


@pytest.mark.parametrize("path", ["/", "/pricing", "/terms", "/get-started/q/1", "/get-started/example"])
def test_unrelated_public_pages_do_not_surface_provider_level_listing_copy(client, path):
    body = client.get(path).get_data(as_text=True)
    assert "OpenStreetMap" not in body and "Business listings" not in body and "business listings" not in body


def test_privacy_page_names_the_listing_sources_the_live_lead_finder_uses(client):
    body = client.get("/privacy").get_data(as_text=True)
    assert "OpenStreetMap" in body and "Google Places" in body
