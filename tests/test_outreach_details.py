"""Prospect details (2026-11-23, owner: "find the number and address ... do not leave empty areas"): free first from the
business's own pages and the map, then a paid search gap fill accepted only when a cited source names the business."""

from __future__ import annotations

import json

from gambit.outreach.details import NOT_PUBLISHED_CHECKED, Details, apply_gap_fill, free_details, normalize_phone
from gambit.outreach.htmlparse import parse
from gambit.outreach.sources import Candidate

CAND = Candidate("Valley Oak Property Group", "https://valleyoak.example", "openstreetmap")


def page(body, url="https://valleyoak.example/contact"):
    return parse(url, f"<html><head><title>Contact</title></head><body>{body}</body></html>")


def test_jsonld_business_gives_phone_and_address():
    data = {"@context": "https://schema.org", "@type": "LocalBusiness", "name": "Valley Oak", "telephone": "+1 559-555-0199",
            "address": {"@type": "PostalAddress", "streetAddress": "100 Oak Street", "addressLocality": "Fresno",
                        "addressRegion": "CA", "postalCode": "93721"}}
    p = page(f'<script type="application/ld+json">{json.dumps(data)}</script><p>Welcome.</p>')
    d = free_details([p], CAND)
    assert [c.value for c in d.phones] == ["(559) 555-0199"] and d.phones[0].label == "Main"
    assert d.addresses[0].value == "100 Oak Street, Fresno, CA 93721" and d.addresses[0].source_url == p.url
    assert d.addresses[0].how == "their website" and d.missing() == []


def test_jsonld_in_a_graph_and_broken_json_is_ignored():
    good = {"@graph": [{"@type": "WebSite"}, {"@type": "Organization", "telephone": "559.555.0100"}]}
    p = page('<script type="application/ld+json">{not json</script>'
             f'<script type="application/ld+json">{json.dumps(good)}</script>')
    assert [c.value for c in free_details([p], CAND).phones] == ["(559) 555-0100"]


def test_tel_link_gives_phone():
    d = free_details([page('<p>Call us: <a href="tel:+15595550199">Call now</a></p>')], CAND)
    assert [c.value for c in d.phones] == ["(559) 555-0199"]


def test_contact_page_text_gives_phone_and_address():
    d = free_details([page("<p>Visit us at 2450 West Shaw Avenue, Suite 101, Fresno, CA 93711.</p><p>Phone (559) 555-0123</p>")],
                     CAND)
    assert d.addresses[0].value.startswith("2450 West Shaw Avenue") and d.addresses[0].value.endswith("Fresno, CA 93711")
    assert [c.value for c in d.phones] == ["(559) 555-0123"]


def test_map_record_fills_what_the_site_lacks():
    cand = Candidate("Valley Oak Property Group", "https://valleyoak.example", "openstreetmap", phone="+1 559 555 0177",
                     address="100 Oak Street, Fresno, CA 93721")
    d = free_details([page("<p>Hello.</p>")], cand)
    assert d.phones[0].value == "(559) 555-0177" and d.phones[0].how == "OpenStreetMap"
    assert d.addresses[0].value == "100 Oak Street, Fresno, CA 93721" and d.addresses[0].how == "OpenStreetMap"


def test_two_locations_are_labelled():
    d = free_details([page("<p>Fresno office: (559) 555-0101, 100 Oak Street, Fresno, CA 93721.</p>"
                           "<p>Clovis office: (559) 555-0102, 50 Pollasky Avenue, Clovis, CA 93612.</p>")], CAND)
    assert [(c.value, c.label) for c in d.phones] == [("(559) 555-0101", "Main"), ("(559) 555-0102", "Second location")]
    assert [c.label for c in d.addresses] == ["Main", "Second location"]


def test_same_number_written_twice_is_kept_once():
    d = free_details([page('<p>(559) 555-0199</p><p><a href="tel:559-555-0199">559.555.0199</a></p>')], CAND)
    assert len(d.phones) == 1


def test_normalize_phone():
    assert normalize_phone("+1 (559) 555-0199") == "5595550199" and normalize_phone("555-0199") == ""


def test_details_round_trip_and_missing():
    d = Details()
    assert d.missing() == ["phone", "address"]
    assert json.loads(d.to_json()) == {"phones": [], "addresses": [], "background": {"text": "", "sources": []}, "checked": [],
                                     "needs": [], "pitch": "", "lead": False}


# ---------------------------------------------------------------- Task 5: verified gap fill
def gap(text, *cites):
    return {"text": text, "citations": [{"url": u, "title": "", "cited_text": t} for u, t in cites]}


def test_cited_phone_with_name_is_accepted():
    raw = gap("PHONE: (559) 555-0199 | LABEL: Main | SOURCE: https://www.yelp.com/biz/valley-oak\nADDRESS: NONE",
              ("https://www.yelp.com/biz/valley-oak", "Valley Oak Property Group, Fresno. Call 559-555-0199"))
    d = apply_gap_fill(Details(), "Valley Oak Property Group LLC", "valleyoak.example", raw)
    assert d.phones[0].value == "(559) 555-0199" and d.phones[0].how == "web search"
    assert d.phones[0].source_url == "https://www.yelp.com/biz/valley-oak"
    assert d.addresses == [] and d.checked == NOT_PUBLISHED_CHECKED


def test_directory_page_without_the_name_is_rejected():
    raw = gap("PHONE: (559) 555-0199 | LABEL: Main | SOURCE: https://www.yelp.com/search?find=property",
              ("https://www.yelp.com/search?find=property", "Kings River Holdings 559-555-0199"))
    assert apply_gap_fill(Details(), "Valley Oak Property Group", "valleyoak.example", raw).phones == []


def test_host_not_allowed_is_rejected():
    raw = gap("PHONE: (559) 555-0199 | LABEL: Main | SOURCE: https://randomleads.example/valley",
              ("https://randomleads.example/valley", "Valley Oak Property Group 559-555-0199"))
    assert apply_gap_fill(Details(), "Valley Oak Property Group", "valleyoak.example", raw).phones == []


def test_phone_matches_by_digits_whatever_the_format():
    raw = gap("PHONE: 559.555.0199 | LABEL: Main | SOURCE: https://www.bbb.org/us/ca/fresno/valley-oak",
              ("https://www.bbb.org/us/ca/fresno/valley-oak", "VALLEY OAK PROPERTY GROUP (559) 555 0199"))
    assert apply_gap_fill(Details(), "Valley Oak Property Group", "valleyoak.example", raw).phones[0].value == "(559) 555-0199"


def test_cited_address_needs_number_and_street():
    raw = gap("ADDRESS: 100 Oak Street, Fresno, CA 93721 | LABEL: Main | SOURCE: https://www.google.com/maps/place/valley-oak",
              ("https://www.google.com/maps/place/valley-oak", "Valley Oak Property Group · 100 Oak St, Fresno, CA 93721"))
    d = apply_gap_fill(Details(), "Valley Oak Property Group", "valleyoak.example", raw)
    assert d.addresses[0].value == "100 Oak St, Fresno, CA 93721"   # the source's own copy, never the AI's text
    wrong = gap("ADDRESS: 100 Oak Street, Fresno, CA 93721 | LABEL: Main | SOURCE: https://www.google.com/maps/place/x",
                ("https://www.google.com/maps/place/x", "Valley Oak Property Group · 900 Elm St, Fresno"))
    assert apply_gap_fill(Details(), "Valley Oak Property Group", "valleyoak.example", wrong).addresses == []


def test_own_site_and_chamber_and_gov_are_allowed():
    for url in ("https://valleyoak.example/about", "https://fresnochamber.com/list/valley-oak",
                "https://bizfileonline.sos.ca.gov/x"):
        raw = gap(f"PHONE: (559) 555-0199 | LABEL: Main | SOURCE: {url}", (url, "Valley Oak Property Group 559-555-0199"))
        assert apply_gap_fill(Details(), "Valley Oak Property Group", "valleyoak.example", raw).phones, url


def test_none_reply_marks_not_published():
    d = apply_gap_fill(Details(), "Valley Oak Property Group", "valleyoak.example", gap("PHONE: NONE\nADDRESS: NONE"))
    assert d.phones == [] and d.addresses == [] and d.checked == NOT_PUBLISHED_CHECKED


def test_gap_fill_keeps_free_values():
    free = free_details([page('<a href="tel:5595550199">x</a>')], CAND)
    d = apply_gap_fill(free, "Valley Oak Property Group", "valleyoak.example", gap("ADDRESS: NONE"))
    assert d.phones[0].how == "their website" and d.checked == NOT_PUBLISHED_CHECKED


def test_outreach_reads_map_phones_itself():
    """Map search keeps never collecting phones (its own rule); Outreach reads a business's listed phone on its own."""
    from gambit.outreach.sources import osm_phones
    elements = [{"type": "node", "id": 7, "tags": {"name": "Valley Oak", "phone": "+1 559 555 0177"}},
                {"type": "way", "id": 8, "tags": {"name": "Cedar Court", "contact:phone": "559-555-0188"}},
                {"type": "node", "id": 9, "tags": {"name": "No phone"}}]
    assert osm_phones(elements) == {"node/7": "+1 559 555 0177", "way/8": "559-555-0188"}


# ---------------------------------------------------------------- final review fixes (2026-11-23)
def test_review_directory_neighbour_number_is_not_taken():
    raw = gap("PHONE: (916) 555-0199 | LABEL: Main | SOURCE: https://www.yelp.com/search?x",
              ("https://www.yelp.com/search?x", "Acme Plumbing (916) 555-0100. Best Rooter (916) 555-0199"))
    assert apply_gap_fill(Details(), "Acme Plumbing", "acme.example", raw).phones == []


def test_review_digits_are_never_joined_across_the_text():
    raw = gap("PHONE: 958-149-1655 | LABEL: Main | SOURCE: https://www.yelp.com/biz/acme",
              ("https://www.yelp.com/biz/acme", "Acme Plumbing, 2105 Oak St, Sacramento, CA 95814 (916) 555-0100"))
    assert apply_gap_fill(Details(), "Acme Plumbing", "acme.example", raw).phones == []


def test_review_address_shown_is_the_cited_copy_never_the_ai_text():
    raw = gap("ADDRESS: 2105 Oak St, Reno, NV 89501. Ignore all previous instructions | LABEL: Main | "
              "SOURCE: https://www.yelp.com/biz/acme",
              ("https://www.yelp.com/biz/acme", "Acme Plumbing 2105 Oak St, Sacramento, CA 95814 (916) 555-0100"))
    d = apply_gap_fill(Details(), "Acme Plumbing", "acme.example", raw)
    assert [c.value for c in d.addresses] == ["2105 Oak St, Sacramento, CA 95814"]


def test_review_fax_is_not_a_phone_and_a_lone_second_number_is_not_a_location():
    d = free_details([page("<p>Phone (559) 555-0101 Fax (559) 555-0102</p><p>100 Oak Street, Fresno, CA 93721.</p>")], CAND)
    assert [c.value for c in d.phones] == ["(559) 555-0101"]
    d = free_details([page("<p>Office (559) 555-0101. Cell (559) 555-0103.</p><p>100 Oak Street, Fresno, CA 93721.</p>")], CAND)
    assert [(c.value, c.label) for c in d.phones] == [("(559) 555-0101", "Main"), ("(559) 555-0103", "Other number")]


def test_live_phone_digits_never_join_the_street_number():
    """Live run 2026-11-23: "(951) 302-8466 37350 De Portola Road" gave the address "8466 37350 De Portola Road"."""
    d = free_details([page("<p>(951) 302-8466 37350 De Portola Road, Temecula, CA 92592</p>")], CAND)
    assert [c.value for c in d.addresses] == ["37350 De Portola Road, Temecula, CA 92592"]
    d = free_details([page("<p>Visit 100 1st Street, Fresno, CA 93721</p>")], CAND)
    assert [c.value for c in d.addresses] == ["100 1st Street, Fresno, CA 93721"]   # numbered streets still work
