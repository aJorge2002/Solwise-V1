"""Outreach (2026-11-21): packet, offline writer, copy and send checks, the final rendered email, opt out tokens."""

from __future__ import annotations

from pathlib import Path

import pytest

from gambit.outreach.buyers import RunInputs
from gambit.outreach.checks import copy_problems, send_problems
from gambit.outreach.drafting import build_packet, offline_write
from gambit.outreach.htmlparse import parse
from gambit.outreach.optout import make_token, read_token
from gambit.outreach.qualify import qualify
from gambit.outreach.render import render
from gambit.outreach.store import OutreachStore
from gambit.outreach.textrules import find_dashes

WEB = Path(__file__).resolve().parents[1] / "src" / "gambit" / "outreach" / "fixtures" / "web"
INPUTS = RunInputs("commercial window cleaning", ("Fresno", "Clovis"), (), "property_managers", (), "a short call next week", 5)
UNSUB = "https://solwise.example/u/abc.def"


def sender(**over):
    s = {"business_name": "Clear View Windows", "sender_name": "Sam Lee", "postal_address": "1 Main Street, Fresno, CA 93721",
         "reply_to": "", "alternatives": {},
         "facts": [{"id": "S1", "text": "We clean windows for 40 office buildings in the Central Valley.", "approved": True},
                   {"id": "S2", "text": "We are the cheapest in town.", "approved": False}]}
    s.update(over)
    return s


def prospect(store, owner, domain, names, org):
    pages = [parse(f"fixture://{domain}/{n}", (WEB / domain / n).read_text(encoding="utf-8")) for n in names]
    d = qualify(org, domain, pages, INPUTS, "2026-11-21T18:00:00Z")
    run = store.create_run(owner, INPUTS)
    pid = store.add_prospect(owner, run, org, domain, f"fixture://{domain}/", "fixture", d)
    return run, store.prospect(owner, pid)


@pytest.fixture
def store(tmp_path):
    return OutreachStore(tmp_path / "o.db")


@pytest.mark.parametrize("domain,names,org", [
    ("valleypm.example", ("index.html", "vendors.html", "properties.html"), "Valley Oak Property Group"),
    ("tulareplaza.example", ("index.html", "contact.html"), "Tulare Street Plaza Management"),
    ("rivergatepm.example", ("index.html",), "Rivergate Property Services"),
])
def test_offline_draft_passes_checks(store, domain, names, org):
    _, p = prospect(store, "alice", domain, names, org)
    packet = build_packet(sender(), INPUTS, p)
    draft = offline_write(packet)
    assert copy_problems(packet, draft, sender(), p) == []
    assert any(u.startswith("R") for u in draft["facts_used"]) and "S1" in draft["facts_used"]
    assert draft["body"].strip().endswith("?") and draft["body"].count("?") == 1


def test_estimate_outreach_uses_the_matching_offer_and_one_email_ask():
    from gambit.outreach.profile import DEFAULT_NEXT_STEP

    inputs = RunInputs("quote follow up", ("Fresno",), (), "trades", (), DEFAULT_NEXT_STEP, 1)
    seller = sender(facts=[
        {"id": "S1", "text": "Our free week covers missed call reception.", "approved": True},
        {"id": "S2", "text": "We set up quote follow up for heating installers.", "approved": True}])
    prospect_data = {"organization": "Valley Heating", "evidence": [
        {"evidence_id": "R1", "kind": "fit", "excerpt": "We offer heating installation estimates in Fresno."}],
        "details": {"brief": {"what": {"text": "Valley Heating installs furnaces."}}}}
    packet = build_packet(seller, inputs, prospect_data)
    draft = offline_write(packet)
    assert copy_problems(packet, draft, seller, prospect_data) == []
    assert draft["facts_used"] == ["R1", "S2"]
    assert "heating installation estimates" in draft["body"] and draft["body"].endswith("receives an estimate?")
    assert "who would you want to see those replies" in draft["follow_up_1"].lower()
    assert "free week" not in str(draft) and "few months" not in draft["follow_up_2"]
    # the default email step is no ask for a call or a text
    assert "email exchange" not in draft["call_opener"] + draft["text_message"]
    assert draft["call_opener"].endswith("in house today?") and draft["text_message"].endswith("by email?")
    for subject in ("Re: Heating estimates", " FW: estimate", "fwd: Quote"):
        assert any("prefix" in issue for issue in copy_problems(packet, dict(draft, subject=subject), seller, prospect_data))


def test_unapproved_fact_never_used(store):
    _, p = prospect(store, "alice", "tulareplaza.example", ("index.html", "contact.html"), "Tulare Street Plaza Management")
    packet = build_packet(sender(), INPUTS, p)
    assert [f["id"] for f in packet["sender"]["facts"]] == ["S1"]
    assert "cheapest" not in str(packet)


def test_copy_checks_catch_bad_edits(store):
    _, p = prospect(store, "alice", "tulareplaza.example", ("index.html", "contact.html"), "Tulare Street Plaza Management")
    packet = build_packet(sender(), INPUTS, p)
    good = offline_write(packet)
    bad = dict(good, body=good["body"].replace("?", ". Can we talk? Or email?") + " We save 99 percent — guaranteed?")
    problems = " ".join(copy_problems(packet, bad, sender(), p))
    assert "dash" in problems and "question" in problems and "99" in problems and "guarantee" in problems


def test_rendered_has_canspam_block(store):
    _, p = prospect(store, "alice", "valleypm.example", ("index.html", "vendors.html", "properties.html"), "Valley Oak Property Group")
    r = render(sender(), INPUTS, p, "Window cleaning for your Fresno buildings", "Body text here?", unsubscribe_url=UNSUB)
    assert r.text.startswith("Hi Dana,")
    assert "This email is an advertisement from Clear View Windows about commercial window cleaning." in r.text
    assert "1 Main Street, Fresno, CA 93721" in r.text
    assert f"To stop receiving email from Clear View Windows, reply unsubscribe or use this link: {UNSUB}" in r.text
    assert r.to == "vendors@valleypm.example" and r.from_name == "Sam Lee"


def test_no_dash_anywhere_in_rendered(store):
    _, p = prospect(store, "alice", "valleypm.example", ("index.html", "vendors.html", "properties.html"), "Valley Oak Property Group")
    packet = build_packet(sender(), INPUTS, p)
    d = offline_write(packet)
    r = render(sender(), INPUTS, p, d["subject"], d["body"], unsubscribe_url=UNSUB)
    assert find_dashes(r.subject + "\n" + r.text) == []
    assert send_problems(store, "alice", p, sender(), r) == []


def test_dash_in_business_name_holds_until_alternative(store):
    _, p = prospect(store, "alice", "valleypm.example", ("index.html", "vendors.html", "properties.html"), "Valley Oak Property Group")
    dashed = sender(business_name="Clear-View Windows")
    r = render(dashed, INPUTS, p, "Subject", "Body?", unsubscribe_url=UNSUB)
    assert any("dash" in x for x in send_problems(store, "alice", p, dashed, r))
    fixed = sender(business_name="Clear-View Windows", alternatives={"Clear-View Windows": "Clear View Windows"})
    r2 = render(fixed, INPUTS, p, "Subject", "Body?", unsubscribe_url=UNSUB)
    assert send_problems(store, "alice", p, fixed, r2) == []


def test_send_checks_suppression_identity_and_held(store):
    _, p = prospect(store, "alice", "valleypm.example", ("index.html", "vendors.html", "properties.html"), "Valley Oak Property Group")
    r = render(sender(), INPUTS, p, "Subject", "Body?", unsubscribe_url=UNSUB)
    store.suppress("alice", p["contact_email"], "unsubscribe")
    assert any("unsubscribed" in x for x in send_problems(store, "alice", p, sender(), r))
    assert any("postal address" in x for x in send_problems(store, "bob", p, sender(postal_address=""), r))
    _, held = prospect(store, "carol", "cedarcourt.example", ("index.html",), "Cedar Court Apartments")
    rh = render(sender(), INPUTS, held, "Subject", "Body?", unsubscribe_url=UNSUB)
    assert any("not approved" in x for x in send_problems(store, "carol", held, sender(), rh))
    store.set_prospect_decision("carol", held["id"], "approved")
    assert send_problems(store, "carol", store.prospect("carol", held["id"]), sender(), rh) == []


def test_optout_token_roundtrip_and_tamper():
    owner = "7f3c2a10-1111-2222-3333-444455556666"
    token = make_token(owner, "Vendors@ValleyPM.example", "s3cret")
    assert find_dashes(token) == [] and "/" not in token
    assert read_token(token, "s3cret") == (owner, "vendors@valleypm.example")
    assert read_token(token, "other") is None
    assert read_token(token[:-1] + ("0" if token[-1] != "0" else "1"), "s3cret") is None
    assert read_token("garbage", "s3cret") is None


def test_long_organization_subject_keeps_whole_service(store):
    _, p = prospect(store, "alice", "tulareplaza.example", ("index.html", "contact.html"), "Tulare Street Plaza Management")
    d = offline_write(build_packet(sender(), INPUTS, p))
    assert d["subject"] == "Commercial window cleaning" and len(d["subject"]) <= 60


def test_send_checks_reject_malformed_or_offdomain_address(store):
    _, p = prospect(store, "alice", "valleypm.example", ("index.html", "vendors.html", "properties.html"), "Valley Oak Property Group")
    for bad in ("owner@gmail.com,vendors@valleypm.example", "owner@gmail.com", "vendors@valleypm.example\nBcc: x@y.example"):
        q = dict(p, contact_email=bad)
        r = render(sender(), INPUTS, q, "Subject", "Body?", unsubscribe_url=UNSUB)
        assert any("address" in x for x in send_problems(store, "alice", q, sender(), r)), bad


def test_subject_with_newline_is_a_copy_problem(store):
    _, p = prospect(store, "alice", "tulareplaza.example", ("index.html", "contact.html"), "Tulare Street Plaza Management")
    packet = build_packet(sender(), INPUTS, p)
    d = offline_write(packet)
    assert any("subject" in x.lower() for x in copy_problems(packet, dict(d, subject="Hi\nBcc: x@y.example"), sender(), p))


def test_spelled_number_checked_as_whole_word(store):
    _, p = prospect(store, "alice", "tulareplaza.example", ("index.html", "contact.html"), "Tulare Street Plaza Management")
    inputs = RunInputs("window maintenance", ("Fresno",), (), "property_managers", (), "a short call next week", 5)
    packet = build_packet(sender(), inputs, p)
    d = offline_write(packet)
    bad = dict(d, body=d["body"].replace("Would", "We already serve ten buildings and 5k tenants nearby. Would"))
    problems = " ".join(copy_problems(packet, bad, sender(), p))
    assert "'ten'" in problems and "5" in problems


def test_offline_writer_adds_no_unapproved_claim(store):
    from gambit.outreach.textrules import word_count
    short = sender(facts=[{"id": "S1", "text": "We are local.", "approved": True}])
    p = {"organization": "Ace", "contact_name": "", "role": "", "demand_level": "fit",
         "evidence": [{"evidence_id": "R1", "kind": "site", "excerpt": "Ace Plaza, Fresno.", "data": {"city": "Fresno"}}]}
    d = offline_write(build_packet(short, INPUTS, p))
    assert "schedule" not in d["body"] and "keep you updated" not in d["body"]


def test_packet_never_carries_the_unchecked_ai_angle():
    p = {"organization": "Ace", "fit_reason": "Manages four office buildings.", "demand_level": "fit",
         "evidence": [{"evidence_id": "R1", "kind": "fit", "excerpt": "Four office buildings.", "data": {"reason": "x"}}]}
    packet = build_packet(sender(), INPUTS, p)
    assert "angle" not in packet and "Manages four office buildings." not in str(packet)   # unchecked AI text is never a fact
    assert packet["recipient_facts"][0]["kind"] == "fit"


def test_numbers_in_the_ai_angle_do_not_count_as_facts(store):
    _, p = prospect(store, "alice", "tulareplaza.example", ("index.html", "contact.html"), "Tulare Street Plaza Management")
    p = dict(p, fit_reason="They manage 75 buildings.")
    packet = build_packet(sender(), INPUTS, p)
    d = offline_write(packet)
    bad = dict(d, body=d["body"].replace("Would", "You manage 75 buildings. Would"))
    assert any("75" in x for x in copy_problems(packet, bad, sender(), p))
