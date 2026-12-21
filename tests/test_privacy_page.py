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
        "Your file itself is never sent",   # accuracy milestone: text from it is, as each line above says
        "gambit_session",                   # the one cookie
        "Supabase",                         # where sign-in lives
        "Cloudflare",                       # what carries the traffic
        "Amazon Web Services in Oregon",    # 2026-10-18: where the server runs (was the owner's PC)
        "gone from backups within 14 days", # nightly backups keep deleted data this long
        "Delete",                           # how to remove data
        "last 20 questions and answers",    # D4: the report chat's storage, owner-only
        "until you delete the report or clear the conversation",
        "your question and the calculated figures it needs",  # what the chat sends to Groq
        "Clear conversation",
    ):
        assert words in body, words


def test_it_says_the_cells_of_a_saved_report_are_kept_without_contact_details(env):
    """Zero-input Task 7 (owner decision 2026-10-15): sources.db keeps the cells so the owner can change how a file was read."""
    body = text(env.app.test_client().get("/privacy"))
    assert ("The cells of each file you saved a report from (contact details removed), so you can change how it was read. "
            "Deleted when you delete the report.") in body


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
    for path in ("/workspace", "/financials", "/dashboard"):
        assert 'href="/privacy"' in text(alice.get(path)), path


# ---------------------------------------------------------------- accuracy milestone (2026-10-13): promises match what is sent


STALE = ("No AI is used on balance sheets", "Never your file, a text cell", "by two independent checks",
         "sees only your question, never your files", "Every file is checked twice")


def test_no_page_promises_what_the_code_does_not_do(env):
    """The audit (BUSINESS-THREAD S018) found each of these false against the code: balance sheets do get an AI second check,
    expense group names and masked rows are text cells, the AI check sees Python-selected rows, and Sol can send figures."""
    alice = env.signed_in("alice@test.co")
    pages = [text(env.app.test_client().get(p)) for p in ("/privacy", "/files", "/help")]
    pages.append(open("src/gambit/web/templates/_chat_panel.html", encoding="utf-8").read())
    pages.append(open("src/gambit/web/templates/_review_panel.html", encoding="utf-8").read())
    pages.append(text(alice.get("/workspace")))
    for page in pages:
        for words in STALE:
            assert words not in page, words


def test_the_privacy_page_says_typed_questions_are_sent_as_typed_and_masking_has_limits(env):
    body = text(env.app.test_client().get("/privacy"))
    assert "sent as you type it" in body and "not every name" in body
    assert "balance sheet" in body.split("For the second check", 1)[1].split("</li>", 1)[0]


def test_public_trust_pages_disclose_the_live_agency_product_and_its_providers(env):
    privacy = text(env.app.test_client().get("/privacy"))
    terms = text(env.app.test_client().get("/terms"))
    about = text(env.app.test_client().get("/your-data"))   # the data page (was /about until 2026-12-08)

    for words in (
        "agency and client records",
        "customer messages",
        "Anthropic",
        "Twilio",
        "Amazon Web Services",
        "Retell",
        "Google",
        "Stripe",
        "recordings",
    ):
        assert words in privacy, words

    assert "lead finder" in terms
    assert "AI agents" in terms
    assert "customer communications" in terms
    assert "business listings" in about
    assert "search is switched off" not in about


def test_trust_pages_identify_the_current_revision_without_a_draft_marker(env):
    for path, day in (("/your-data", "27 November"), ("/privacy", "28 November"), ("/terms", "21 December")):   # terms: refunds, trial, law (2026-12-09); one plan (2026-12-21)
        body = text(env.app.test_client().get(path))
        assert f"{day} 2026" in body, path
        assert "review before public release" not in body, path


def test_it_states_google_limited_use_for_app_verification(env):
    # 2026-11-28: Google's sensitive-scope review (gmail.send, calendar.events) needs this disclosure on the privacy page.
    body = text(env.app.test_client().get("/privacy"))
    assert "Google API Services User Data Policy" in body
    assert "Limited Use requirements" in body
    assert "never to read it" in body
