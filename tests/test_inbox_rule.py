"""2026-12-13 (owner): one rule for which published addresses count as ready to email.

A general inquiry inbox the business published itself (info@, contact@...) counts toward the email-ready target when
the business fits; a designated inbox (billing@, careers@...) does not, unless the page says it is for vendors. The
search's stopping counter, the cards and the finished message all use cards.email_group, so they cannot drift apart."""

from __future__ import annotations

from test_leads_map_paging import LIMITS, Fetcher
from test_nationwide_search import nationwide, unsited

from gambit.insights.ledger import AiLedger
from gambit.outreach import cards, runs
from gambit.outreach.config import OutreachConfig
from gambit.outreach.sources import Candidate, Found
from gambit.outreach.store import OutreachStore
from gambit.research.safe_fetch import FetchedPage

# what each test business publishes on its own site, by host
MAIL = {
    "info": "<p>Questions? Email <a href='mailto:info@info.example'>info@info.example</a></p>",
    "billing": "<p>Invoices: <a href='mailto:billing@billing.example'>billing@billing.example</a></p>",
    "careers": "<p>Join our crew: <a href='mailto:careers@careers.example'>careers@careers.example</a></p>",
    "vendor": "<h2>Vendors and service providers</h2><p>Send proposals to "
              "<a href='mailto:billing@vendor.example'>billing@vendor.example</a></p>",
    "named": "<p>Maria Lopez, Owner: <a href='mailto:maria@named.example'>maria@named.example</a></p>",
    "gmail": "<p>Email us: <a href='mailto:gmailplumbing@gmail.com'>gmailplumbing@gmail.com</a></p>",
}


class InboxFetcher(Fetcher):
    """A plumber that misses calls after hours (a fit for an AI receptionist) and publishes one address."""

    def fetch_page(self, url):
        key = self.host.split(".")[0]
        return FetchedPage(url=url, html=f"<html><body><h1>{key.title()} Plumbing</h1><p>Drain cleaning anywhere in the "
                                         "West.</p><p>We answer calls 7am to 5pm. After hours, leave a message.</p>"
                                         f"{MAIL[key]}</body></html>")


def site(key):
    return Candidate(f"{key.title()} Plumbing", f"https://{key}.example/", "openstreetmap", phone="+1 559-555-0199")


def run(tmp_path, pool, count):
    deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}), ledger=AiLedger(tmp_path / "ai.db"),
                        limits=LIMITS, candidates=lambda inputs: Found(pool), fetcher_factory=InboxFetcher,
                        more_candidates=lambda inputs, n, only: Found())
    store = OutreachStore(tmp_path / "o.db")
    run_id = store.create_run("alice", nationwide(count))
    runs.execute("alice", run_id, store=store, deps=deps)
    prospects = {p["organization"]: p for p in store.prospects("alice", run_id)}
    good, weaker = cards.build(list(prospects.values()), store.drafts("alice", run_id), deps.fit_min)
    return store.run("alice", run_id), prospects, cards.tally(good, weaker), {c["prospect"]["organization"]: c for c in good + weaker}


def test_an_eligible_info_inbox_counts_once_and_is_not_a_call(tmp_path):
    the_run, prospects, tally, by_org = run(tmp_path, [site("info"), *unsited(1)], count=3)
    info = prospects["Info Plumbing"]
    assert info["decision"] == "held" and info["contact_email"] == "info@info.example"   # held for approval, as before
    assert cards.email_group(info) == "business"
    assert by_org["Info Plumbing"]["action"]["kind"] == "write"
    # the counter, the cards and the finished message agree: 1 business inbox, and only the handyman to call
    assert the_run["message"].startswith("Only 1 of 3 businesses ready to email found, plus 1 to call:")
    assert the_run["message"].endswith("Ready to email: 0 named contacts and 1 business inbox.")
    assert (tally["ready_to_email"], tally["named"], tally["business"], tally["to_call"]) == (1, 0, 1, 1)
    msg = cards.finish_message(tally, 3, False, ready_target=True, nationwide=True, run_message=the_run["message"])
    assert "1 of the 3 businesses ready to email you asked for, plus 1 to call. Ready to email: 0 named contacts " \
           "and 1 business inbox." in msg


def test_the_same_inbox_twice_counts_once(tmp_path):
    the_run, _, _, _ = run(tmp_path, [site("info"), Candidate("Info Plumbing West", "https://info.example/", "openstreetmap")],
                           count=2)
    assert the_run["message"].startswith("Only 1 of 2 businesses ready to email found")


def test_a_named_contact_and_a_business_inbox_are_said_apart(tmp_path):
    the_run, prospects, tally, _ = run(tmp_path, [site("named"), site("info")], count=2)
    assert cards.email_group(prospects["Named Plumbing"]) == "named"
    assert the_run["message"] == ("2 of 2 businesses ready to email found, plus 0 to call. Ready to email: 1 named "
                                  "contact and 1 business inbox.")
    assert (tally["named"], tally["business"]) == (1, 1)


def test_an_address_without_a_published_name_is_a_business_inbox(tmp_path):
    """The business's own name at a free mail service is not a person's address."""
    _, prospects, tally, _ = run(tmp_path, [site("gmail")], count=1)
    assert cards.email_group(prospects["Gmail Plumbing"]) == "business" and tally["business"] == 1


def test_billing_and_careers_inboxes_do_not_count(tmp_path):
    the_run, prospects, tally, by_org = run(tmp_path, [site("billing"), site("careers")], count=2)
    for org in ("Billing Plumbing", "Careers Plumbing"):
        assert not prospects[org]["contact_email"] and cards.email_group(prospects[org]) == ""
        assert by_org.get(org, {}).get("action", {}).get("kind") not in cards.READY_TO_EMAIL
    assert the_run["message"].startswith("Only 0 of 2 businesses ready to email found")
    assert tally["ready_to_email"] == 0


def test_a_designated_inbox_counts_when_the_page_says_it_is_for_vendors(tmp_path):
    the_run, prospects, tally, _ = run(tmp_path, [site("vendor")], count=1)
    vendor = prospects["Vendor Plumbing"]
    assert vendor["contact_email"] == "billing@vendor.example" and cards.email_group(vendor) == "business"
    assert the_run["message"].startswith("1 of 1 businesses ready to email found")
    assert (tally["ready_to_email"], tally["business"]) == (1, 1)


def test_a_general_inbox_on_a_business_that_does_not_fit_is_not_ready():
    weak = {"id": 1, "decision": "held", "contact_email": "info@x.example", "email_status": "published",
            "reason": "general inbox info@x.example may not reach the right person", "details": {}, "evidence": []}
    assert cards.email_group(weak) == ""   # no evidence tied to the offer: not ready, and no Write email
    assert cards.action(weak, None)["kind"] != "write"
    fits = {**weak, "details": {"needs": [{"fits": True, "gap": "Calls after hours go to voicemail."}]}}
    assert cards.email_group(fits) == "business" and cards.action(fits, None)["kind"] == "write"
    assert cards.email_group(fits, blocked=True) == "" and cards.action(fits, None, blocked=True)["kind"] == "blocked"
