"""Offline tests for saved-HTML diagnostics. All pages are fictional files in tests/fixtures/html."""

from __future__ import annotations

import hashlib
import json
import re
import socket
from pathlib import Path

import pytest

from gambit.diagnostics.__main__ import main
from gambit.diagnostics.html_signals import MAX_HTML_BYTES, HtmlTooLargeError, analyze_html

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "html"
FIXTURE_NAMES = ["full_contact", "no_contact", "js_shell", "malformed_links", "structured_data_only"]
URL = "https://studio.example/"
SAVED_AT = "2026-10-01T09:00:00Z"
ALWAYS_UNKNOWN = {
    "scope_single_page",
    "link_targets_not_checked",
    "javascript_content_not_seen",
    "capture_not_verified",
    "impact_not_measured",
}
FORBIDDEN_CLAIMS = re.compile(
    r"\b(cac|roas|roi|conversion rate|revenue|profit|cost per lead|lost (customers|leads|sales))\b"
    r"|[$%€£]",
    re.IGNORECASE,
)


def load(name):
    return (FIXTURES / f"{name}.html").read_bytes()


def diagnose(name, url=URL, retrieved_at=SAVED_AT):
    return analyze_html(load(name), url=url, retrieved_at=retrieved_at, source_file=f"{name}.html")


def page(body="<p>Hello</p>", head='<meta name="viewport" content="width=device-width">'):
    return f"<!DOCTYPE html><html><head>{head}</head><body>{body}</body></html>".encode()


def facts_by_type(diagnosis):
    return {fact["signal_type"]: fact for fact in diagnosis["facts"]}


def unknown_topics(diagnosis):
    return {unknown["topic"] for unknown in diagnosis["unknowns"]}


# --- what each fixture shows ---


def test_full_contact_page_reports_each_channel():
    d = diagnose("full_contact", url="https://summitstudio.example/")
    facts = facts_by_type(d)
    assert set(facts) == {
        "contact_email_link",
        "contact_phone_link",
        "contact_page_link",
        "booking_link",
        "contact_form_present",
        "contact_in_structured_data",
        "social_profile_link",
    }
    assert facts["contact_email_link"]["details"]["domains"] == ["summitstudio.example"]
    assert facts["contact_page_link"]["evidence"][0]["excerpt"] == (
        '<a href="https://summitstudio.example/contact">Contact us</a>'
    )
    assert facts["booking_link"]["details"]["hosts"] == ["book.summitstudio.example"]
    assert facts["contact_in_structured_data"]["details"]["fields"] == ["email", "telephone"]
    assert d["hypotheses"] == []  # nothing here suggests a problem


def test_relative_links_are_resolved_against_the_page_address():
    d = analyze_html(page('<a href="contact">Get in touch</a>'), url="https://x.example/about/")
    excerpt = facts_by_type(d)["contact_page_link"]["evidence"][0]["excerpt"]
    assert excerpt == '<a href="https://x.example/about/contact">Get in touch</a>'


def test_only_business_social_pages_are_recorded():
    d = diagnose("full_contact", url="https://summitstudio.example/")
    fact = facts_by_type(d)["social_profile_link"]
    assert fact["details"]["platforms"] == ["instagram", "linkedin_company"]
    excerpts = " ".join(item["excerpt"] for item in fact["evidence"])
    assert "instagram.com/summitstudio_example" in excerpts
    assert "linkedin.com/company/summit-studio-example" in excerpts
    assert "/in/" not in json.dumps(d)  # a personal LinkedIn profile is never recorded


def test_page_without_contact_methods_gets_a_scoped_fact_and_hypotheses():
    d = diagnose("no_contact")
    facts = facts_by_type(d)
    assert set(facts) == {"no_visible_contact_method", "missing_viewport_meta"}
    absence = facts["no_visible_contact_method"]
    assert absence["uncertainty"] == "static_html_only"
    assert "this page" in absence["statement"]
    assert {h["supported_by"][0] for h in d["hypotheses"]} == {
        absence["id"],
        facts["missing_viewport_meta"]["id"],
    }
    assert "the business has no" not in json.dumps(d).lower()  # never a whole-business claim


def test_structured_data_counts_as_contact_information_but_values_are_not_stored():
    d = diagnose("structured_data_only")
    facts = facts_by_type(d)
    assert set(facts) == {"contact_in_structured_data"}
    assert facts["contact_in_structured_data"]["details"]["fields"] == [
        "contactPoint",
        "email",
        "telephone",
    ]
    text = json.dumps(d)
    assert "orders@" not in text and "0142" not in text


def test_unreadable_structured_data_is_reported_as_unknown():
    d = analyze_html(page('<script type="application/ld+json">{not json</script><p>Hi</p>'), url=URL)
    assert "structured_data_unparseable" in unknown_topics(d)


def test_forms_are_reported_but_never_tested():
    d = diagnose("full_contact")
    assert facts_by_type(d)["contact_form_present"]["uncertainty"] == "form_function_untested"
    assert "form_function_not_tested" in unknown_topics(d)

    search_only = analyze_html(page('<form><input type="search"></form>'), url=URL)
    assert "contact_form_present" not in facts_by_type(search_only)
    assert "form_function_not_tested" not in unknown_topics(search_only)


def test_links_are_never_claimed_to_work_or_fail():
    facts = facts_by_type(diagnose("full_contact"))
    for signal_type in ("contact_page_link", "booking_link", "social_profile_link"):
        assert facts[signal_type]["uncertainty"] == "link_target_untested"
    d = diagnose("full_contact")
    claims = " ".join(item["statement"] for item in d["facts"] + d["hypotheses"]).lower()
    for word in ("returned", "404", "broken", "unreachable", "works", "working"):
        assert word not in claims  # disclaimers live in unknowns; claims never say links work or fail


def test_malformed_contact_links_are_flagged_with_hedged_wording():
    d = diagnose("malformed_links")
    fact = facts_by_type(d)["malformed_contact_link"]
    assert fact["count"] == 3
    assert fact["uncertainty"] == "format_heuristic_only"
    assert fact["details"]["links"] == [
        {"kind": "phone", "digit_count": 5},
        {"kind": "phone", "digit_count": 0},
        {"kind": "email"},
    ]
    assert "do not look like" in fact["statement"]
    assert "no_visible_contact_method" not in facts_by_type(d)
    assert len(d["hypotheses"]) == 1
    assert "12345" not in json.dumps(d)


# --- JavaScript uncertainty ---


def test_javascript_shell_is_uncertain_not_a_missing_contact_claim():
    d = diagnose("js_shell")
    javascript = d["javascript_rendering"]
    assert javascript["suspected"] and javascript["strength"] == "strong"
    assert javascript["indicators"] == ["empty_app_root_container", "noscript_asks_for_javascript"]
    absence = facts_by_type(d)["no_visible_contact_method"]
    assert absence["uncertainty"] == "javascript_rendering_possible"
    assert d["hypotheses"] == []  # no conclusion drawn from a possibly unrendered page
    statement = next(u for u in d["unknowns"] if u["topic"] == "javascript_content_not_seen")
    assert "built by JavaScript" in statement["statement"]


def test_javascript_suspicion_does_not_rest_on_text_length():
    tiny_static = analyze_html(page("<p>Hi</p>"), url=URL)
    assert tiny_static["javascript_rendering"] == {
        "suspected": False,
        "strength": "none",
        "indicators": [],
    }
    assert len(tiny_static["hypotheses"]) == 1  # a short static page is still judged as static

    scripted = analyze_html(page('<script src="/a.js"></script><div class="x"></div>'), url=URL)
    assert scripted["javascript_rendering"]["strength"] == "weak"
    assert scripted["javascript_rendering"]["indicators"] == ["scripts_without_content_elements"]
    assert scripted["hypotheses"] == []


def test_a_fragment_is_treated_as_partial_and_draws_no_conclusion():
    d = analyze_html(b"<p>Just a snippet</p>", url=URL)
    facts = facts_by_type(d)
    assert "partial_html_document" in unknown_topics(d)
    assert "missing_viewport_meta" not in facts
    assert "partial_html_document" in facts["no_visible_contact_method"]["uncertainty"]
    assert d["hypotheses"] == []


# --- separation, provenance and privacy ---


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_facts_hypotheses_and_unknowns_stay_separate(name):
    d = diagnose(name)
    fact_ids = {fact["id"] for fact in d["facts"]}
    assert len(fact_ids) == len(d["facts"])
    for fact in d["facts"]:
        assert fact["evidence"] and all(item["excerpt"] for item in fact["evidence"])
    for hypothesis in d["hypotheses"]:
        assert hypothesis["label"] == "Unverified hypothesis"
        assert hypothesis["supported_by"] and set(hypothesis["supported_by"]) <= fact_ids
    assert not fact_ids & {hypothesis["id"] for hypothesis in d["hypotheses"]}
    assert ALWAYS_UNKNOWN <= unknown_topics(d)


def test_page_provenance_is_recorded_without_overclaiming():
    content = load("full_contact")
    d = analyze_html(
        content, url="https://summitstudio.example/?ref=a", retrieved_at=SAVED_AT, source_file="full_contact.html"
    )
    assert d["page"] == {
        "url": "https://summitstudio.example/?ref=a",
        "retrieved_at": SAVED_AT,
        "content_sha256": hashlib.sha256(content).hexdigest(),
        "size_bytes": len(content),
        "source_file": "full_contact.html",
        "scope": "single_saved_page",
        "provenance": "user_supplied_file",
        "fetched_by_gambit": False,
        "verified_by_gambit": False,
    }
    assert "capture_not_verified" in unknown_topics(d)


def test_capture_time_is_never_guessed():
    d = analyze_html(load("no_contact"), url=URL)
    assert d["page"]["retrieved_at"] is None
    assert "capture_time_unknown" in unknown_topics(d)


def test_no_unnecessary_personal_data_in_the_output():
    text = json.dumps(diagnose("full_contact", url="https://summitstudio.example/"))
    for private in ("jane.doe", "Jane", "frontdesk", "0199", "0100", "abc123", "token", "/in/"):
        assert private not in text
    assert "summitstudio.example" in text  # the business domain is kept


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_no_unsupported_marketing_claims(name):
    d = diagnose(name)
    statements = (
        [fact["statement"] for fact in d["facts"]]
        + [hypothesis["statement"] for hypothesis in d["hypotheses"]]
        + [unknown["statement"] for unknown in d["unknowns"]]
    )
    for statement in statements:
        assert not FORBIDDEN_CLAIMS.search(statement), statement


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_output_is_deterministic_and_json_compatible(name):
    first, second = diagnose(name), diagnose(name)
    assert first == second
    assert json.loads(json.dumps(first)) == first


# --- inputs and offline guarantee ---


def test_non_utf8_bytes_do_not_break_analysis():
    content = b"<html><head><meta name='viewport' content='x'></head><body><p>Caf\xe9</p></body></html>"
    d = analyze_html(content, url=URL)
    assert d["page"]["content_sha256"] == hashlib.sha256(content).hexdigest()


def test_oversized_page_is_rejected():
    with pytest.raises(HtmlTooLargeError):
        analyze_html(b"x" * (MAX_HTML_BYTES + 1), url=URL)


@pytest.mark.parametrize("bad_url", ["", "ftp://x.example/", "not a url", "https:///path"])
def test_page_address_must_be_an_http_address(bad_url):
    with pytest.raises(ValueError):
        analyze_html(page(), url=bad_url)


def test_timestamp_must_be_iso_8601():
    with pytest.raises(ValueError):
        analyze_html(page(), url=URL, retrieved_at="yesterday")


def test_analysis_needs_no_network(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    assert diagnose("full_contact")["facts"]


def test_command_line_prints_the_diagnosis(capsys):
    exit_code = main([str(FIXTURES / "no_contact.html"), "--url", URL, "--retrieved-at", SAVED_AT])
    printed = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert printed["page"]["source_file"] == "no_contact.html"
    assert printed == diagnose("no_contact")


def test_command_line_reports_unusable_input(capsys, tmp_path):
    assert main([str(tmp_path / "missing.html"), "--url", URL]) == 2
    assert main([str(FIXTURES / "no_contact.html"), "--url", "nope"]) == 2
    assert capsys.readouterr().err.count("error:") == 2
