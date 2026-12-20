"""Official-website discovery on fictional place records and sites (2026-12-19). No network."""
import json

import pytest

from gambit.discovery import website_index
from gambit.outreach import website_discovery as wd
from gambit.outreach.htmlparse import parse
from gambit.outreach.website_match import Listing, assess, combine, from_redirect, name_score, usable_website, verify

FERN = Listing("Fernhill Bakery", phone="(503) 555-0142", house="1200", street="Southeast Alder Street",
               city="Portland", postcode="97214")


def place(name="Fernhill Bakery", url="https://fernhillbakery.test/", phone="+15035550142",
          street="1200 SE Alder St", postcode="97214", **extra):
    return {"id": extra.pop("id", name), "name": name, "websites": [url], "phones": [phone] if phone else [],
            "addresses": [{"freeform": street, "locality": "Portland", "postcode": postcode}], **extra}


def page(url="https://fernhillbakery.test/", title="Fernhill Bakery | Portland", body=""):
    filler = "<p>" + "Fresh bread and pastries baked every morning for our neighbours. " * 6 + "</p>"
    return parse(url, f"<html><head><title>{title}</title></head><body><h1>{title}</h1>{body}{filler}</body></html>")


# ---------------------------------------------------------------- matching public place records
def test_same_name_and_phone_is_likely_not_confirmed():
    found = assess(FERN, [place()])
    assert found["status"] == "likely" and found["url"] == "https://fernhillbakery.test/"
    assert {"same phone number", "same street address"} <= set(found["evidence"])
    assert "not been checked" in " ".join(found["reasons"])


def test_identical_name_elsewhere_is_not_a_match():
    far = place(phone="+15415550199", street="88 Main St", postcode="97701")
    assert assess(FERN, [far])["status"] == "rejected"
    assert assess(FERN, [])["status"] == "none"


def test_neighbour_sharing_the_building_is_ignored():
    neighbour = place("Alder Street Dental", url="https://alderdental.test/", phone="+15035550000")
    found = assess(FERN, [neighbour])
    assert found["status"] == "none" and not found["set_aside"]


def test_unrelated_company_sharing_a_phone_is_rejected():
    found = assess(FERN, [place("Rose City Answering Service", url="https://answers.test/", street="9 Elm St")])
    assert found["status"] == "rejected" and "phone number" in found["reasons"][0]


def test_closed_place_is_rejected():
    found = assess(FERN, [place(operating_status="permanently_closed")])
    assert found["status"] == "rejected" and "closed" in found["reasons"][0]


def test_short_name_with_one_detail_is_ambiguous():
    short = Listing("Kiln", house="5", street="Oak St", postcode="97214")
    found = assess(short, [place("Kiln", url="https://kiln.test/", phone="", street="5 Oak St")])
    assert found["status"] == "ambiguous"


def test_two_websites_are_ambiguous_unless_one_carries_the_name():
    tea = place("Fernhill Bakery Tea Room", url="https://teatime.test/")
    other = place("Fernhill Bakery", url="https://breadco.test/", id="b")
    assert assess(FERN, [tea, other])["status"] == "ambiguous"
    named = assess(FERN, [tea, place(url="https://fernhillbakery.test/", id="c")])
    assert named["status"] == "likely" and named["host"] == "fernhillbakery.test"
    assert any(x["host"] == "teatime.test" for x in named["set_aside"])


def test_directory_social_and_other_business_sites_are_set_aside():
    found = assess(FERN, [place(url="https://www.yelp.com/biz/fernhill")])
    assert found["status"] == "rejected" and "directory" in found["set_aside"][0]["reason"]
    assert assess(FERN, [place()], taken_hosts={"fernhillbakery.test"})["status"] == "ambiguous"
    assert assess(FERN, [place()], exclude_host="fernhillbakery.test")["status"] == "none"


def test_franchise_location_page_is_flagged():
    chain = assess(FERN, [place(url="https://bigbread.test/locations/portland-alder", brand="Big Bread")])
    assert chain["status"] == "likely" and chain["chain"] and "chain" in chain["reasons"][0]


def test_name_scores():
    assert name_score("Broadway Floral", "Broadway Floral Home & Garden") >= 0.9
    assert name_score("Ten Seconds Rice Noodle", "Ten Seconds Rice Noodle \u5341\u79d2") == 1.0
    assert name_score("Wren", "Wren") == 1.0
    assert name_score("Oak Dental", "Pine Dental") < 0.82
    assert not usable_website("https://fernhill.business.site/") and not usable_website("ftp://x.test")


def test_listing_from_address():
    found = Listing.from_address("Fernhill", "1200 SE Alder St, Portland, OR 97214", phone="5035550142")
    assert (found.house, found.street, found.city, found.postcode) == ("1200", "SE Alder St", "Portland", "97214")


# ---------------------------------------------------------------- checking the website itself
def test_site_with_name_and_phone_is_confirmed():
    out = verify(assess(FERN, [place()]), FERN, [page(body="<p>Call 503-555-0142</p>")])
    assert out["status"] == "confirmed" and len(out["checks"]) == 2


def test_site_with_street_address_is_confirmed():
    out = verify(assess(FERN, [place()]), FERN, [page(body="<p>1200 SE Alder St, Portland</p>")])
    assert out["status"] == "confirmed"


def test_brand_without_this_location_stays_likely():
    out = verify(assess(FERN, [place()]), FERN, [page()])
    assert out["status"] == "likely" and "do not show this location" in out["reasons"][-1]


@pytest.mark.parametrize("title,body", [
    ("Best online casino bonus", "<p>Fernhill Bakery 503-555-0142</p>"),
    ("\u534e\u4f53\u4f1a\u7f51\u5740", "<p>Fernhill Bakery 503-555-0142</p>"),
    ("fernhillbakery.test is for sale", "<p>Buy this domain today. Fernhill Bakery</p>"),
])
def test_parked_or_taken_over_site_is_rejected(title, body):
    out = verify(assess(FERN, [place()]), FERN, [page(title=title, body=body)])
    assert out["status"] == "rejected" and "taken over" in out["reasons"][0]


def test_same_name_record_but_another_business_site_is_not_confirmed():
    """Regression (2026-12-19 benchmark): a short shared name matched a different business's site."""
    wren = Listing("Wren", house="520", street="Fictional Ave", postcode="97000")
    found = assess(wren, [place("Wren", url="https://wrenmetals.test/", phone="", street="100 Fictional Ave",
                                  postcode="97000")])
    out = verify(found, wren, [page("https://wrenmetals.test/", "Home | hollyhocks",
                                      "<h2>Wren Metals jewellery</h2>")])
    assert out["status"] != "confirmed"


def test_site_without_the_name_is_rejected_and_empty_shell_is_not():
    found = assess(FERN, [place()])
    assert verify(found, FERN, [page(title="Welcome")])["status"] == "rejected"
    shell = parse("https://fernhillbakery.test/", "<html><head><title></title></head><body><div id=app></div></body></html>")
    assert verify(found, FERN, [shell])["status"] == "likely"


def test_redirect_to_social_is_rejected():
    out = verify(assess(FERN, [place()]), FERN, [page(url="https://www.facebook.com/fernhill")])
    assert out["status"] == "rejected"


def test_listed_site_forwarding_to_new_domain():
    hop = from_redirect(FERN, "https://fernhillbread.test/robots.txt")
    assert hop["status"] == "likely" and hop["url"] == "https://fernhillbread.test/"
    assert from_redirect(FERN, "https://www.hugedomains.com/domain_profile.cfm?d=x")["status"] == "rejected"
    agree = combine(hop, assess(FERN, [place(url="https://fernhillbread.test/")]))
    assert "the listed website forwards here" in agree["evidence"] and "same phone number" in agree["evidence"]
    disagree = combine(hop, assess(FERN, [place()]))
    assert disagree["host"] == "fernhillbread.test" and disagree["set_aside"][0]["host"] == "fernhillbakery.test"


# ---------------------------------------------------------------- the regional index
def features():
    rows = [place(), place("Alder Street Dental", url="https://alderdental.test/", phone="+15035550000", id="d"),
            place("No Site", url="https://www.facebook.com/nosite", id="n")]
    for row in rows:
        yield json.dumps({"type": "Feature", "geometry": {"type": "Point", "coordinates": [-122.65, 45.52]},
                          "properties": {**{k: v for k, v in row.items() if k != "name"}, "names": {"primary": row["name"]}}})


def test_index_build_and_lookup(tmp_path):
    path = tmp_path / "sites.sqlite"
    assert website_index.build(features(), path, meta={"release": "test"}) == 2   # the social-only place is left out
    assert website_index.info(path)["release"] == "test"
    by_phone = website_index.nearby(path, phone="503 555 0142")
    assert [r["name"] for r in by_phone] == ["Fernhill Bakery"]
    by_address = website_index.nearby(path, house="1200", postcode="97214")
    assert {r["name"] for r in by_address} == {"Fernhill Bakery", "Alder Street Dental"}
    assert len(website_index.nearby(path, lat=45.52, lon=-122.65)) == 2
    assert website_index.nearby(path, phone="5419990000") == []
    assert wd.lookup(path, FERN)["status"] == "likely"


def test_failed_build_keeps_the_old_file(tmp_path):
    path = tmp_path / "sites.sqlite"
    website_index.build(features(), path, meta={})
    with pytest.raises(website_index.BuildError):
        website_index.build(features(), path, meta={}, min_rows=50)
    assert website_index.info(path)["row_count"] == "2" and not (tmp_path / "sites.sqlite.new").exists()


@pytest.mark.parametrize("content", [b"", b"not sqlite at all"])
def test_unusable_index_is_reported_not_empty(tmp_path, content):
    path = tmp_path / "sites.sqlite"
    path.write_bytes(content)
    with pytest.raises(LookupError):
        website_index.nearby(path, phone="5035550142")
    assert wd.lookup(path, FERN)["status"] == "unavailable"
    assert wd.lookup(None, FERN)["status"] == "unavailable"


def test_malformed_lines_are_skipped(tmp_path):
    lines = ["not json", "{}", json.dumps({"properties": {"names": "x"}}), *features()]
    assert website_index.build(lines, tmp_path / "s.sqlite", meta={}) == 2


def test_manual_website_checks():
    assert isinstance(wd.manual("https://www.yelp.com/biz/x", FERN), str)
    assert isinstance(wd.manual("http://127.0.0.1/", FERN), str)
    assert wd.manual("fernhillbakery.test", FERN)["url"] == "https://fernhillbakery.test"


def _page(url, title, text):
    from gambit.outreach.htmlparse import parse
    return parse(url, f"<title>{title}</title><p>{text}</p>" + "<p>" + "Open every day for our neighbours. " * 8 + "</p>")


def _likely(name, host):
    return {"status": "likely", "url": f"https://{host}/", "host": host, "evidence": ["same phone"], "reasons": []}


def test_review_directory_page_is_not_confirmed():
    from gambit.outreach.website_match import Listing, verify
    listing = Listing(name="Acme Plumbing", phone="503-555-0100")
    out = verify(_likely("Acme Plumbing", "localpages.test"), listing,
                 [_page("https://localpages.test/", "Acme Plumbing - LocalPages", "Phone 503-555-0100")])
    assert out["status"] == "likely" and any("own site" in r for r in out["reasons"])


def test_review_name_inside_another_word_is_not_the_business():
    from gambit.outreach.website_match import Listing, verify
    listing = Listing(name="Nova Cafe", phone="503-555-0100")
    out = verify(_likely("Nova Cafe", "novacafe.test"), listing,
                 [_page("https://novacafe.test/", "Innovation Labs", "Call 503-555-0100")])
    assert out["status"] == "rejected"


def test_review_house_number_far_from_street_is_not_the_address():
    from gambit.outreach.website_match import Listing, verify
    listing = Listing(name="Broadway Books", house="5", street="Broadway")
    out = verify(_likely("Broadway Books", "broadwaybooks.test"), listing,
                 [_page("https://broadwaybooks.test/", "Broadway Books", "Rated 5 stars by readers of Broadway Magazine")])
    assert out["status"] == "likely"
    good = verify(_likely("Broadway Books", "broadwaybooks.test"), listing,
                  [_page("https://broadwaybooks.test/", "Broadway Books", "Visit us at 5 Broadway, Portland")])
    assert good["status"] == "confirmed"


def test_review_digits_run_together_are_not_the_phone():
    from gambit.outreach.website_match import Listing, verify
    listing = Listing(name="Broadway Books", phone="503-555-0100")
    out = verify(_likely("Broadway Books", "broadwaybooks.test"), listing,
                 [_page("https://broadwaybooks.test/", "Broadway Books", "Order 503 and 5550 and 100 copies")])
    assert out["status"] == "likely"


def test_spelling_variants_of_a_name_match():
    """Kept from Codex's place_match (removed 2026-12-19): orthopaedic and orthopedic are one name."""
    assert name_score("Wren Orthopaedics", "Wren Orthopedics") == 1.0


def test_a_plus_sign_and_the_word_plus_are_the_same_name():
    """2026-12-19 end to end run: "A+ ..." in the listing and "A Plus ..." on the business's own site (or the reverse)
    was wrongly rejected as "the website does not show the business's name"."""
    assert name_score("A+ Fictional Movers", "A Plus Fictional Movers") == 1.0
    url = "https://aplusfictionalmovers.test/"
    for listed, shown in (("A+ Fictional Movers", "A Plus Fictional Movers"), ("A Plus Fictional Movers", "A+ Fictional Movers")):
        who = Listing(listed, phone="(503) 555-0142", house="1200", street="Southeast Alder Street", city="Portland",
                      postcode="97214")
        out = verify(assess(who, [place(listed, url=url)]), who, [page(url=url, title=f"{shown} | Portland")])
        assert out["status"] != "rejected", (listed, out["reasons"])
    # the whole-word rule still holds: "Plus" alone is not "A Plus Fictional Movers"
    other = Listing("A+ Fictional Movers", phone="(503) 555-0142")
    out = verify(assess(other, [place("A+ Fictional Movers", url=url)]), other,
                 [page(url=url, title="Plus Size Fictional Fashion | Portland")])
    assert out["status"] == "rejected"


def test_a_forward_to_a_roundup_page_is_not_confirmed():
    """Review (2026-12-19): an expired listed domain forwarding to a guide that lists the business with its phone and
    address came out confirmed. The forward now proves ownership only with the name in the landed page's title."""
    from gambit.outreach.htmlparse import parse
    listing = Listing.from_address("Fernhill Bakery", "12 SE Main St, Portland, OR 97214", phone="503-555-0142",
                                   website="https://fernhillbakery.test")
    body = "<p>12 SE Main St, Portland. Call 503-555-0142. " + "Great bread and pastries. " * 10 + "</p>"
    guide = parse("https://pdx-best-bakeries.test/", "<html><head><title>Top 10 Portland bakeries</title></head><body>"
                  "<h1>Portland bakery guide</h1><h2>Fernhill Bakery</h2>" + body + "</body></html>")
    assert verify(from_redirect(listing, "https://pdx-best-bakeries.test/"), listing, [guide])["status"] == "likely"
    own = parse("https://fernhill-bread.test/", "<html><head><title>Fernhill Bakery | Portland</title></head><body>"
                "<h1>Fernhill Bakery</h1>" + body + "</body></html>")
    assert verify(from_redirect(listing, "https://fernhill-bread.test/"), listing, [own])["status"] == "confirmed"


def test_the_owner_may_type_a_site_builder_address():
    """Review (2026-12-19): Correct website refused a business's own square.site or wix site; suggestions still skip them."""
    assert usable_website("https://fernhill.square.site/", typed=True)
    assert not usable_website("https://fernhill.square.site/")
    assert not usable_website("https://www.yelp.com/biz/fernhill", typed=True)


def test_bilingual_titles_and_ordinary_words_are_not_a_takeover():
    """Review (2026-12-19): a title with a CJK name, "Casino Pizza" or an Escort dealer was rejected as taken over."""
    url = "https://luckynoodle.test/"
    for name, title, body in (("Lucky Noodle", "Lucky Noodle \u5e78\u8fd0\u9762\u9986 | Portland", ""),
                              ("Casino Pizza", "Casino Pizza | Portland", ""),
                              ("Wren Ford", "Wren Ford | Portland", "<p>Ford Escort parts and service.</p>")):
        who = Listing(name, phone="(503) 555-0142")
        out = verify(assess(who, [place(name, url=url)]), who, [page(url=url, title=title, body=body)])
        assert out["status"] != "rejected", (name, out["reasons"])
    who = Listing("Fernhill Bakery", phone="(503) 555-0142")
    spam = page(title="Fernhill Bakery", body="<p>Best online casino and escort listings, betting tips.</p>")
    assert verify(assess(who, [place()]), who, [spam])["status"] == "rejected"
