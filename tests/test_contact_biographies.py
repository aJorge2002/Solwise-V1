"""Fictional short staff bios, ambiguous prose and empty pages."""
import pytest
from test_contact_discovery import ROOT, check
from gambit.outreach.contacts import review
from gambit.outreach.htmlparse import parse


@pytest.mark.parametrize("line, name, title", [
    ("Our founder, Ana Lee, opened the practice.", "Ana Lee", "Founder"),
    ("We started small. Ada Hill, owner of Orchard, grew the team.", "Ada Hill", "Owner"),
    ("Lee West is our Office Manager, and welcomes visitors.", "Lee West", "Office Manager"),
    ("Dr. Kim Park DDS / Owner", "Kim Park", "Owner"),
    ("\ufffd Jo Lee ( Studio Owner )", "Jo Lee", "Studio Owner"),
    ("\u2014 Fran West, Founder", "Fran West", "Founder"),
    ("After returning home, owner Tom Hill opened our store.", "Tom Hill", "Owner"),
])
def test_public_biographies_keep_the_role_separate_from_an_inbox(line, name, title):
    rows = check(f"<p>{line}</p><p>contact@orchard.test</p>")
    assert [(r["name"], r["title"], r["email"]) for r in rows if r["name"]] == [(name, title, "")]


@pytest.mark.parametrize("line", [
    "A former owner, Ana Lee, retired last year.", "Our founder, Ken Hill, retired in 2018.",
    "Contact our office manager today.", "Owner Portal Login", "Owner FAQ Center",
    "Client testimonial: Mia Green, owner of another business, recommends us.",
    "We interviewed John Reed, owner of the restaurant.",
    "The previous owner Tom Hill opened the store.", "The late John Hill, Founder",
    "Each pet owner John Hill serves has a story.", "Visit Office Manager Jobs",
    "Customer review from our founder, Ana Lee, in 2001.", "Our founder, Sam Lee, left the company.",
])
def test_biography_ambiguity(line):
    assert not any(r["name"] for r in check(line))


def test_empty_site_is_distinguished_from_no_email():
    empty = review([parse(ROOT, '<div id="app"></div><script>load()</script>')], "Orchard", "IT")
    assert empty["unreadable"] and not empty["contacts"]
    assert not review([parse(ROOT, "<p>We are open.</p>")], "Orchard", "IT")["unreadable"]


def test_use_existing_phone_reader_when_there_is_no_tel_link():
    page = parse(ROOT, "<p>Call (503) 555-0111</p>")
    assert review([page], "Orchard", "IT")["phone"] == {"number": "(503) 555-0111", "url": ROOT}
    fax = parse(ROOT, "<p>Fax: (503) 555-0111</p>")
    assert not review([fax], "Orchard", "IT")["phone"]
