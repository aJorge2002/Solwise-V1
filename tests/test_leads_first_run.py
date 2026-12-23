"""Leads first run (2026-12-13): a first-time seller finds and reviews a buyer with no paid API, no sender details up
front, one reason with its source and one primary action per card. Regression checks for the cross-domain published
mailbox, a phone-only business, the booking-versus-chat mismatch and a weak-evidence result."""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

import pytest
from test_outreach_web import RUN_FORM, SENDER_FORM, OutEnv, text

from gambit.insights.ledger import AiLedger, Limits
from gambit.outreach import cards, runs
from gambit.outreach import needs as lead_needs
from gambit.outreach.buyers import RunInputs, guess_kind
from gambit.outreach.config import OutreachConfig
from gambit.outreach.htmlparse import parse
from gambit.outreach.qualify import own_mailbox
from gambit.outreach.sources import Candidate
from gambit.research.safe_fetch import FetchBlocked, FetchedPage
from gambit.outreach.store import OutreachStore

LIMITS = Limits(user_daily_micro=10_000_000, user_total_micro=10_000_000, user_credits=100, app_daily_micro=10_000_000,
                app_monthly_micro=10_000_000)
PAID_KEYS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_PLACES_API_KEY", "GROQ_API_KEY", "GAMBIT_OUTREACH_OPENAI_MODEL")


# ------------------------------------------------------------------ small sites served from memory
SITES = {
    # a roofer that publishes its Gmail mailbox on its own contact page (the cross-domain case from the report)
    "summitroof.example": {
        "index.html": "<h1>Summit Roofing</h1><p>Roof repair and replacement in Fresno since 1998.</p>"
                      "<p>We answer calls 7am to 5pm. After hours, leave a message.</p><a href='contact.html'>Contact</a>",
        "contact.html": "<h1>Contact Summit Roofing</h1><p>1200 Blackstone Ave, Fresno, CA 93721.</p>"
                        "<p>Email us: <a href='mailto:summitroofingfresno@gmail.com'>summitroofingfresno@gmail.com</a></p>"
                        "<p>Call (559) 555-0141.</p>",
    },
    # a plumber with a phone and a quote form, and no email anywhere
    "valleyplumb.example": {
        "index.html": "<h1>Valley Plumbing</h1><p>Drain cleaning and water heaters.</p><a href='contact.html'>Contact</a>",
        "contact.html": "<h1>Request a quote</h1><p>Call <a href='tel:5595550177'>(559) 555-0177</a>.</p>"
                        "<form action='/send'><input name='name'><textarea name='msg'></textarea></form>",
    },
    # a site whose builder's credit link is the only other-domain address: never their mailbox
    "creditonly.example": {
        "index.html": "<h1>Oak Electric</h1><p>Electrical work.</p><p>Website designed by "
                      "<a href='mailto:hello@pixelstudio.example'>Pixel Studio</a></p>",
    },
    # 2026-12-13 review: a roofer with a quote request form and nothing else to reach it by
    "quoteform.example": {
        "index.html": "<h1>Ridge Roofing</h1><p>Roof repair in Fresno, CA 93721.</p><a href='contact.html'>Contact us</a>",
        "contact.html": "<h1>Request a quote</h1><form action='/q'><input name='name' placeholder='Your name'>"
                      "<input name='email' type='email'><textarea name='details' placeholder='Describe the job'></textarea>"
                      "<button>Send</button></form>",
    },
    # ... and one whose only form is a newsletter signup
    "newsonly.example": {
        "index.html": "<h1>Oakline Roofing</h1><p>Roof repair in Fresno, CA 93721.</p>"
                      "<form class='newsletter' action='/subscribe'><input type='email' name='email' placeholder='Your email'>"
                      "<button>Subscribe</button></form><a href='contact.html'>Contact</a>",
        "contact.html": "<h1>Contact</h1><p>Visit us at 300 Fulton St, Fresno, CA 93721.</p>"
                        "<form class='signup' action='/subscribe'><input name='first_name'><input name='last_name'>"
                        "<input type='email' name='email' placeholder='Join our newsletter'></form>",
    },
    # a warehouse that names the B2B product (labels and barcode scanners)
    "centralwarehouse.example": {
        "index.html": "<h1>Central Valley Warehouse Supply</h1><p>We ship 2,000 orders a day and print every shipping label "
                      "in house.</p><a href='about.html'>About</a>",
        "about.html": "<h1>About</h1><p>4100 Golden State Blvd, Fresno, CA 93722.</p><p>Our team of 40 runs two shifts. Questions: "
                      "<a href='mailto:orders@centralwarehouse.example'>orders@centralwarehouse.example</a></p>",
    },
}


class MemoryFetcher:
    def __init__(self, start_url: str) -> None:
        self.host = urllib.parse.urlsplit(start_url).hostname or ""

    def same_site(self, url: str) -> bool:
        return (urllib.parse.urlsplit(url).hostname or "") == self.host

    def fetch_page(self, url: str) -> FetchedPage:
        parts = urllib.parse.urlsplit(url)
        page = SITES.get(parts.hostname or "", {}).get(parts.path.strip("/") or "index.html")
        if page is None or not self.same_site(url):
            raise FetchBlocked("not_found", "That page could not be read.")
        return FetchedPage(url=url, html=f"<html><body>{page}</body></html>")


def make_deps(tmp_path: Path, candidates: list[Candidate]) -> runs.RunDeps:
    config = OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"})
    return runs.RunDeps(config=config, ledger=AiLedger(tmp_path / "ai.db"), limits=LIMITS,
                        candidates=lambda inputs: list(candidates), fetcher_factory=MemoryFetcher, writer=None)


def run_search(tmp_path, inputs, candidates, sender=True):
    store = OutreachStore(tmp_path / "o.db")
    if sender:
        store.save_sender("alice", business_name="Front Desk Co", sender_name="Sam Lee",
                          postal_address="1 Main Street, Fresno, CA 93721", reply_to="", alternatives={},
                          facts=[{"id": "S1", "text": "We answer calls for 30 contractors.", "approved": True}])
    deps = make_deps(tmp_path, candidates)
    run_id = store.create_run("alice", inputs)
    runs.execute("alice", run_id, store=store, deps=deps)
    return store, deps, run_id


def service_inputs(**over):
    base = dict(service="AI receptionist and call answering for home service trades", cities=("Fresno",), zips=(),
                buyer_kind="trades", extra_words=(), next_step="a free demo", count=5)
    return RunInputs(**{**base, **over})


# ------------------------------------------------------------------ zero paid calls
@pytest.mark.parametrize("inputs, cand", [
    (service_inputs(), Candidate("Summit Roofing", "https://summitroof.example/", "openstreetmap")),
    (service_inputs(service="label printers and barcode scanners for warehouses", buyer_kind="other",
                    extra_words=("warehouse",), next_step="a sample roll"),
     Candidate("Central Valley Warehouse Supply", "https://centralwarehouse.example/", "openstreetmap")),
], ids=["service", "b2b_product"])
def test_search_makes_zero_paid_calls_with_keys_unset(tmp_path, monkeypatch, inputs, cand):
    for key in PAID_KEYS:
        monkeypatch.delenv(key, raising=False)
    store, deps, run_id = run_search(tmp_path, inputs, [cand])
    assert deps.writer is None and deps.assessor is None and deps.searcher is None and deps.researcher is None
    assert deps.places is None and deps.detailer is None
    run = store.run("alice", run_id)
    assert run["status"] == "done" and (run["cost_micro"] or 0) == 0
    assert deps.ledger.latest_request() is None   # no paid call was even reserved
    p = store.prospects("alice", run_id)[0]
    assert p["contact_email"] and p["email_status"] == "published"
    assert cards.reason(p), "a reason tied to the offer, with its source"
    # Write email (what the card's action does): the free drafter writes it, still with no paid call
    if not store.drafts("alice", run_id):
        runs.make_draft("alice", run_id, p, store.sender("alice"), inputs, store=store, deps=deps,
                        meter=runs._Meter("alice", deps))
    draft = store.drafts("alice", run_id)[0]
    assert draft["body"] and draft["status"] in ("proposed", "held")
    assert deps.ledger.latest_request() is None and (store.run("alice", run_id)["cost_micro"] or 0) == 0


def test_live_config_with_no_keys_has_no_paid_client(tmp_path, monkeypatch):
    """The real app wiring (not demo) with every paid key unset builds no paid client."""
    for key in PAID_KEYS:
        monkeypatch.delenv(key, raising=False)
    env = OutEnv(tmp_path, {"GAMBIT_OUTREACH_MODE": "live"})
    deps = env.app.config["OUTREACH_DEPS_FOR"]("alice")
    assert deps.writer is None and deps.assessor is None and deps.searcher is None and deps.researcher is None
    assert deps.places is None and deps.detailer is None


# ------------------------------------------------------------------ cross-domain published mailbox
def test_published_gmail_on_own_contact_page_is_kept_with_its_source(tmp_path):
    store, _deps, run_id = run_search(tmp_path, service_inputs(),
                                      [Candidate("Summit Roofing", "https://summitroof.example/", "openstreetmap")])
    p = store.prospects("alice", run_id)[0]
    assert p["contact_email"] == "summitroofingfresno@gmail.com" and p["email_status"] == "published"
    came = p["details"]["email_from"]
    assert came["source_url"] == "https://summitroof.example/contact.html" and came.get("other_domain") is True
    label = cards.email_source(p)
    assert label.startswith("Published by the business") and "Delivery not checked" in label


def test_builder_credit_mailbox_is_never_their_contact(tmp_path):
    store, _deps, run_id = run_search(tmp_path, service_inputs(),
                                      [Candidate("Oak Electric", "https://creditonly.example/", "openstreetmap")])
    assert all(p["contact_email"] in (None, "") for p in store.prospects("alice", run_id))
    assert not store.drafts("alice", run_id)


def test_own_mailbox_rules():
    ctx = "Email us"
    assert own_mailbox("summitroofingfresno@gmail.com", "summitroof.example", "Summit Roofing", ctx)
    assert own_mailbox("office@summit-roofing-co.com", "summitroof.example", "Summit Roofing", ctx)
    assert not own_mailbox("hello@pixelstudio.example", "creditonly.example", "Oak Electric", "Website designed by")
    assert not own_mailbox("someone@wix.com", "summitroof.example", "Summit Roofing", ctx)
    assert not own_mailbox("sales@otherco.example", "summitroof.example", "Summit Roofing", ctx)
    assert not own_mailbox("summitroofingfresno@gmail.com", "summitroof.example", "Summit Roofing", None)


# ------------------------------------------------------------------ phone only
def test_phone_only_business_gets_call_as_its_primary_action(tmp_path):
    store, _deps, run_id = run_search(tmp_path, service_inputs(),
                                      [Candidate("Valley Plumbing", "https://valleyplumb.example/", "openstreetmap",
                                                 phone="(559) 555-0177")])
    prospects, drafts = store.prospects("alice", run_id), store.drafts("alice", run_id)
    p = prospects[0]
    assert not p["contact_email"] and not drafts
    assert p["details"]["contact_form"]["url"] == "https://valleyplumb.example/contact.html"
    act = cards.action(p, None)
    assert act["kind"] == "call" and act["href"] == "tel:5595550177"
    p_no_phone = {**p, "details": {**p["details"], "phones": []}}
    assert cards.action(p_no_phone, None) == {"kind": "form", "label": "Open contact form",
                                              "href": "https://valleyplumb.example/contact.html"}


# ------------------------------------------------------------------ booking versus chat
def fitting(service):
    return {key for key, (_gap, _offer, words) in lead_needs.CATALOG.items() if re.search(words, service, re.I)}


def test_booking_offer_does_not_sell_chat():
    fits = fitting("online booking, text follow up and reminders")
    assert "no_booking" in fits and not fits & {"no_chat", "not_mobile", "not_secure", "no_contact_online"}


def test_chat_offer_still_sells_chat():
    assert "no_chat" in fitting("website chat and an AI receptionist")


# ------------------------------------------------------------------ weak evidence
def test_weak_evidence_goes_to_weaker_matches_with_an_honest_note(tmp_path):
    weak = {"id": 1, "organization": "Quiet Co", "decision": "qualified", "contact_email": "info@quiet.example",
            "email_status": "published", "fit_score": None, "details": {"lead": True}, "evidence": []}
    strong = {"id": 2, "organization": "Summit Roofing", "decision": "qualified", "contact_email": "a@summitroof.example",
              "email_status": "published", "fit_score": None,
              "details": {"match": {"quote": "We answer calls 7am to 5pm.", "url": "https://summitroof.example/", "terms": ["recep"]}},
              "evidence": []}
    good, weaker = cards.build([weak, strong], [], fit_min=6)
    assert [c["prospect"]["id"] for c in good] == [2] and [c["prospect"]["id"] for c in weaker] == [1]
    assert cards.reason(weak) == {} and good[0]["reason"]["url"] == "https://summitroof.example/"


def test_offer_match_uses_offer_words_not_buyer_words():
    pages = [parse("https://w.example/", "<p>We print every shipping label in house.</p><p>Retail stores love us.</p>")]
    m = lead_needs.offer_match(pages, "label printers for retail stores")
    assert m["url"] == "https://w.example/" and "label" in m["quote"]
    assert lead_needs.offer_match([parse("https://w.example/", "<p>Retail stores love us.</p>")],
                                  "label printers for retail stores") == {}


def test_buyer_kind_is_read_from_what_they_sell():
    assert guess_kind("bookkeeping for restaurants") == "restaurants"
    assert guess_kind("AI receptionist for home service trades") == "trades"
    assert guess_kind("label printers for retail stores") == "retail"
    assert guess_kind("web design") == ""


# ------------------------------------------------------------------ the web flow: search, result, review, nothing sent
@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def test_search_without_sender_then_review_sends_nothing(env):
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    page = text(alice.get("/work/outreach"))
    assert page.index("Find buyers") < page.index("Your details for emails")
    assert "What do you sell?" in page and "Search options" in page
    form = {"csrf": csrf, "service": "commercial window cleaning for property managers", "where": "Fresno", "count": "3",
            "buyer_kind": "", "extra_words": "", "next_step": ""}
    response = alice.post("/work/outreach/runs", data=form)
    assert response.status_code == 302, text(response)[:300]
    run_id = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    html = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert "Why they might fit" in html and "ready to email" in html
    assert "Send 0" not in html and "AI cost" not in html
    pid = int(re.search(r'id="prospect-(\d+)"', html).group(1))
    assert ">Write email<" in html
    # Write email asks for sender details, then returns to the lead
    r = alice.post(f"/work/outreach/prospects/{pid}/approve", data={"csrf": csrf})
    assert r.headers["Location"].endswith("/work/outreach#or-sender")
    # Save writes the email that asked for the details and returns to that lead: no second press
    r = alice.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM})
    assert r.headers["Location"].endswith(f"/work/outreach/runs/{run_id}#prospect-{pid}")
    html = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert "Review email" in html and "Reviewing sends nothing" in html
    assert not env.outbox.exists() or list(env.outbox.rglob("*.eml")) == []


def test_agency_tools_still_reachable(env):
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    alice.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM})
    response = alice.post("/work/outreach/runs", data={"csrf": csrf, **RUN_FORM})
    run_id = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    html = text(alice.get(f"/work/outreach/runs/{run_id}"))
    assert "More tools" in html and 'id="or-bulk"' in html and "Run again" in html and "Board" in html
    assert "Keyboard:" in html and "data-keys" in html
    board = text(alice.get(f"/work/outreach/runs/{run_id}?view=board"))
    assert "Back to the list" in board


# ------------------------------------------------------------------ review fixes (PR 133)
def _approve_and_draft(store, deps, run_id, inputs):
    p = store.prospects("alice", run_id)[0]
    store.set_prospect_decision("alice", p["id"], "approved")
    p = store.prospect("alice", p["id"])
    runs.make_draft("alice", run_id, p, store.sender("alice"), inputs, store=store, deps=deps, meter=runs._Meter("alice", deps))
    return store.prospect("alice", p["id"]), store.drafts("alice", run_id)[0]


def _send_problems(store, prospect, draft, inputs):
    from gambit.outreach.checks import send_problems
    from gambit.outreach.render import render
    rendered = render(store.sender("alice"), inputs, prospect, draft["subject"], draft["body"],
                      unsubscribe_url="https://solwise.test/u/x")
    return send_problems(store, "alice", prospect, store.sender("alice"), rendered)


NOT_OWN_SITE = "The address was not published by the organization on its own site."


def test_published_cross_domain_mailbox_passes_the_send_check(tmp_path):
    """Review 1: the Gmail a business links on its own contact page can be sent once approved."""
    inputs = service_inputs()
    store, deps, run_id = run_search(tmp_path, inputs, [Candidate("Summit Roofing", "https://summitroof.example/", "openstreetmap")])
    prospect, draft = _approve_and_draft(store, deps, run_id, inputs)
    assert NOT_OWN_SITE not in _send_problems(store, prospect, draft, inputs)
    # the same address said to come from someone else's page is still refused
    det = dict(prospect["details"])
    det["email_from"] = {**det["email_from"], "source_url": "https://directory.example/summit"}
    store.set_prospect_details("alice", prospect["id"], json.dumps(det))
    assert NOT_OWN_SITE in _send_problems(store, store.prospect("alice", prospect["id"]), draft, inputs)


def test_short_shared_words_do_not_make_a_mailbox_theirs():
    """Review 2: names must start the same way, not merely share a short word."""
    ctx = "Email us"
    assert own_mailbox("a@summitroofinggroup.com", "summitroof.example", "Summit Roofing", ctx)
    assert not own_mailbox("jane@carecredit.com", "healthcaresmiles.example", "Healthcare Smiles", ctx)
    assert not own_mailbox("x@valley-insurance.com", "valleyplumbing.example", "Valley Plumbing", ctx)
    assert not own_mailbox("x@sun.com", "sunrise.example", "Sunrise", ctx)


def test_write_email_is_not_offered_or_written_for_an_unsubscribed_address(env):
    """Review 3: a lead whose address unsubscribed shows no Write email, and pressing it writes nothing."""
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    response = alice.post("/work/outreach/runs", data={"csrf": csrf, **RUN_FORM})
    run_id = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    store = env.app.config["OUTREACH_STORE"]()
    owner = store_owner(store, run_id)
    p = next(p for p in store.prospects(owner, run_id) if p["decision"] == "qualified" and p["contact_email"])
    store.suppress(owner, p["contact_email"], "unsubscribed")
    alice.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM})
    card = text(alice.get(f"/work/outreach/runs/{run_id}"))
    card = card[card.index(f'id="prospect-{p["id"]}"'):]
    card = card[:card.index("</article>")]

    assert ">Write email<" not in card and "will not write to it" in card
    alice.post(f"/work/outreach/prospects/{p['id']}/approve", data={"csrf": csrf})
    assert not any(d["prospect_id"] == p["id"] for d in store.drafts(owner, run_id))


def store_owner(store, run_id):
    import sqlite3
    with sqlite3.connect(store.path) as conn:
        return conn.execute("SELECT owner_id FROM runs WHERE id = ?", (run_id,)).fetchone()[0]


def test_an_old_write_email_press_does_not_fire_on_a_later_save(env):
    """Review 4: Save writes the waiting email only for a recent press on a lead that still exists."""
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    response = alice.post("/work/outreach/runs", data={"csrf": csrf, **RUN_FORM})
    run_id = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    store = env.app.config["OUTREACH_STORE"]()
    owner = store_owner(store, run_id)
    pid = next(p["id"] for p in store.prospects(owner, run_id) if p["decision"] == "qualified" and p["contact_email"])
    alice.post(f"/work/outreach/prospects/{pid}/approve", data={"csrf": csrf})
    with alice.session_transaction() as sess:
        sess["outreach_setup"] = {**sess["outreach_setup"], "at": 1}   # pressed long ago
    r = alice.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM})
    assert r.headers["Location"].endswith("/work/outreach") and store.drafts(owner, run_id) == []


def test_typed_offer_picks_the_buyer_kind_before_the_saved_profile(env):
    """Review 5: with Search options left alone, "bookkeeping for restaurants" searches restaurants even when the saved
    profile says contractors and trades."""
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    store = env.app.config["OUTREACH_STORE"]()
    owner = "id-alice@test.co"
    store.save_profile(owner, website="https://mine.example/", business_name="Mine",
                       profile={"service": "AI receptionist for trades", "buyer_kind": "trades"}, facts=[])
    store.confirm_profile(owner)
    page = text(alice.get("/work/outreach"))
    assert '<option value="trades" selected>' not in page
    response = alice.post("/work/outreach/runs", data={"csrf": csrf, "service": "bookkeeping for restaurants",
                                                       "where": "Fresno", "count": "3", "buyer_kind": ""})
    run_id = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    assert store.run(owner, run_id)["inputs"]["buyer_kind"] == "restaurants"
    # nothing typed that names a kind: the saved profile is the fallback
    response = alice.post("/work/outreach/runs", data={"csrf": csrf, "service": "AI receptionist", "where": "Fresno",
                                                       "count": "3", "buyer_kind": ""})
    run_id = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    assert store.run(owner, run_id)["inputs"]["buyer_kind"] == "trades"


def test_blocked_action_comes_before_write():
    p = {"id": 1, "contact_email": "a@b.example", "email_status": "published", "decision": "qualified", "details": {}}
    assert cards.action(p, None, blocked=True)["kind"] == "blocked"
    assert cards.action(p, None)["kind"] == "write"


# ------------------------------------------------------------------ review fixes, round 2 (PR 133)
def test_quote_request_form_is_offered_as_the_contact_form(tmp_path):
    store, _deps, run_id = run_search(tmp_path, service_inputs(),
                                      [Candidate("Ridge Roofing", "https://quoteform.example/", "openstreetmap")])
    p = store.prospects("alice", run_id)[0]
    assert p["details"]["contact_form"] == {"url": "https://quoteform.example/contact.html"}
    assert cards.action(p, None) == {"kind": "form", "label": "Open contact form", "href": "https://quoteform.example/contact.html"}


def test_newsletter_only_site_gets_visit_website_not_a_contact_form(tmp_path):
    store, _deps, run_id = run_search(tmp_path, service_inputs(),
                                      [Candidate("Oakline Roofing", "https://newsonly.example/", "openstreetmap")])
    p = store.prospects("alice", run_id)[0]
    assert not p["details"].get("contact_form")
    assert cards.action(p, None) == {"kind": "site", "label": "Visit website", "href": "https://newsonly.example/"}


def test_form_kinds():
    def kinds(html):
        return parse("https://x.example/", html).forms
    assert kinds("<form><input type='email' name='email'><button>Subscribe</button></form>") == ["newsletter"]
    assert kinds("<form class='newsletter'><input name='first_name'><input name='last_name'><input type='email' name='email'></form>") == ["newsletter"]
    assert kinds("<form action='/search'><input name='q'></form>") == ["search"]
    assert kinds("<form><input name='name'><input type='email' name='email'><textarea name='message'></textarea></form>") == ["inquiry"]
    assert kinds("<form id='service-request'><input name='name'><input name='email'></form>") == ["inquiry"]
    assert kinds("<form><input name='name'><input type='tel' name='phone'></form>") == ["inquiry"]


def test_mixed_run_counts_match_in_summary_and_finish_message():
    """A strong lead with an email to review, a strong lead whose address unsubscribed, a phone-only lead and a weak
    lead with an email to write: email found is 3, ready to email is 2, and the message uses the same numbers."""
    def lead(i, **over):
        return {"id": i, "organization": f"Biz {i}", "decision": "qualified", "contact_email": None, "email_status": None,
                "fit_score": None, "evidence": [], **over}
    match = {"quote": "We need this.", "url": "https://a.example/", "terms": ["need"]}
    prospects = [
        lead(1, contact_email="a@a.example", email_status="published", details={"lead": True, "match": match}),
        lead(2, contact_email="b@b.example", email_status="published", details={"lead": True, "match": match}),
        lead(3, details={"lead": True, "match": match, "phones": [{"value": "(559) 555-0100"}]}),
        lead(4, contact_email="d@d.example", email_status="published", details={"lead": True}),
    ]
    drafts = [{"id": 10, "prospect_id": 1, "status": "proposed"}]
    good, weaker = cards.build(prospects, drafts, fit_min=6, blocked={2})
    t = cards.tally(good, weaker)
    assert t == {"good": 3, "typed": 0, "weaker": 1, "total": 4, "email_found": 3, "ready_to_email": 2, "named": 0,
                 "business": 2, "to_call": 1, "emailed": 0}
    assert cards.finish_message(t, 10, False) == ("Found 4 of the 10 businesses you asked for: 3 good matches and 1 weaker. "
                                                  "Add nearby cities or ZIP codes to find more.")
    assert cards.finish_message({**t, "total": 10}, 10, False).startswith("Found 10 of the 10")


def test_finished_run_page_shows_one_set_of_counts(env):
    """On a finished run the summary line and the message under it agree, and a blocked address is found but not ready."""
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    response = alice.post("/work/outreach/runs", data={"csrf": csrf, **RUN_FORM, "count": "10"})
    run_id = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    store = env.app.config["OUTREACH_STORE"]()
    owner = store_owner(store, run_id)
    p = next(p for p in store.prospects(owner, run_id) if p["decision"] == "qualified" and p["contact_email"])
    store.suppress(owner, p["contact_email"], "unsubscribed")
    html = text(alice.get(f"/work/outreach/runs/{run_id}"))
    summary = re.search(r'<p class="ui-leads-summary" id="or-counts">(.*?)</p>', html, re.S).group(1)
    summary += re.search(r'id="or-breakdown">(.*?)</p>', html, re.S).group(1)   # 2026-12-22: the detail is in "How this search went"
    good = int(re.search(r"(\d+) good match", summary).group(1))
    weaker = int((re.search(r"(\d+) weaker", summary) or re.match("()", "0")).group(1) or 0)
    found = int(re.search(r"(\d+) email found", summary).group(1))
    ready = int(re.search(r"(\d+) ready to email", summary).group(1))
    assert found == ready + 1
    finish = re.search(r'<p class="ui-note" id="or-finish">(.*?)</p>', html, re.S).group(1)
    # 2026-12-13: the free path counts businesses ready to email toward the 10; calls are reported apart
    calls = int(re.search(r"(\d+) to call", summary).group(1)) if "to call" in summary else 0
    assert f"Found {ready} of the 10 businesses ready to email you asked for, plus {calls} to call." in finish
    assert "Only" not in finish and "leads found" not in finish
