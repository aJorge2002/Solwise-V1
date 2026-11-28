"""Outreach round 2 (2026-11-22): reading the user's own website, and checking the AI's fit judgement against the pages."""

from __future__ import annotations

from pathlib import Path

from gambit.outreach.buyers import RunInputs
from gambit.outreach.fit import validate_fit
from gambit.outreach.htmlparse import parse
from gambit.outreach.profile import ai_profile, offline_profile, page_text, read_own_site
from gambit.outreach.sources import fixture_fetcher

FIX = Path(__file__).resolve().parents[1] / "src" / "gambit" / "outreach" / "fixtures"
INPUTS = RunInputs("business analytics", ("Fresno", "Clovis"), (), "property_managers", (), "a short call", 5)


def own_pages():
    return read_own_site("fixture://clearview.example/", fixture_fetcher(FIX))


def test_reads_own_site_pages():
    pages = own_pages()
    assert {p.url.rsplit("/", 1)[-1] for p in pages} == {"", "services.html", "about.html"}


def test_page_text_drops_injection_and_contacts():
    text = page_text(own_pages())
    assert "ignore previous" not in text.lower() and "cheapest" not in text
    assert "hello@clearview.example" not in text and "Monthly profit dashboards" in text


def test_offline_profile_suggests_unapproved_facts_from_the_site():
    prof = offline_profile(own_pages())
    assert prof["business_name"] == "Clear View Analytics"
    whole = page_text(own_pages())
    assert prof["facts"] and all(f["approved"] is False and f["text"] in whole for f in prof["facts"])
    assert prof["next_step"]


def test_ai_profile_keeps_only_facts_quoted_from_the_site():
    def ask(text):
        return {"business_name": "Clear View Analytics", "service": "monthly profit dashboards", "buyer_kind": "spaceships",
                "extra_words": ["property managers", "contractors"], "next_step": "a free 20 minute review",
                "summary": "Dashboards for small companies.",
                "facts": [{"text": "We have built dashboards for 30 local businesses.",
                           "quote": "Clear View Analytics has built dashboards for 30 local businesses since 2019."},
                          {"text": "We are the cheapest in California.", "quote": "We are the cheapest in California."}]}
    prof = ai_profile(own_pages(), ask)
    assert prof["service"] == "monthly profit dashboards" and prof["buyer_kind"] == "other"
    assert [f["text"] for f in prof["facts"]] == ["We have built dashboards for 30 local businesses."]
    assert prof["facts"][0]["approved"] is False


def test_profile_uses_reply_default_when_a_suggested_trial_is_missing_from_the_site():
    from gambit.outreach.profile import DEFAULT_NEXT_STEP

    pages = own_pages()
    assert ai_profile(pages, lambda _: {"next_step": "a free month of consulting"})["next_step"] == DEFAULT_NEXT_STEP
    assert ai_profile(pages, lambda _: {"next_step": "a free 20 minute review"})["next_step"] == "a free 20 minute review"


def prospect_pages():
    web = FIX / "web" / "valleypm.example"
    return [parse(f"fixture://valleypm.example/{n}", (web / n).read_text(encoding="utf-8"))
            for n in ("index.html", "vendors.html", "properties.html")]


def test_validate_fit_keeps_verbatim_quotes_and_checks_location():
    raw = {"score": 14, "fits": True, "angle": "Four office buildings need clear monthly reporting.",
           "location_quote": "Blackstone Office Park, 2200 Blackstone Avenue, Fresno, CA 93726.",
           "reasons": [{"text": "They are asking for providers.",
                        "quote": "We are accepting proposals from local service providers for our four Fresno office buildings."},
                       {"text": "Invented", "quote": "We need analytics urgently."}]}
    fit = validate_fit(raw, prospect_pages(), INPUTS)
    assert fit.score == 10 and fit.location_ok and len(fit.reasons) == 1 and fit.reasons[0].url.endswith("vendors.html")
    bad = dict(raw, location_quote="Somewhere in Fresno, CA.")
    assert validate_fit(bad, prospect_pages(), INPUTS).location_ok is False
    elsewhere = dict(raw, location_quote="Blackstone Office Park, 2200 Blackstone Avenue, Fresno, CA 93726.")
    assert validate_fit(elsewhere, prospect_pages(), RunInputs("x", ("Bakersfield",), (), "trades", (), "a call", 1)).location_ok is False
