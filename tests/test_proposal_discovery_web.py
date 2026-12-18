"""The private discovery view of verified proposal requests (Phase 3, 2026-12-18).

A hand-kept file of requests verified against the buyers' own postings is shown to a signed-in owner, who can take one
request into the existing Phase 2 review flow. Taking it copies the verified details and confirms nothing: the owner
still confirms every fact against the posting, and the Phase 2 checks still decide whether it may be drafted.
Checks: the list and its verified details, records that cannot be shown, a closed request, taking one, a stale page,
an owner who already has a request, private access, CSRF and same-origin, owner scoping and nothing sent. Demo mode, a
temporary data folder, fictional fixtures, outbound adapters blocked and counted; no network and no AI call.
"""

from __future__ import annotations

import html as htmllib
import re

import pytest
from proposal_discovery_fixtures import CLOSED, OPEN, record, without, write
from test_outreach_web import OutEnv, text
from test_proposal_manual_web import (ALL_CONFIRMED, REQUEST, all_drafts, enter, nothing_sent, ready, shown_url,
                                      stores)
from test_proposal_requests import outbound_blocked

LIST = "/work/outreach/proposal-discovery"
MANUAL = "/work/outreach/proposal-request"


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def folder(env):
    return env.app.config["OUTREACH_STORE"]().path.parent


def listing(client):
    return htmllib.unescape(text(client.get(LIST)))


def take_form(client, key):
    """The take URL and the version the shown page posts for ``key``."""
    html = text(client.get(LIST))
    found = re.search(rf'action="({LIST}/{re.escape(key)}/take)".*?name="version" value="([0-9a-f]+)"', html, re.S)
    assert found, f"the page offers no take form for {key}"
    return found.group(1), found.group(2)


def test_the_list_and_take_are_private_when_signed_out(env):
    anon = env.app.test_client()
    for method, path in (("get", LIST), ("post", f"{LIST}/{OPEN['key']}/take")):
        response = getattr(anon, method)(path, data={} if method == "post" else None)
        assert response.status_code == 302 and "/login" in response.headers["Location"], path


def test_without_a_file_the_list_says_none_are_verified(env):
    client, _ = ready(env)
    html = listing(client)
    assert "Private to you." in html and "No verified requests are listed." in html
    assert "Take into review" not in html


def test_the_list_shows_the_verified_details_and_the_buyers_words(env):
    write(folder(env), [OPEN])
    client, _ = ready(env)
    html = listing(client)
    f, e = OPEN["fields"], OPEN["evidence"]
    for part in (f["buyer"], f["scope"], f["source_url"], f["budget"], "Jan 18, 2099, 5 p.m. UTC-8", f["deadline_text"],
                 f["email"], f["instruction"], e["remote"], e["solo"], e["project"], e["free"], e["geography"],
                 "Verified against the posting on 2098-12-18", "from the verified deadline; not checked live",
                 "Take into review"):
        assert part in html, part
    assert 'rel="noopener noreferrer" target="_blank"' in html and "you entered" not in html
    assert "does not open the links or check them live" in html
    for word in ("Approve", "Queue", "Send now", ">Send<"):
        assert word not in html


def test_records_that_do_not_meet_the_criteria_are_not_shown(env):
    bad = [
        record(OPEN, buyer="Unnamed Email Org", instruction="Apply through our portal."),   # instruction names no email
        record(OPEN, buyer="No Zone Org", deadline_tz=""),                                   # no published time zone
        record(OPEN, buyer="No Cutoff Org", deadline_time=""),                               # no cutoff time
        record(OPEN, buyer="Paid Portal Org", paid="Register on the paid tender portal."),   # a paid second service
        record(OPEN, buyer="Bad Link Org", source_url="ftp://bad.example"),                  # not a public web link
        {**OPEN, "key": "no-evidence", "evidence": {}},                                      # no remote or solo words
        "not a record",
    ]
    write(folder(env), [*bad, OPEN])
    client, _ = ready(env)
    html = listing(client)
    assert OPEN["fields"]["buyer"] in html
    for name in ("Unnamed Email Org", "No Zone Org", "No Cutoff Org", "Paid Portal Org", "Bad Link Org"):
        assert name not in html, name
    assert html.count("Take into review") == 1
    assert "7 records in the file could not be shown" in html


def test_an_unreadable_file_shows_nothing_and_says_so(env):
    (folder(env) / "proposal_discovery.json").write_text("{not json", encoding="utf-8")
    client, _ = ready(env)
    html = listing(client)
    assert "The list of verified requests could not be read." in html and "Take into review" not in html


def test_a_closed_request_is_marked_and_cannot_be_taken(env):
    write(folder(env), [CLOSED])
    client, csrf = ready(env)
    html = listing(client)
    assert CLOSED["fields"]["buyer"] in html and "Closed" in html and "Take into review" not in html
    response = client.post(f"{LIST}/{CLOSED['key']}/take", data={"csrf": csrf, "version": "0" * 12})
    assert response.status_code == 409
    assert stores(env)[2].get("id-solo@test.co") is None


def test_taking_a_request_copies_the_details_and_confirms_nothing(env):
    write(folder(env), [OPEN])
    client, csrf = ready(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        url, version = take_form(client, OPEN["key"])
        response = client.post(url, data={"csrf": csrf, "version": version})
        assert response.status_code == 303 and response.headers["Location"].endswith(MANUAL)
        review = htmllib.unescape(text(client.get(MANUAL)))
        entry = manual.get("id-solo@test.co")
        assert {k: entry["fields"][k] for k in OPEN["fields"]} == OPEN["fields"]   # the verified details, unchanged
        assert entry["confirmed"] == {}                          # nothing is confirmed for the owner
        assert "Taken into review. Open the source and confirm each detail against the posting yourself: nothing was confirmed for you" in review
        assert "Needs review" in review and "Confirm the deadline against the posting." in review
        assert "Draft for review</button>" not in review         # Phase 2 still decides
        refused = client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf})   # the server refuses it too
        assert refused.status_code == 409 and all_drafts(preview) == []
        # The owner confirms against the posting, as for a request they typed in, and may then draft for review.
        assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert ">Draft for review</button>" in text(client.get(MANUAL))
        assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
        [draft] = all_drafts(preview)
        assert draft["status"] == "proposed"                     # waiting for human review
        assert f'"{OPEN["fields"]["quote"]}"' in draft["body"]   # the posting's words, kept intact
        assert preview.prospect(draft["owner_id"], draft["prospect_id"])["contact_email"] == OPEN["fields"]["email"]
        assert "In your review" in listing(client)
        assert preview.send_record(draft["owner_id"], draft["id"]) is None
    nothing_sent(env, calls)
    assert env.app.config["OUTREACH_DEPS_FOR"]("id-solo@test.co").ledger.latest_request() is None   # no AI call


def test_an_owner_who_already_has_a_request_keeps_it(env):
    write(folder(env), [OPEN])
    client, csrf = ready(env)
    enter(client, csrf, confirm=None)                            # a request typed in by hand
    url, version = take_form(client, OPEN["key"])
    response = client.post(url, data={"csrf": csrf, "version": version})
    assert response.status_code == 303
    assert stores(env)[2].get("id-solo@test.co")["fields"]["buyer"] == REQUEST["buyer"]
    assert "You already have a request in review. Start over there to take a different one." in text(client.get(MANUAL))


def test_a_stale_page_takes_nothing(env):
    write(folder(env), [OPEN])
    client, csrf = ready(env)
    url, version = take_form(client, OPEN["key"])
    write(folder(env), [record(OPEN, email="new@harbor-test.example",
                               instruction="Send proposals to new@harbor-test.example.")])   # the record changed
    response = client.post(url, data={"csrf": csrf, "version": version})
    assert response.status_code == 409
    assert "This request changed or left the list since the page was loaded" in htmllib.unescape(text(response))
    assert client.post(f"{LIST}/missing-key/take", data={"csrf": csrf, "version": version}).status_code == 409
    assert stores(env)[2].get("id-solo@test.co") is None


def test_take_needs_csrf_and_the_same_origin(env):
    write(folder(env), [OPEN])
    client, csrf = ready(env)
    url, version = take_form(client, OPEN["key"])
    assert client.post(url, data={"csrf": "wrong", "version": version}).status_code == 403
    assert client.post(url, data={"csrf": csrf, "version": version},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert stores(env)[2].get("id-solo@test.co") is None


def test_taking_is_scoped_to_the_owner(env):
    write(folder(env), [OPEN])
    a, a_csrf = ready(env, "a@test.co")
    b, _ = ready(env, "b@test.co")
    url, version = take_form(a, OPEN["key"])
    assert a.post(url, data={"csrf": a_csrf, "version": version}).status_code == 303
    manual = stores(env)[2]
    assert manual.get("id-a@test.co") is not None and manual.get("id-b@test.co") is None
    assert "In your review" not in listing(b) and "Take into review" in listing(b)


def test_the_phase_2_page_links_to_the_list(env):
    client, _ = ready(env)
    assert f'href="{LIST}"' in text(client.get(MANUAL))


# ---------------------------------------------------------------------------------------- handoff of buyer instructions
def take(client, csrf, key=OPEN["key"]):
    url, version = take_form(client, key)
    assert client.post(url, data={"csrf": csrf, "version": version}).status_code == 303
    return htmllib.unescape(text(client.get(MANUAL)))


def confirm_all(client, csrf):
    assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303


def section(html, marker):
    """The HTML from ``marker`` to the end of its section."""
    start = html.index(marker)
    return html[start:html.index("</section>", start)]


def test_the_list_shows_the_required_subject_and_contract_terms_apart_from_geography(env):
    write(folder(env), [OPEN])
    client, _ = ready(env)
    html = listing(client)
    assert OPEN["subject"]["text"] in html and OPEN["subject"]["instruction"] in html
    terms = section(html, 'id="discovery-terms-')
    for term in OPEN["contract_terms"]:
        assert term["text"] in terms
    assert OPEN["evidence"]["geography"] not in terms                 # its own heading, apart from where to apply
    assert "Showing these terms does not confirm that you meet them." in terms


def test_the_handoff_carries_the_subject_terms_and_deadline_origin_and_confirms_nothing(env):
    write(folder(env), [OPEN])
    client, csrf = ready(env)
    review = take(client, csrf)
    entry = stores(env)[2].get("id-solo@test.co")
    assert entry["confirmed"] == {}
    subject = section(review, 'id="manual-review"')
    assert f"<strong>{OPEN['subject']['text']}</strong>" in subject   # exact, not shortened
    assert OPEN["subject"]["instruction"] in subject
    assert f'href="{OPEN["subject"]["source"]}"' in subject
    terms = review[review.index('id="manual-terms"'):]
    terms = terms[:terms.index("</div>")]
    assert "Contract terms in the posting" in terms
    for term in OPEN["contract_terms"]:
        assert term["text"] in terms and f'href="{term["source"]}"' in terms
    assert "Showing these terms does not confirm that you meet them." in terms
    assert OPEN["evidence"]["geography"] not in terms
    deadline = re.search(r"<dt>Deadline</dt><dd>(.*?)</dd>", review, re.S).group(1)
    assert "Jan 18, 2099, 5 p.m. UTC-8" in deadline and OPEN["fields"]["deadline_text"] in deadline
    assert "from the deadline verified on the list; not checked live" in deadline
    assert "you entered" not in review
    assert re.findall(r'type="checkbox" name="(\w+)" value="yes" checked', review) == []
    assert "Draft for review</button>" not in review


def test_a_request_typed_in_by_hand_still_says_you_entered_it(env):
    client, csrf = ready(env)
    enter(client, csrf, confirm=None)
    html = htmllib.unescape(text(client.get(MANUAL)))
    assert "from the deadline you entered; not checked live" in html
    assert "Required subject" not in html and "Contract terms in the posting" not in html


def test_a_fictional_draft_uses_the_required_subject_unchanged(env):
    write(folder(env), [OPEN])
    client, csrf = ready(env)
    _, preview, _ = stores(env)
    with outbound_blocked() as calls:
        take(client, csrf)
        confirm_all(client, csrf)
        assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
        shown = htmllib.unescape(text(client.get(MANUAL)))
    [draft] = all_drafts(preview)
    assert draft["subject"] == OPEN["subject"]["text"] and draft["status"] == "proposed"
    assert f"<strong>Subject:</strong> {OPEN['subject']['text']}" in shown
    nothing_sent(env, calls)


def test_without_a_required_subject_the_draft_keeps_the_fallback(env):
    write(folder(env), [without(OPEN, "subject")])
    client, csrf = ready(env)
    _, preview, _ = stores(env)
    review = take(client, csrf)
    assert "Required subject" not in review
    confirm_all(client, csrf)
    assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
    [draft] = all_drafts(preview)
    assert draft["subject"] == f"Proposal for {OPEN['fields']['buyer']}"


@pytest.mark.parametrize("subject, reason", [
    ("Harbor Test Alliance strategic planning consultant proposal for 2099", "The subject must be one line of 1 to 60 characters."),
    ("Harbor Test Strategic Consultant!", "Remove the exclamation marks."),
    ("Re: Harbor Test Strategic Consultant", "without a reply or forward prefix"),
])
def test_a_required_subject_that_fails_a_copy_check_is_shown_with_the_reason_and_not_drafted(env, subject, reason):
    bad = without(OPEN)
    bad["subject"] = {**OPEN["subject"], "text": subject,
                      "instruction": f"Please include the following in the email subject line: {subject}"}
    write(folder(env), [bad])
    client, csrf = ready(env)
    _, preview, manual = stores(env)
    take(client, csrf)
    confirm_all(client, csrf)
    review = htmllib.unescape(text(client.get(MANUAL)))
    assert f"<strong>{subject}</strong>" in review                        # shown whole, never shortened
    reasons = review[review.index('id="manual-reasons"'):]
    assert "required subject" in reasons and reason in reasons
    assert "Draft for review</button>" not in review
    entry = manual.get("id-solo@test.co")
    assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409
    assert all_drafts(preview) == [] and entry["fields"]["subject"] == subject


def test_a_draft_whose_subject_was_changed_is_not_saved(env, monkeypatch):
    from gambit.outreach import proposal_manual
    real = proposal_manual.manual_write

    def changed(packet, **kwargs):
        return {**real(packet, **kwargs), "subject": "Something else"}

    monkeypatch.setattr(proposal_manual, "manual_write", changed)
    write(folder(env), [OPEN])
    client, csrf = ready(env)
    _, preview, _ = stores(env)
    take(client, csrf)
    confirm_all(client, csrf)
    assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
    shown = htmllib.unescape(text(client.get(MANUAL)))
    assert all_drafts(preview) == []
    assert "could not use the buyer's required subject exactly as written, so nothing was saved or sent" in shown


@pytest.mark.parametrize("broken", [
    {"subject": {"text": "Harbor Test Strategic Consultant", "instruction": "Use a clear subject.",
                 "source": "https://harbor-test.example/rfp"}},                          # instruction does not name it
    {"subject": {"text": "Harbor Test Strategic Consultant",
                 "instruction": "Subject line: Harbor Test Strategic Consultant", "source": "ftp://x.example"}},
    {"contract_terms": [{"text": "", "source": "https://harbor-test.example/rfp"}]},
    {"contract_terms": [{"text": "Insurance of USD 1,000,000.", "source": ""}]},
])
def test_a_record_with_a_broken_subject_or_term_is_not_shown(env, broken):
    write(folder(env), [{**OPEN, **broken}])
    client, _ = ready(env)
    html = listing(client)
    assert "Take into review" not in html and "1 record in the file could not be shown" in html
