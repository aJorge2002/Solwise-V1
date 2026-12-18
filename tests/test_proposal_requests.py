"""Published proposal requests (2026-12-15): buyer request -> qualified lead -> outreach draft for review, offline.

Replays ten real, published requests (``proposal_request_fixtures``) at a fixed date. Drafting uses the existing Outreach
draft flow (``runs.make_draft`` with the free offline writer) in a temporary store, with both outbound adapters blocked
and counted. Nothing is sent, accepted, scheduled or queued, and no live record is touched.
"""

from __future__ import annotations

import dataclasses
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from unittest import mock

import pytest
from proposal_request_fixtures import BY_KEY, EXPECTED, REPLAY_DATE, REQUESTS

from gambit.insights.ledger import AiLedger, Limits
from gambit.outreach import runs, sending
from gambit.outreach.buyers import ANYWHERE, RunInputs
from gambit.outreach.config import OutreachConfig
from gambit.outreach.proposal_requests import (CHECKS, NOT_LISTED, UNLISTED_BUDGET, Evidence, designated_emails,
                                               lead_card, qualify)
from gambit.outreach.qualify import Decision, EvidenceItem
from gambit.outreach.store import OutreachStore

OWNER = "solo-test@solwise.invalid"   # a synthetic Solwise account
LIMITS = Limits(user_daily_micro=0, user_total_micro=0, user_credits=0, app_daily_micro=0, app_monthly_micro=0)
# What the solo operator offers, and the buyer's own words each draft opens with (exact quotes from the request).
OFFERS = {
    "sos": ("independent governance evaluation",
            "the International Board is commissioning this independent review to evaluate governance effectiveness, "
            "safeguarding oversight, and federation-wide representation"),
    "kepler": ("online course design",
               "Kepler College, a competency-based university rooted in African knowledge, invites proposals to design "
               "two online undergraduate courses"),
}


# ------------------------------------------------------------------ the isolated draft flow
@contextmanager
def outbound_blocked():
    """Every outbound adapter counts the attempt and refuses it."""
    calls: list[str] = []

    def refuse(name):
        def send(self, *args, **kwargs):
            calls.append(name)
            raise AssertionError(f"outbound delivery attempted through {name}")
        return send

    with mock.patch.object(sending.LocalOutbox, "send", refuse("local_outbox")), \
            mock.patch.object(sending.GmailAdapter, "send", refuse("gmail")):
        yield calls


def run_isolated(tmp_path: Path) -> dict:
    """Qualify every request, then draft only the qualified ones through the existing Outreach flow."""
    tmp_path = Path(tmp_path)
    outbox = tmp_path / "outbox"
    config = OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo", "GAMBIT_OUTREACH_OUTBOX_DIR": str(outbox)})
    deps = runs.RunDeps(config=config, ledger=AiLedger(tmp_path / "ai.db"), limits=LIMITS,
                        candidates=lambda inputs: [], fetcher_factory=lambda url: None, writer=None)
    store = OutreachStore(tmp_path / "outreach.db")
    store.save_sender(OWNER, business_name="[Your business name]", sender_name="[Your name]",
                      postal_address="[Your postal address]", reply_to="", alternatives={},
                      facts=[{"id": "S1", "text": "[Your most relevant past project, in one sentence]", "approved": True}])
    qualified, review, drafts = [], [], {}
    with outbound_blocked() as calls:
        for request in REQUESTS:
            result = qualify(request, REPLAY_DATE)
            if not result.may_draft:
                review.append(result)
                continue
            qualified.append(result)
            service, quote = OFFERS[request.key]
            inputs = RunInputs(service=service, cities=(ANYWHERE,), zips=(), buyer_kind="other", extra_words=(),
                               next_step="a short call to confirm the scope", count=1)
            run_id = store.create_run(OWNER, inputs)
            email = designated_emails(request)[0]   # only the address designated for proposals
            decision = Decision("qualified", f"Published request: {request.deliverable}", demand_level="fit",
                                contact_email=email, email_status="published", next_action="Email them",
                                evidence=[EvidenceItem("R1", "request", request.source_url, quote,
                                                       "2026-12-15T00:00:00Z")])
            pid = store.add_prospect(OWNER, run_id, request.buyer, email.split("@", 1)[1], request.source_url,
                                     "published_request", decision)
            prospect = store.prospect(OWNER, pid)
            draft_id = runs.make_draft(OWNER, run_id, prospect, store.sender(OWNER), inputs, store=store, deps=deps,
                                       meter=runs._Meter(OWNER, deps))
            store.update_run(OWNER, run_id, status="done", qualified=1, drafted=1)   # one run per lead, closed after
            drafts[request.key] = (run_id, store.draft(OWNER, draft_id))
    return {"store": store, "deps": deps, "outbox": outbox, "calls": calls, "qualified": qualified, "review": review,
            "drafts": drafts}


@pytest.fixture
def flow(tmp_path):
    return run_isolated(tmp_path)


# ------------------------------------------------------------------ 1. show the lead
@pytest.mark.parametrize("request_", REQUESTS, ids=lambda r: r.key)
def test_every_lead_shows_buyer_deliverable_budget_deadline_link_and_email_with_its_source(request_):
    card = lead_card(request_)
    assert card["buyer"] and card["deliverable"]
    assert card["request_link"].startswith("https://")
    # Only an address the buyer's own submission instruction names is shown as the proposal email (2026-12-17).
    assert card["proposal_emails"] == list(designated_emails(request_))
    assert card["proposal_email"] == (", ".join(card["proposal_emails"]) or NOT_LISTED)
    assert card["contact_evidence_url"] == request_.source_url   # the source link travels with the contact evidence
    assert card["budget"] == ("Up to USD 150,000" if request_.key == "rise" else NOT_LISTED)
    assert UNLISTED_BUDGET == NOT_LISTED
    assert card["deadline"] and card["deadline"] != NOT_LISTED


def test_deadlines_keep_their_published_time_zone():
    shown = {key: lead_card(BY_KEY[key])["deadline"] for key in ("adf", "femnet_56", "kepler", "rise", "csa")}
    assert shown["adf"] == "Dec 16, 2026, 5 p.m. EAT"
    assert shown["femnet_56"] == "Dec 17, 2026 (no time or time zone published)"
    assert shown["kepler"] == "Dec 30, 2026, close of business Kigali time"
    assert shown["rise"] == "Jan 18, 2027, 5 p.m. Pacific"
    assert "conflicting" in shown["csa"]


def test_requirements_that_affect_a_solo_operator_are_preserved():
    assert "Be a legally registered consulting firm or organization" in lead_card(BY_KEY["adf"])["solo_requirements"]
    assert "Independent CPA firm" in lead_card(BY_KEY["y2y"])["solo_requirements"]
    assert any("tax clearance" in r for r in lead_card(BY_KEY["csa"])["solo_requirements"])
    assert any("insurance" in r for r in lead_card(BY_KEY["rise"])["solo_requirements"])
    assert any("Africa-based" in r for r in lead_card(BY_KEY["kepler"])["solo_requirements"])
    assert any("31 December 2023" in r for r in lead_card(BY_KEY["sos"])["solo_requirements"])


def test_published_subject_lines_and_references_are_kept():
    assert lead_card(BY_KEY["femnet_56"])["subject_line"].startswith("FNT/EOI/56/2026: ")
    assert lead_card(BY_KEY["femnet_57"])["reference"] == "FNT/EOI/57/2026"
    assert lead_card(BY_KEY["kepler"])["subject_line"] == "RFP: African Philosophy and Politics & Economics Courses"


# ------------------------------------------------------------------ 2. qualify before drafting
@pytest.mark.parametrize("request_", REQUESTS, ids=lambda r: r.key)
def test_each_request_lands_where_its_evidence_puts_it(request_):
    result = qualify(request_, REPLAY_DATE)
    assert result.status == EXPECTED[request_.key], [(c.name, c.reason) for c in result.problems()]
    assert [c.name for c in result.checks] == list(CHECKS)


def test_only_requests_with_every_check_passing_may_draft():
    for request in REQUESTS:
        result = qualify(request, REPLAY_DATE)
        assert result.may_draft == all(c.result == "pass" for c in result.checks)


@pytest.mark.parametrize("request_", REQUESTS, ids=lambda r: r.key)
def test_a_replayed_request_is_never_counted_as_currently_open(request_):
    result = qualify(request_, REPLAY_DATE)
    assert result.currently_open is None
    assert "replayed" in result.open_label


def test_every_fixture_is_open_on_the_replay_date():
    for request in REQUESTS:
        assert qualify(request, REPLAY_DATE).checks[0].result == "pass", request.key


def test_an_expired_request_cannot_advance_to_drafting():
    late = qualify(BY_KEY["adf"], date(2026, 12, 18))   # ADF closed Dec 16, 5 p.m. EAT
    assert (late.status, late.may_draft) == ("closed", False)
    assert late.open_label.startswith("Closed by")
    expired_sos = qualify(BY_KEY["sos"], date(2026, 12, 25))   # a date-only Dec 22 deadline, read in every zone
    assert (expired_sos.status, expired_sos.may_draft) == ("closed", False)


def test_a_deadline_on_the_replay_date_in_some_time_zones_needs_review():
    edge = qualify(BY_KEY["adf"], date(2026, 12, 16))   # the replay date may be after 5 p.m. EAT somewhere
    assert edge.status == "needs_review" and not edge.may_draft


def test_unconfirmed_remote_eligibility_cannot_advance_to_drafting():
    csa = qualify(BY_KEY["csa"], REPLAY_DATE)
    assert not csa.may_draft
    reasons = {c.name: c.result for c in csa.problems()}
    assert reasons["fully_remote"] == "review"
    assert reasons["deadline_clear"] == "review"   # conflicting cutoff times
    remote_unconfirmed = dataclasses.replace(BY_KEY["sos"], remote=Evidence("not_stated", "", BY_KEY["sos"].source_url))
    assert not qualify(remote_unconfirmed, REPLAY_DATE).may_draft


@pytest.mark.parametrize("field", ["remote", "project_based", "direct_proposals", "solo_eligibility"])
@pytest.mark.parametrize("state", ["not_stated", "conflicting", "not_open"])
def test_missing_or_conflicting_evidence_needs_review(field, state):
    weakened = dataclasses.replace(BY_KEY["sos"], **{field: Evidence(state, "", BY_KEY["sos"].source_url)})
    result = qualify(weakened, REPLAY_DATE)
    assert result.status == "needs_review" and not result.may_draft


def test_a_request_without_a_published_email_needs_review():
    for change in ({"proposal_emails": ()}, {"contact_evidence_url": ""}):
        assert not qualify(dataclasses.replace(BY_KEY["sos"], **change), REPLAY_DATE).may_draft


def test_review_reasons_are_specific():
    reasons = {key: {c.name for c in qualify(BY_KEY[key], REPLAY_DATE).problems()} for key in EXPECTED}
    assert reasons["adf"] == {"solo_eligible"}
    assert reasons["femnet_56"] == reasons["femnet_57"] == reasons["helpage"] == {"fully_remote"}
    # 2026-12-17: these instructions do not name the address, so no email is designated for proposals.
    assert reasons["rise"] == {"fully_remote", "contact_evidence"}
    assert reasons["kepler"] == {"contact_evidence"}
    assert reasons["y2y"] == {"project_based", "solo_eligible", "contact_evidence"}
    assert reasons["africanenda"] == {"fully_remote", "solo_eligible", "contact_evidence"}
    assert reasons["csa"] == {"deadline_clear", "fully_remote", "solo_eligible"}
    assert reasons["sos"] == set()


# ------------------------------------------------------------------ 3. draft for review, in isolation
def test_only_qualified_leads_get_drafts_and_review_cases_stay_separate(flow):
    assert sorted(q.key for q in flow["qualified"]) == ["sos"]
    assert sorted(drafts := flow["drafts"]) == ["sos"]
    assert {q.key for q in flow["review"]} == {k for k, v in EXPECTED.items() if v == "needs_review"}
    review_buyers = {BY_KEY[q.key].buyer for q in flow["review"]} - {BY_KEY["sos"].buyer, BY_KEY["kepler"].buyer}
    for run_id, _draft in drafts.values():
        assert {p["organization"] for p in flow["store"].prospects(OWNER, run_id)}.isdisjoint(review_buyers)


def test_drafts_are_saved_for_user_review_only(flow):
    store = flow["store"]
    for key, (run_id, draft) in flow["drafts"].items():
        assert draft["status"] in ("proposed", "held"), key   # never accepted, scheduled or sent
        assert draft["body"].strip() and draft["subject"].strip()
        assert store.send_record(OWNER, draft["id"]) is None
        assert designated_emails(BY_KEY[key])[0].lower() == store.prospect(OWNER, draft["prospect_id"])["contact_email"]


def test_the_draft_opens_with_the_buyers_own_request(flow):
    # 2026-12-17: request evidence is attributed to the request and quoted as posted, hyphens included.
    for key, (_run_id, draft) in flow["drafts"].items():
        assert draft["body"].startswith(f'The posted request for proposals says, "{OFFERS[key][1]}."'), key
        assert "R1" in draft["facts_used"]


def test_outbound_delivery_recorded_zero_calls_and_the_outbox_is_empty(flow):
    assert flow["calls"] == []
    outbox = flow["outbox"]
    assert not outbox.exists() or not any(outbox.rglob("*"))
    assert flow["deps"].ledger.latest_request() is None   # no paid call was even reserved


def test_the_blocker_would_have_caught_a_send(tmp_path):
    with outbound_blocked() as calls:
        with pytest.raises(AssertionError):
            sending.LocalOutbox(tmp_path / "outbox", OWNER).send(None, "key")   # type: ignore[arg-type]
    assert calls == ["local_outbox"] and not (tmp_path / "outbox").exists()


# ------------------------------------------------------------------ 4. the direct-proposal slice, end to end (2026-12-17)
SOS_EMAIL = "Rosana.Martinelli@sos-kd.org"


def test_the_sos_lead_card_shows_need_link_budget_deadline_and_designated_email():
    card = lead_card(BY_KEY["sos"])
    assert card["deliverable"] == "Independent evaluation of the federation's governance reform"
    assert card["request_link"] == BY_KEY["sos"].source_url
    assert card["budget"] == NOT_LISTED                      # SOS posts no amount; it asks for a financial offer
    assert card["quote_instructions"] == "Financial offer stating your daily rate and total fees"
    assert card["deadline"] == "Dec 22, 2026 (no time or time zone published)"
    assert card["proposal_email"] == SOS_EMAIL
    assert SOS_EMAIL in card["proposal_email_evidence"]       # the buyer's own words name the address
    assert card["paid_requirements"] == []


def test_a_missing_deadline_shows_not_listed_and_cannot_advance():
    no_deadline = dataclasses.replace(BY_KEY["sos"], deadline=None)
    assert lead_card(no_deadline)["deadline"] == NOT_LISTED
    result = qualify(no_deadline, REPLAY_DATE)
    assert result.status == "needs_review" and not result.may_draft
    assert {c.name for c in result.problems()} == {"open_on_replay_date", "deadline_clear"}


def test_a_request_that_requires_paying_a_second_service_is_excluded():
    paid = dataclasses.replace(BY_KEY["sos"], paid_requirements=("Buy a tender portal subscription to submit",))
    result = qualify(paid, REPLAY_DATE)
    assert (result.status, result.may_draft) == ("excluded", False)
    assert [c.name for c in result.problems()] == ["response_free"]
    assert lead_card(paid)["paid_requirements"] == ["Buy a tender portal subscription to submit"]


def test_a_generic_inbox_not_named_in_the_submission_instruction_is_not_permission():
    generic = dataclasses.replace(BY_KEY["sos"], proposal_emails=("info@sos-kd.org",))
    assert designated_emails(generic) == ()
    assert lead_card(generic)["proposal_email"] == NOT_LISTED
    assert not qualify(generic, REPLAY_DATE).may_draft
    # Only the named address is designated when a generic inbox is listed beside it.
    both = dataclasses.replace(BY_KEY["sos"], proposal_emails=("info@sos-kd.org", SOS_EMAIL))
    assert designated_emails(both) == (SOS_EMAIL,)


@pytest.mark.parametrize("url", ["https://www.freelancer.com/projects/governance-review",
                                 "https://www.upwork.com/jobs/~01abc", "https://fiverr.com/requests/1"])
def test_a_marketplace_listing_is_not_permission_to_email(url):
    listed = dataclasses.replace(
        BY_KEY["sos"], source_url=url, contact_evidence_url=url,
        direct_proposals=Evidence("confirmed", f"Email your proposal to {SOS_EMAIL}", url))
    assert designated_emails(listed) == ()
    assert not qualify(listed, REPLAY_DATE).may_draft


def test_an_unconfirmed_submission_instruction_designates_nothing():
    for state in ("not_stated", "conflicting", "not_open"):
        weak = dataclasses.replace(BY_KEY["sos"], direct_proposals=Evidence(
            state, BY_KEY["sos"].direct_proposals.excerpt, BY_KEY["sos"].source_url))
        assert designated_emails(weak) == ()


def test_the_sos_draft_is_for_review_only_and_nothing_is_sent_or_queued(flow):
    store = flow["store"]
    run_id, draft = flow["drafts"]["sos"]
    assert draft["status"] in ("proposed", "held")             # never accepted, so never picked up for sending
    assert draft["subject"].strip() and draft["body"].strip()
    assert store.prospect(OWNER, draft["prospect_id"])["contact_email"] == SOS_EMAIL.lower()
    assert store.send_record(OWNER, draft["id"]) is None        # no send started
    assert store.due_followups(OWNER, "2099-01-01T00:00:00") == []   # no follow up scheduled
    assert store.call_list(OWNER, "2099-01-01T00:00:00") == []       # nothing added to the call list
    assert flow["calls"] == [] and flow["deps"].ledger.latest_request() is None


def _named(address, instruction):
    """SOS with ``address`` as its published email and ``instruction`` as the buyer's submission words."""
    return dataclasses.replace(BY_KEY["sos"], proposal_emails=(address,),
                               direct_proposals=dataclasses.replace(BY_KEY["sos"].direct_proposals, excerpt=instruction))


@pytest.mark.parametrize("address,instruction", [
    ("info@buyer.example", "Email your proposal to grantsinfo@buyer.example."),        # a longer local part
    ("bids@buyer.example", "Email your proposal to bids@buyer.example.org only."),    # a longer domain
    ("bids@buyer.example", "Email your proposal to bids@buyer.example-mail.org."),
    ("bids@buyer.example", "Email your proposal to old.bids@buyer.example."),
    ("bids@buyer.example", "Email your proposal to bids@buyer.example@relay.example."),
], ids=["local-part", "domain", "hyphenated-domain", "dotted-local-part", "second-at"])
def test_an_address_inside_a_longer_one_is_not_designated(address, instruction):
    """2026-12-17 (review): the instruction must name the complete address; a substring of another address does not
    count, so the request needs review."""
    request = _named(address, instruction)
    assert designated_emails(request) == ()
    assert not qualify(request, REPLAY_DATE).may_draft


@pytest.mark.parametrize("instruction", [
    "Email your proposal to bids@buyer.example.",
    "Email your proposal to bids@buyer.example, with your CV.",
    "Email your proposal to bids@buyer.example; no other channel.",
    "Proposals go to (bids@buyer.example) by the deadline!",
    "Send it to <bids@buyer.example>?",
    "Email: BIDS@Buyer.Example",
    "Submit to mailto:bids@buyer.example before noon.",
], ids=["period", "comma", "semicolon", "parentheses", "angle-brackets", "case", "mailto"])
def test_a_complete_address_followed_by_punctuation_is_designated(instruction):
    request = _named("bids@buyer.example", instruction)
    assert designated_emails(request) == ("bids@buyer.example",)
    assert qualify(request, REPLAY_DATE).may_draft
