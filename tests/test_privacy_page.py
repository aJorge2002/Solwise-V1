"""2026-10-12 (owner: "privacy page only"): a plain privacy page, public, linked from every footer, stating what
Solwise actually stores, for how long, what goes to the AI provider, the cookie, and how to get data deleted."""

from __future__ import annotations

import pytest
from test_financial_upload_web import FinEnv, text


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def test_the_privacy_page_is_public_with_accounts_on_and_off(tmp_path):
    for accounts in (True, False):
        page = FinEnv(tmp_path / str(accounts), accounts=accounts).app.test_client().get("/privacy")
        assert page.status_code == 200, accounts
        assert "Privacy" in text(page)


def test_it_states_what_is_stored_how_long_and_what_the_ai_sees(env):
    body = text(env.app.test_client().get("/privacy"))
    for words in (
        "15 minutes",                       # the uploaded file is held, then deleted
        "never written to disk",            # the original file itself
        "until you delete",                 # saved results
        "Customer names",                   # kept for the owner only, deletable
        "phone numbers",                    # contact details dropped at upload
        "Groq",                             # the AI provider, named
        "Never your file, a text cell, a customer name or your email",
        "gambit_session",                   # the one cookie
        "Supabase",                         # where sign-in lives
        "Cloudflare",                       # what carries the traffic
        "Delete",                           # how to remove data
        "last 20 questions and answers",    # D4: the report chat's storage, owner-only
        "until you delete the report or clear the conversation",
        "your question and the calculated figures it needs",  # what the chat sends to Groq
        "Clear conversation",
    ):
        assert words in body, words


def test_the_contact_line_uses_the_configured_address_or_says_how_to_reach_us(tmp_path):
    plain = text(FinEnv(tmp_path / "a").app.test_client().get("/privacy"))
    assert "with your beta invitation" in plain
    set_ = FinEnv(tmp_path / "b", extra_env={"GAMBIT_PRIVACY_CONTACT": "privacy@solwise.org"})
    assert "privacy@solwise.org" in text(set_.app.test_client().get("/privacy"))


@pytest.mark.parametrize("path", ["/", "/login", "/about"])
def test_public_pages_link_to_it(env, path):
    assert 'href="/privacy"' in text(env.app.test_client().get(path)), path


def test_signed_in_pages_link_to_it(env):
    alice = env.signed_in("alice@test.co")
    for path in ("/workspace", "/financials", "/areas"):
        assert 'href="/privacy"' in text(alice.get(path)), path
