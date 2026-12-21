"""The quote shown as proof that a business fits the offer (2026-12-21). Every junk line below was shown as proof on a
live search: a cookie notice for website design, "see how it works" for an AI workspace."""

from __future__ import annotations

import pytest

from gambit.outreach.htmlparse import parse
from gambit.outreach.needs import offer_match

AI = "AI workspace for finding clients and writing outreach"


def match(service, line):
    return offer_match([parse("https://a.example/", f"<h1>Us</h1><p>{line}</p>")], service)


@pytest.mark.parametrize("service, line", [
    ("website design", "We use cookies to analyze website traffic and optimize your website experience."),
    ("website design", "Website Privacy Policy Website Terms of Service"),
    ("website design", "Our process is designed to identify the right problem and the right solution."),
    ("website design", "Roof designs in this region must meet strict structural requirements for snow load."),
    ("website design", "104th Avenue Peoria, AZ 85383 Office: 602-348-6559 Email: info@roof.example Website: roof.example design"),
    ("website design", "Vision Impaired Mode Enhances website's visuals design Seizure Safe Profile ADHD Friendly Mode Focused"),
    ("website design", "We offer website design and hosting to businesses of every size."),   # they sell it themselves
    ("website design", "Our team specializes in website design, SEO and branding."),
    (AI, "FormAlloy works with aerospace, defense, energy, and industrial manufacturing companies."),
    (AI, "Take a look at how our process works from first sketch to final crate."),
    (AI, "We are MBE/DBE/Federal/Public Works and Los Angeles-Preferred contractors."),
])
def test_junk_is_not_proof(service, line):
    assert match(service, line) == {}


@pytest.mark.parametrize("service, line", [
    ("website design", "We are planning a new website and a fresh design this spring."),
    ("label printers", "Our warehouse prints 4,000 labels a day."),
    ("commercial window cleaning", "Window cleaning for our four buildings is put out to bid each year."),
    ("AI receptionist and call answering", "We answer calls 7am to 5pm."),
    ("bookkeeping", "We are looking for a bookkeeper two days a week."),
])
def test_their_own_words_about_the_offer_are_proof(service, line):
    assert match(service, line)["quote"] == line


def test_a_word_many_businesses_use_is_not_proof_by_itself():
    """2026-12-21: "software for agencies" found "proof" in any sentence with the word software."""
    from gambit.outreach.htmlparse import parse
    from gambit.outreach.needs import offer_match
    page = parse("https://x.example/", "<p>Enterprise software testing is the cornerstone of Nolij.</p><p>Our forklift needs replacing.</p>")
    assert offer_match([page], "software for agencies and consultants") == {}
    assert offer_match([page], "forklifts")["quote"] == "Our forklift needs replacing."
