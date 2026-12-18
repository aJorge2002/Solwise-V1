"""The first résumé reader (2026-12-18): paste a résumé, review exact excerpts, approve one, use it in a proposal draft.

Every input is fictional (Jordan Ellis, Maple Test Literacy Network). Demo mode, a temporary data folder, outbound
adapters blocked and counted; no network and no AI call. Checks: exact excerpts beside their source context, explicit
approval, duplicate approval, pending and rejected excerpts kept out of drafts, existing sender facts kept, the approved
excerpt quoted unchanged in the first Maple Test draft, a draft held without an approved sender fact, deletion
explained and scoped, Delete all data, owner isolation, private access, CSRF and same-origin.
"""

from __future__ import annotations

import html as htmllib
import re

import pytest
from test_outreach_web import SENDER_FORM, OutEnv, text
from test_proposal_manual_web import all_drafts, nothing_sent, stores
from test_proposal_requests import outbound_blocked

from gambit.outreach.resume_reader import RESUME_DB_FILENAME, ResumeStore, find_excerpts

PAGE = "/work/outreach/resume"
MANUAL = "/work/outreach/proposal-request"
RESUME = (
    "JORDAN ELLIS, Independent Program Evaluator, Fresno, CA\n"
    "\n"
    "Experience\n"
    "- Led a mixed-methods evaluation of a three-year adult literacy program for a regional nonprofit, 2023–2025.\n"
    "- Facilitated strategy retreats for the boards of four community organizations.\n"
    "- Completed the AEA Summer Evaluation Institute (2022).\n"
    "- Spanish (conversational).\n"
)
LITERACY = ("Led a mixed-methods evaluation of a three-year adult literacy program for a regional nonprofit, "
            "2023–2025.")
RETREATS = "Facilitated strategy retreats for the boards of four community organizations."
INSTITUTE = "Completed the AEA Summer Evaluation Institute (2022)."
MAPLE_EMAIL = "proposals@maple-test.example"
MAPLE_QUOTE = "We are seeking an independent evaluator to conduct a mid-term evaluation of our adult tutoring program."
MAPLE = {
    "buyer": "Maple Test Literacy Network",
    "source_url": "https://maple-test.example/rfp/tutoring-evaluation",
    "scope": "A mid-term evaluation of the adult tutoring program",
    "budget": "Up to USD 18,000",
    "deadline_date": "2099-02-12", "deadline_time": "17:00", "deadline_tz": "-8",
    "deadline_text": "Proposals by email by February 12, 2099, 5:00 PM PT",
    "email": MAPLE_EMAIL,
    "instruction": f"Email your proposal to {MAPLE_EMAIL} by the deadline.",
    "quote": MAPLE_QUOTE,
    "paid": "",
}
ALL_CONFIRMED = {name: "yes" for name in ("deadline", "email", "remote", "project", "solo", "free", "quote")}
OWNER = "id-solo@test.co"


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def ready(env, who="solo@test.co", facts=""):
    client = env.signed_in(who)
    csrf = env.csrf(client)
    client.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM, "facts": facts})
    return client, csrf


def resumes(env):
    return ResumeStore(env.app.config["OUTREACH_STORE"]().path.with_name(RESUME_DB_FILENAME))


def page(client):
    return htmllib.unescape(text(client.get(PAGE)))


def paste(client, csrf, body=RESUME):
    response = client.post(PAGE, data={"csrf": csrf, "resume": body})
    assert response.status_code == 303, text(response)[:300]


def excerpt_url(env, excerpt, action, owner=OWNER):
    saved = resumes(env).get(owner)
    [found] = [e for e in saved["excerpts"] if e["text"] == excerpt]
    return f"{PAGE}/{saved['id']}/excerpts/{found['id']}/{action}"


def facts(env, owner=OWNER):
    sender = env.app.config["OUTREACH_STORE"]().sender(owner)
    return sender["facts"] if sender else []


def maple_draft(env, client, csrf):
    """Enter the fictional Maple Test request, confirm it against the (fictional) posting, and draft once."""
    assert client.post(MANUAL, data={"csrf": csrf, **MAPLE}).status_code == 303
    entry = stores(env)[2].get(OWNER)
    url = f"{MANUAL}/{entry['id']}"
    assert client.post(f"{url}/confirm", data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
    assert client.post(f"{url}/draft", data={"csrf": csrf}).status_code == 303
    [draft] = all_drafts(stores(env)[1])
    return draft


# ------------------------------------------------------------------------------------------------- the excerpt finder
def test_excerpts_are_the_exact_characters_of_the_bullets():
    found = find_excerpts(RESUME)
    assert [e.text for e in found] == [LITERACY, RETREATS, INSTITUTE]   # "Spanish (conversational)." is too short
    for e in found:
        assert RESUME[e.start:e.end] == e.text                          # sliced from the paste, never rewritten
        assert e.text in e.context and "Experience" in e.context
    assert "–" in found[0].text and "mixed-methods" in found[0].text    # punctuation kept as pasted


def test_windows_line_endings_and_other_bullet_marks_keep_exact_text():
    body = "Work\r\n• Led a mixed-methods evaluation of a literacy program.\r\n* Ran six focus groups with tutors.\r\n"
    found = find_excerpts(body)
    assert [e.text for e in found] == ["Led a mixed-methods evaluation of a literacy program.",
                                       "Ran six focus groups with tutors."]
    assert all(body[e.start:e.end] == e.text for e in found)


def test_long_or_plain_lines_are_not_offered():
    long_bullet = "- " + "word " * 60
    found = find_excerpts("Summary paragraph without a bullet mark at all.\n" + long_bullet + "\n")
    assert found == []


# ------------------------------------------------------------------------------------------------------- the page
def test_the_page_and_every_action_are_private_when_signed_out(env):
    anon = env.app.test_client()
    for method, path in (("get", PAGE), ("post", PAGE), ("post", f"{PAGE}/abc/excerpts/def/approve"),
                         ("post", f"{PAGE}/abc/excerpts/def/reject"), ("post", f"{PAGE}/abc/delete"),
                         ("post", f"{PAGE}/facts/S1/remove")):
        response = getattr(anon, method)(path, data={} if method == "post" else None)
        assert response.status_code == 302 and "/login" in response.headers["Location"], path


def test_the_posts_need_csrf_and_the_same_origin(env):
    client, csrf = ready(env)
    assert client.post(PAGE, data={"csrf": "wrong", "resume": RESUME}).status_code == 403
    assert client.post(PAGE, data={"csrf": csrf, "resume": RESUME},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert resumes(env).get(OWNER) is None
    paste(client, csrf)
    assert client.post(excerpt_url(env, LITERACY, "approve"), data={"csrf": "wrong"}).status_code == 403
    assert facts(env) == []


def test_pasting_shows_each_exact_excerpt_beside_its_source_context(env):
    client, csrf = ready(env)
    paste(client, csrf)
    html = page(client)
    for excerpt in (LITERACY, RETREATS, INSTITUTE):
        assert excerpt in html
    assert "Spanish (conversational)." in html                            # shown in the pasted text, not offered
    assert html.count(">Approve</button>") == 3
    assert "Private to you." in html and "Nothing is approved until you press Approve" in html
    assert "upload a PDF or Word .docx file" in html                       # paste or upload (2026-12-18)
    assert facts(env) == []                                               # pasting approves nothing


def test_only_an_explicit_approval_adds_one_sender_fact_and_existing_facts_stay(env):
    client, csrf = ready(env, facts="We have run evaluations for 12 nonprofits since 2019.")
    paste(client, csrf)
    before = facts(env)
    assert [f["text"] for f in before] == ["We have run evaluations for 12 nonprofits since 2019."]
    for _ in range(2):                                                    # the same excerpt approved twice
        assert client.post(excerpt_url(env, LITERACY, "approve"), data={"csrf": csrf}).status_code == 303
    after = facts(env)
    assert after[0] == before[0]                                          # the existing fact is kept as it was
    assert [f["text"] for f in after] == [before[0]["text"], LITERACY]    # exactly one new fact, the exact excerpt
    assert after[1]["approved"] is True and after[1]["source"] == "resume"
    assert len({f["id"] for f in after}) == 2
    shown = page(client)
    assert "Approved and saved as a sender fact" in shown or "already one of your sender facts" in shown


def test_rejected_and_pending_excerpts_never_reach_the_sender_facts(env):
    client, csrf = ready(env)
    paste(client, csrf)
    assert client.post(excerpt_url(env, RETREATS, "reject"), data={"csrf": csrf}).status_code == 303
    assert facts(env) == []
    statuses = {e["text"]: e["status"] for e in resumes(env).get(OWNER)["excerpts"]}
    assert statuses == {LITERACY: "pending", RETREATS: "rejected", INSTITUTE: "pending"}


def test_approval_from_a_stale_page_changes_nothing(env):
    client, csrf = ready(env)
    paste(client, csrf)
    old = excerpt_url(env, LITERACY, "approve")
    saved = resumes(env).get(OWNER)
    assert client.post(f"{PAGE}/{saved['id']}/delete", data={"csrf": csrf, "confirm": "yes"}).status_code == 303
    paste(client, csrf)                                                   # a new résumé with new ids
    assert client.post(old, data={"csrf": csrf}).status_code == 409
    assert facts(env) == []


# ----------------------------------------------------------------------------------------------------- the draft
def test_the_first_maple_test_draft_quotes_the_approved_excerpt_unchanged(env):
    client, csrf = ready(env)
    with outbound_blocked() as calls:
        paste(client, csrf)
        assert client.post(excerpt_url(env, LITERACY, "approve"), data={"csrf": csrf}).status_code == 303
        draft = maple_draft(env, client, csrf)
    assert LITERACY in draft["body"]                                      # the exact characters, dashes included
    [fact] = facts(env)
    assert fact["id"] in draft["facts_used"]                              # cited as the approved sender fact
    # The copy checks still decide: this excerpt keeps its dashes, so the dash rule holds the draft for an edit.
    assert draft["status"] == "held" and "Remove the dash characters." in draft["problems"]
    for excerpt in (RETREATS, INSTITUTE):
        assert excerpt not in draft["body"]                               # pending excerpts never reach the writer
    preview = stores(env)[1]
    assert preview.send_record(OWNER, draft["id"]) is None
    assert env.app.config["OUTREACH_DEPS_FOR"](OWNER).ledger.latest_request() is None   # no AI call
    nothing_sent(env, calls)


def test_an_approved_excerpt_without_dashes_lets_the_checks_pass_the_draft(env):
    client, csrf = ready(env)
    paste(client, csrf)
    assert client.post(excerpt_url(env, RETREATS, "approve"), data={"csrf": csrf}).status_code == 303
    draft = maple_draft(env, client, csrf)
    assert RETREATS in draft["body"] and draft["status"] == "proposed"


def test_without_an_approved_sender_fact_the_draft_stays_held(env):
    client, csrf = ready(env)                                             # sender details with no facts
    paste(client, csrf)                                                   # excerpts left pending
    assert client.post(excerpt_url(env, RETREATS, "reject"), data={"csrf": csrf}).status_code == 303
    draft = maple_draft(env, client, csrf)
    assert draft["status"] == "held"
    assert "Use one verified detail about them and one approved fact about you." in draft["problems"]
    for excerpt in (LITERACY, RETREATS, INSTITUTE):
        assert excerpt not in draft["body"]


def test_one_draft_per_request_still_holds(env):
    client, csrf = ready(env)
    paste(client, csrf)
    assert client.post(excerpt_url(env, RETREATS, "approve"), data={"csrf": csrf}).status_code == 303
    maple_draft(env, client, csrf)
    entry = stores(env)[2].get(OWNER)
    client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf})
    assert len(all_drafts(stores(env)[1])) == 1


# -------------------------------------------------------------------------------------------------------- deletion
def test_deletion_is_explained_before_it_is_confirmed(env):
    client, csrf = ready(env)
    paste(client, csrf)
    html = page(client)
    for words in ("Deleting the résumé removes the pasted text and its pending and rejected excerpts.",
                  "Approved excerpts stay as sender facts", "remove each one below"):
        assert words in html, words
    saved = resumes(env).get(OWNER)
    response = client.post(f"{PAGE}/{saved['id']}/delete", data={"csrf": csrf})   # not confirmed
    assert response.status_code == 400 and "Nothing was deleted." in htmllib.unescape(text(response))
    assert resumes(env).get(OWNER) is not None


def test_deleting_the_resume_keeps_approved_facts_and_removing_one_keeps_saved_drafts(env):
    client, csrf = ready(env)
    paste(client, csrf)
    assert client.post(excerpt_url(env, RETREATS, "approve"), data={"csrf": csrf}).status_code == 303
    assert client.post(excerpt_url(env, INSTITUTE, "reject"), data={"csrf": csrf}).status_code == 303
    draft = maple_draft(env, client, csrf)
    saved = resumes(env).get(OWNER)
    assert client.post(f"{PAGE}/{saved['id']}/delete", data={"csrf": csrf, "confirm": "yes"}).status_code == 303
    assert resumes(env).get(OWNER) is None                                # the paste and its excerpts are gone
    [fact] = facts(env)
    assert fact["text"] == RETREATS                                       # the approved excerpt stays a sender fact
    html = page(client)
    assert RETREATS in html and "Remove" in html
    assert "Removing it stops future drafts from using it. Drafts already saved keep their text." in html
    assert client.post(f"{PAGE}/facts/{fact['id']}/remove", data={"csrf": csrf}).status_code == 303
    assert facts(env) == []
    [kept] = all_drafts(stores(env)[1])
    assert kept["id"] == draft["id"] and RETREATS in kept["body"]         # the saved draft keeps its text


def test_remove_only_touches_facts_from_the_resume(env):
    client, csrf = ready(env, facts="We have run evaluations for 12 nonprofits since 2019.")
    [typed] = facts(env)
    assert client.post(f"{PAGE}/facts/{typed['id']}/remove", data={"csrf": csrf}).status_code == 409
    assert facts(env) == [typed]


def test_delete_all_data_removes_the_resume_and_its_facts_for_that_owner_only(env):
    a, a_csrf = ready(env, "a@test.co")
    b, b_csrf = ready(env, "b@test.co")
    for client, csrf in ((a, a_csrf), (b, b_csrf)):
        paste(client, csrf)
    assert a.post(excerpt_url(env, RETREATS, "approve", "id-a@test.co"), data={"csrf": a_csrf}).status_code == 303
    from gambit.web.outreach_routes import delete_preview_owner
    delete_preview_owner(env.app.config["OUTREACH_STORE"](), "id-a@test.co")
    env.app.config["OUTREACH_STORE"]().delete_owner("id-a@test.co")
    assert resumes(env).get("id-a@test.co") is None and facts(env, "id-a@test.co") == []
    assert resumes(env).get("id-b@test.co") is not None


def test_the_resume_and_its_actions_are_scoped_to_the_owner(env):
    a, a_csrf = ready(env, "a@test.co")
    b, b_csrf = ready(env, "b@test.co")
    paste(a, a_csrf)
    assert LITERACY not in page(b)
    url = excerpt_url(env, LITERACY, "approve", "id-a@test.co")
    assert b.post(url, data={"csrf": b_csrf}).status_code == 409          # b cannot approve a's excerpt
    saved = resumes(env).get("id-a@test.co")
    assert b.post(f"{PAGE}/{saved['id']}/delete", data={"csrf": b_csrf, "confirm": "yes"}).status_code == 409
    assert resumes(env).get("id-a@test.co") is not None
    assert facts(env, "id-b@test.co") == [] and facts(env, "id-a@test.co") == []


def test_a_second_paste_is_refused_until_the_first_is_deleted(env):
    client, csrf = ready(env)
    paste(client, csrf)
    first = resumes(env).get(OWNER)["id"]
    paste(client, csrf, RESUME.replace("Fresno", "Clovis"))
    assert resumes(env).get(OWNER)["id"] == first
    assert "You already have a résumé here" in page(client)


def test_the_proposal_request_page_links_to_the_resume_page(env):
    client, _ = ready(env)
    assert f'href="{PAGE}"' in text(client.get(MANUAL))


# ------------------------------------------------------------------------------- resaving the Leads sender form
def resave_sender(client, csrf, facts_text):
    data = {"csrf": csrf, **SENDER_FORM, "facts": facts_text}
    assert client.post("/work/outreach/sender", data=data).status_code in (302, 303)


def leads_facts_text(client):
    found = re.search(r'<textarea[^>]*id="or-facts"[^>]*>(.*?)</textarea>', text(client.get("/work/outreach")), re.S)
    return htmllib.unescape(found.group(1))


def test_resaving_the_leads_form_unchanged_keeps_the_resume_fact_and_its_protection(env):
    client, csrf = ready(env, facts="We have run evaluations for 12 nonprofits since 2019.")
    paste(client, csrf)
    assert client.post(excerpt_url(env, LITERACY, "approve"), data={"csrf": csrf}).status_code == 303
    before = facts(env)
    shown = leads_facts_text(client)
    assert LITERACY in shown
    leads = htmllib.unescape(text(client.get("/work/outreach")))
    assert "loses its résumé origin" in leads                            # explained before any save
    resave_sender(client, csrf, shown)                                    # the form saved exactly as shown
    after = facts(env)
    resume_fact = next(f for f in after if f["text"] == LITERACY)
    assert resume_fact == next(f for f in before if f["text"] == LITERACY)   # same id, origin and excerpt link
    assert resume_fact["source"] == "resume"
    html = page(client)
    assert re.search(rf'action="{PAGE}/facts/{resume_fact["id"]}/remove"', html)   # still removable on the page
    draft = maple_draft(env, client, csrf)
    assert LITERACY in draft["body"] and resume_fact["id"] in draft["facts_used"]   # still quoted exactly
    assert draft["status"] == "held" and "Remove the dash characters." in draft["problems"]   # checks unchanged
    # Removing it means future drafts cannot use it (Redraft comes later, so a new request is drafted).
    assert client.post(f"{PAGE}/facts/{resume_fact['id']}/remove", data={"csrf": csrf}).status_code == 303
    assert all(f["text"] != LITERACY for f in facts(env))
    entry = stores(env)[2].get(OWNER)
    assert client.post(f"{MANUAL}/{entry['id']}/remove", data={"csrf": csrf}).status_code == 303
    second = maple_draft_again(env, client, csrf)
    assert LITERACY not in second["body"]
    assert "mixed-methods" not in second["body"] and "mixed methods" not in second["body"]


def maple_draft_again(env, client, csrf):
    """Enter, confirm and draft the fictional Maple Test request again; return the newest draft."""
    assert client.post(MANUAL, data={"csrf": csrf, **MAPLE}).status_code == 303
    entry = stores(env)[2].get(OWNER)
    url = f"{MANUAL}/{entry['id']}"
    assert client.post(f"{url}/confirm", data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
    assert client.post(f"{url}/draft", data={"csrf": csrf}).status_code == 303
    return max(all_drafts(stores(env)[1]), key=lambda d: d["id"])


def test_editing_a_resume_fact_on_leads_makes_it_a_typed_fact_and_unapproves_the_excerpt(env):
    client, csrf = ready(env)
    paste(client, csrf)
    assert client.post(excerpt_url(env, LITERACY, "approve"), data={"csrf": csrf}).status_code == 303
    edited = "Led an evaluation of an adult literacy program from 2023 to 2025."
    resave_sender(client, csrf, edited)
    [fact] = facts(env)
    assert fact["text"] == edited and fact["approved"] is True and "source" not in fact   # an ordinary typed fact
    statuses = {e["text"]: e["status"] for e in resumes(env).get(OWNER)["excerpts"]}
    assert statuses[LITERACY] == "pending"                                # back to Not reviewed, can be approved again
    html = page(client)
    assert "None yet. Approve an excerpt to add it." in html


def test_typed_facts_stay_editable_beside_a_resume_fact(env):
    client, csrf = ready(env, facts="We have run evaluations for 12 nonprofits since 2019.")
    paste(client, csrf)
    assert client.post(excerpt_url(env, RETREATS, "approve"), data={"csrf": csrf}).status_code == 303
    resave_sender(client, csrf, f"We have run evaluations for 14 nonprofits since 2019.\n{RETREATS}")
    texts = [(f["text"], f.get("source")) for f in facts(env)]
    assert texts == [("We have run evaluations for 14 nonprofits since 2019.", None), (RETREATS, "resume")]
    assert len({f["id"] for f in facts(env)}) == 2


def test_another_owners_resume_fact_text_gains_no_origin(env):
    a, a_csrf = ready(env, "a@test.co")
    b, b_csrf = ready(env, "b@test.co")
    paste(a, a_csrf)
    assert a.post(excerpt_url(env, RETREATS, "approve", "id-a@test.co"), data={"csrf": a_csrf}).status_code == 303
    resave_sender(b, b_csrf, RETREATS)                                    # b types the same words
    [fact] = facts(env, "id-b@test.co")
    assert fact["text"] == RETREATS and "source" not in fact             # only b's own stored facts count
