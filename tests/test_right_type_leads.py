"""Right-type leads (2026-12-21, owner: "Yes, label them"). A business counts as a lead when its own name or home page
says it is the kind of buyer asked for, even when no need for the offer was seen; it is labelled so and kept apart from
the ones with real proof. A business the map mislabels (an interior design showroom listed as a consultant) is not counted."""

from __future__ import annotations

import pytest

from gambit.outreach import buyer_type, cards
from gambit.outreach.buyer_recommend import categories
from gambit.outreach.buyers import RunInputs
from gambit.outreach.drafting import build_packet
from gambit.outreach.htmlparse import parse


def inputs(**more):
    base = {"service": "AI workspace", "scope": "nationwide", "buyer_kind": "other", "extra_words": "agencies", "next_step": "a demo",
            "count": "3"}
    return RunInputs.parse({**base, **more})


def page(title, h1="", body="Hello there."):
    return [parse("https://a.example/", f"<html><head><title>{title}</title></head><body><h1>{h1}</h1><p>{body}</p></body></html>")]


@pytest.mark.parametrize("key, name, title, h1", [
    ("marketing_agencies", "Raptor Digital Marketing", "Home", ""),
    ("marketing_agencies", "Copacino+Fujikado", "Copacino Fujikado | Seattle advertising agency", ""),
    ("marketing_agencies", "PRHollywood", "Home", "A public relations firm for film"),
    ("consultancies", "Shift", "Shift | Management consulting", ""),
    ("roofers", "Flattop Inc.", "Roof repair in Boise", ""),
    ("plumbing_companies", "Jahn Plumbing", "Home", ""),
])
def test_their_own_name_or_home_page_confirms_the_type(key, name, title, h1):
    seen = buyer_type.confirm(name, page(title, h1), (key,))
    assert seen["ok"] and seen["text"] and seen["label"]


@pytest.mark.parametrize("key, name, title", [
    ("consultancies", "Davis & Daughters Interior Design Showroom", "Furniture and interior design in Mesa"),
    ("marketing_agencies", "Cal Signs Inc.", "Custom signs and neon in Fresno"),
    ("consultancies", "Zabel & Associates Real Estate", "Real estate appraisal"),
    ("property_managers", "Cedar Court Apartments", "Cedar Court Apartments in Fresno"),   # the homes, not the managers
    ("grocery_stores", "Raptor Digital Marketing", "Marketing agency"),
])
def test_a_business_the_map_mislabels_is_not_confirmed(key, name, title):
    assert buyer_type.confirm(name, page(title), (key,))["ok"] is False


def test_every_searchable_buyer_type_has_words_that_recognise_its_own_label():
    for c in categories().values():
        if c.osm:
            assert buyer_type.confirm(c.label, [], (c.key,)).get("ok"), c.key


def test_no_answer_when_the_type_is_not_known():
    assert buyer_type.confirm("Anything", page("Anything"), ()) == {}


SEEN = {"ok": True, "label": "Marketing and advertising agencies", "text": "Seattle advertising agency", "url": "https://a.example/"}


def lead(**more):
    details = more.pop("details", {"buyer_type": SEEN, "lead": True})
    return {"id": 1, "organization": "Copacino", "decision": "held", "reason": "general inbox info@a.example may not reach the right person",
            "contact_email": "info@a.example", "email_status": "published", "fit_score": None, "evidence": [], "details": details, **more}


def test_a_right_type_lead_is_ready_and_says_no_need_was_seen():
    p = lead()
    assert cards.email_group(p) == "business" and not cards.strong(p, 6)
    good, weaker = cards.build([p], [], 6)
    assert weaker == [] and good[0]["typed"] and good[0]["reason"]["kind"] == "type" and good[0]["reason"]["fit"] == ""
    t = cards.tally(good, weaker)
    assert (t["good"], t["typed"], t["total"], t["ready_to_email"]) == (0, 1, 1, 1)
    message = cards.finish_message(t, 1, False, ready_target=True)
    assert "1 of the 1" in message and "no specific need seen" in message


def test_proof_comes_first_and_is_never_labelled_type_only():
    proof = lead(id=2, details={"buyer_type": SEEN, "lead": True, "match": {"quote": "We need a workspace.", "url": "https://b.example/"}})
    good, _ = cards.build([lead(), proof], [], 6)
    assert [c["prospect"]["id"] for c in good] == [2, 1] and [c["typed"] for c in good] == [False, True]
    assert cards.tally(good, [])["good"] == 1


def test_an_ai_score_below_the_bar_beats_the_type():
    assert cards.email_group(lead(fit_score=3)) == ""


def test_a_mislabelled_business_is_not_ready_until_the_owner_approves_it():
    wrong = {"buyer_type": {"ok": False, "label": "Consulting firms"}}
    assert cards.email_group(lead(details=wrong)) == "" and cards.email_group(lead(details=wrong, decision="qualified")) == ""
    assert cards.email_group(lead(details=wrong, decision="approved")) == "business"
    proof = {**wrong, "match": {"quote": "We need a workspace.", "url": "https://b.example/"}}
    assert cards.email_group(lead(details=proof)) == "business"


def test_the_email_never_claims_a_need_for_a_right_type_lead():
    sender = {"business_name": "Solwise", "facts": [{"id": "F1", "text": "Solwise finds clients.", "approved": True}]}
    packet = build_packet(sender, inputs(), lead())
    assert packet["match"] == "weak" and packet["lead_fact"] is None


# ------------------------------------------------------------------ the page, and an accepted email really going out
@pytest.fixture
def demo(tmp_path, monkeypatch):
    """The demo's one general inbox (Cedar Court, info@), made a right-type lead."""
    monkeypatch.setitem(buyer_type._PATTERNS, "property_managers", buyer_type._pattern("apartments"))
    from test_outreach_web import OutEnv, draft_ids, setup_run, text
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, run_id = setup_run(env, alice)
    page = lambda: text(alice.get(f"/work/outreach/runs/{run_id}"))   # noqa: E731
    return alice, csrf, run_id, page, draft_ids(page())


def test_the_results_page_labels_right_type_leads(demo):
    html = demo[3]()
    assert "Right type" in html and "No specific need seen." in html and "right type, no need seen" in html
    assert html.index('id="or-typed"') < html.index("Cedar Court Apartments</h3>")


@pytest.mark.parametrize("how", ["one", "bulk"])
def test_an_accepted_email_to_a_general_inbox_is_sent(demo, how):
    alice, csrf, run_id, page, ids = demo
    if how == "one":
        for i in ids:
            alice.post(f"/work/outreach/drafts/{i}/accept", data={"csrf": csrf})
    else:
        alice.post(f"/work/outreach/runs/{run_id}/bulk", data={"csrf": csrf, "op": "accept", "draft": [str(i) for i in ids]})
    alice.post(f"/work/outreach/runs/{run_id}/send", data={"csrf": csrf})
    html = page()
    assert f"Saved {len(ids)} to the test outbox." in html and "held for a problem" not in html


def test_a_page_footer_is_not_an_invitation_to_vendors():
    from gambit.outreach.qualify import qualify
    footer = "Solutions Market Intelligence Services Website Design Local SEO " * 8 + "RFPs Send RFPs to info@a.example"
    d = qualify("A", "a.example", page("A", body=footer), inputs(), "2026-12-21T00:00:00Z")
    assert "vendor_page" not in [e.kind for e in d.evidence]


def test_a_slogan_about_your_brand_is_not_an_agency():
    assert buyer_type.confirm("Cal Signs Inc.", page("Your Brand. Built to Be Seen"), ("marketing_agencies",))["ok"] is False


# 2026-12-21, first searches of the US list
@pytest.mark.parametrize("name,title,heading,key,ok", [
    ("Crown Royalty Property Services", "Crown Royalty", "We help property managers keep commercial assets clean", "property_managers", False),
    ("Acme Cloud", "Acme Cloud", "Software for dental offices", "dental_offices", False),
    ("Acme", "Acme | Supplies for busy restaurants and cafes", "Welcome", "restaurants", False),
    ("Rockwell", "Rockwell Property Management | Serving Utah Since 2009", "", "property_managers", True),
    ("Bright Smiles", "Bright Smiles", "Gentle dentistry for families", "dental_offices", True),
    ("Burly", "Burly Products", "Proudly USA made since 1983", "manufacturers", True),
])
def test_serving_a_kind_of_business_is_not_being_one(name, title, heading, key, ok):
    from gambit.outreach import buyer_type
    from gambit.outreach.htmlparse import parse
    page = parse("https://x.example/", f"<title>{title}</title><h1>{heading}</h1>")
    assert buyer_type.confirm(name, [page], (key,))["ok"] is ok
