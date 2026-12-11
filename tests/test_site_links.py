"""Agents and Sol answers may send links to the business's own website (2026-12-11, owner: "If a client asks for site
link, I'd want them to have it"). Only the website saved on the client: any page on that host, with or without www.;
every other link, bare web address or email address is still held."""

from __future__ import annotations

import pytest

from gambit.automations import agents
from gambit.messaging import ai_replies
from gambit.messaging.ai_replies import held_link, on_site, site_host, site_url


def test_site_host_and_url():
    assert site_host("https://www.Solwise.org/") == "solwise.org" and site_host("solwise.org") == "solwise.org"
    assert site_host("") == "" and site_url("solwise.org") == "https://solwise.org" and site_url("") == ""


@pytest.mark.parametrize("found", ["https://solwise.org", "https://solwise.org/pricing.", "http://www.solwise.org/report/new",
                                   "solwise.org", "solwise.org/signup", "www.solwise.org"])
def test_pages_on_the_website_are_allowed(found):
    assert on_site(found, "solwise.org")
    assert held_link(f"Sign up here: {found}", [], "solwise.org") == ""


@pytest.mark.parametrize("text", ["Go to https://solwise.org.evil.example/x", "See evil-solwise.org", "Try https://user@solwise.org",
                                  "Visit https://solwise.org:8080/", "Write to adrian@solwise.org", "Go to https://bit.ly/abc",
                                  "Our site solwise.org and theirs example.com"])
def test_everything_else_is_still_held(text):
    assert held_link(text, [], "solwise.org") != ""


def test_with_no_website_nothing_changes():
    assert held_link("See solwise.org", [], "") == "web address"
    assert held_link("Book: https://b.example/x", ["https://b.example/x"], "") == ""


def test_the_agent_check_lets_the_website_through_and_holds_others():
    ok = {"message": "Hi {first_name}, you can start your trial at https://solwise.org/signup", "subject": "Your trial"}
    assert agents._check(ok, "email", ["", ""], "https://solwise.org")[0].endswith("/signup")
    with pytest.raises(agents._Skip):
        agents._check(ok, "email", ["", ""], "")
    with pytest.raises(agents._Skip):
        agents._check({"message": "See https://other.example", "subject": "Hi"}, "email", ["", ""], "solwise.org")


def test_sol_answers_check_lets_the_website_through():
    assert ai_replies._check_reply({"reply": "Here it is: solwise.org/report/new"}, "", "solwise.org")[0].startswith("Here")
    with pytest.raises(ai_replies._Handover):
        ai_replies._check_reply({"reply": "Here it is: solwise.org"}, "", "")


def test_both_prompts_tell_claude_the_website_link():
    client = {"name": "Solwise", "website": "solwise.org"}
    content = agents._content(client, "", "Say hi.", "email", [], [], [], "", "")
    assert "Website link: https://solwise.org" in content
    settings = {"tone": "", "knows": ""}
    assert "Website link: https://solwise.org" in ai_replies._content(client, settings, "sms", [], [], "", [])
    assert "Website link: none" in agents._content({"name": "B", "website": ""}, "", "Say hi.", "email", [], [], [], "", "")
