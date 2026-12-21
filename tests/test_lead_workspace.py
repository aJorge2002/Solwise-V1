"""Leads and outreach share owner data, layout and sender limits."""
import re

import pytest
from test_agency_web import AgencyEnv
from test_business_profile_web import setup
from test_outreach_web import OutEnv, SENDER_FORM, text
from test_resume_reader_web import LITERACY, excerpt_url, facts, paste, ready


def test_profile_service_links_open_the_owners_search_settings(tmp_path):
    env = OutEnv(tmp_path)
    client = env.signed_in("first@example.org")
    setup(env, client, env.csrf(client))
    leads = text(client.get("/work/outreach"))
    href = re.search(r'href="(/work/outreach/profile/find\?services=[^"]+)">Commercial HVAC maintenance', leads)
    assert href
    review = text(client.get(href[1]))
    assert 'name="services"' in review and "Commercial HVAC maintenance" in review
    other = env.signed_in("other@example.org")
    separate = text(other.get("/work/outreach"))
    assert "Commercial HVAC maintenance" not in separate and "Set up your business profile" in separate


def test_agency_and_workspace_share_lead_styles_and_navigation(tmp_path):
    env = AgencyEnv(tmp_path)
    env.svc.create_agency("Fictional Agency", "owner@agency.com")
    for email in ("owner@agency.com", "member@example.org"):
        client = env.signed_in(email)
        for path in ("", "/calls", "/resume"):
            page = text(client.get("/work/outreach" + path))
            assert page.count("/static/leads.css") == 1
            assert page.count('aria-label="Lead outreach"') == 1
            assert page.count("<h1") == 1


def test_full_sender_routes_to_open_editor_and_recovers_after_removal(tmp_path):
    env = OutEnv(tmp_path)
    lines = [f"Handled project {i}" for i in range(50)]
    client, token = ready(env, facts="\n".join(lines))
    paste(client, token)
    page = text(client.get("/work/outreach/resume"))
    assert "All 50 fact slots" in page and "disabled>Approve" in page
    assert '/work/outreach?edit=sender#or-sender' in page
    editor = text(client.get("/work/outreach?edit=sender"))
    assert '<details class="ui-more" open>' in editor
    client.post("/work/outreach/sender", data={**SENDER_FORM, "csrf": token, "facts": "\n".join(lines[:-1])})
    page = text(client.get("/work/outreach/resume"))
    assert "49 approved" in page and "disabled>Approve" not in page


@pytest.mark.parametrize("invalid", ["\n".join(["A new fact"] * 51), "z" * 241])
def test_overflow_keeps_saved_facts_and_redisplays_unsaved_input(tmp_path, invalid):
    env = OutEnv(tmp_path)
    client, token = ready(env, facts="Existing approved fact")
    before = facts(env)
    response = client.post("/work/outreach/sender", data={**SENDER_FORM, "csrf": token, "facts": invalid,
                                                           "business_name": "Unpublished & Co"})
    assert response.status_code == 422 and response.headers["Cache-Control"] == "no-store"
    assert "Unpublished &amp; Co" in text(response) and invalid in text(response)
    assert facts(env) == before


def test_stopping_a_resume_fact_survives_contact_edits_and_website_refresh(tmp_path):
    env = OutEnv(tmp_path)
    client, token = ready(env)
    paste(client, token)
    client.post(excerpt_url(env, LITERACY, "approve"), data={"csrf": token})
    [excerpt] = facts(env)
    client.post("/work/outreach/profile/facts/approve", data={
        "csrf": token, "action": "unapprove", "fact_id": excerpt["id"], "text": LITERACY})
    client.post("/work/outreach/sender", data={**SENDER_FORM, "csrf": token, "facts": LITERACY})
    assert facts(env) == [{**excerpt, "approved": False}]
    assert "Paused" in text(client.get("/work/outreach/resume"))
    client.post("/work/outreach/website", data={"csrf": token, "website": "fixture://clearview.example/"})
    assert facts(env)[0] == {**excerpt, "approved": False}
    assert len(facts(env)) <= 50


def test_profile_facts_keep_ids_and_approval_when_reordered_in_leads(tmp_path):
    env = OutEnv(tmp_path)
    client, token = ready(env, facts="First fact\nSecond fact")
    client.post("/work/outreach/profile/facts/add", data={"csrf": token, "text": "Unapproved profile fact"})
    first, second, third = facts(env)
    client.post("/work/outreach/sender", data={**SENDER_FORM, "csrf": token,
                                                "facts": "Unapproved profile fact\nSecond fact\nFirst fact"})
    assert facts(env) == [third, second, first]
    assert not third["approved"]


def test_reading_site_with_49_facts_respects_shared_limit_and_approves_only_on_save(tmp_path):
    env = OutEnv(tmp_path)
    client, token = ready(env, facts="\n".join(f"Current fact {i}" for i in range(49)))
    before = facts(env)
    client.post("/work/outreach/website", data={"csrf": token, "website": "fixture://clearview.example/"})
    after = facts(env)
    assert len(after) == 50 and after[:49] == before and not after[-1]["approved"]
    client.post("/work/outreach/sender", data={**SENDER_FORM, "csrf": token,
                                                "facts": "\n".join(f["text"] for f in after)})
    assert facts(env)[-1]["approved"] and facts(env)[:49] == before


def test_full_document_match_can_be_the_seventh_fact_and_keeps_source_text(tmp_path):
    env = OutEnv(tmp_path)
    client, token = ready(env, facts="\n".join(f"Existing project {i}" for i in range(6)))
    setup(env, client, token)
    statement = "Supervised HVAC maintenance for commercial buildings."
    paste(client, token, "Experience\n- Taught adult literacy classes.\n" + statement)
    page = text(client.get("/work/outreach/resume"))
    assert "Commercial HVAC maintenance" in page and statement in page
    assert page.index(statement) < page.index("Taught adult literacy")
    assert "disabled>Approve" not in page and len(facts(env)) == 6
    url = re.search(r'action="([^"]+/excerpts/[^"]+/approve)"', page)[1]
    other = env.signed_in("other@test.co")
    other.post(url, data={"csrf": env.csrf(other)})
    assert len(facts(env)) == 6
    client.post(url, data={"csrf": token})
    after = facts(env)
    assert len(after) == 7 and after[-1]["text"] == statement and after[-1]["source"] == "resume"
    client.post(url, data={"csrf": token})
    assert facts(env) == after


def test_website_profile_relevance_is_private_and_excludes_contact_lines():
    from gambit.outreach.resume_relevance import review_resume

    resume = {"text": "Handled roofing inspections. Repaired skylights for retail customers.\ninfo@roofing.example for roofing inquiries",
              "excerpts": []}
    sender = {"website": "https://roofing.example/?secret=private", "profile": {"service": "Skylights"}}
    review = review_resume(resume, {}, [], sender)
    assert review["matches"] == [("Business website", ["roofing", "skylights"])]
    assert [r["text"] for r in review["excerpts"]] == ["Handled roofing inspections.", "Repaired skylights for retail customers."]
    assert not resume["excerpts"]


def test_writer_ranks_all_approved_facts_before_limiting_what_leaves_the_app():
    from gambit.outreach.drafting import relevant_facts

    library = [{"id": f"S{i}", "text": "Managed literacy programs.", "approved": True} for i in range(1, 49)]
    library.extend([{"id": "S49", "text": "Commercial HVAC repairs.", "approved": True},
                    {"id": "S50", "text": "HVAC repairs at clinics.", "approved": False}])
    selected = relevant_facts({"facts": library}, "HVAC repairs", [{"excerpt": "Hiring for clinics"}])
    assert len(selected) == 6 and selected[0]["id"] == "S49"
    assert not any(f["id"] == "S50" for f in selected)


@pytest.mark.parametrize("listing, website", [
    ("Café Sol", "Cafe Sol"),
    ("Muñoz Plumbing", "Munoz Plumbing"),
    ("São José Roofing", "Sao Jose Roofing"),
])
def test_business_name_match_handles_missing_accents(listing, website):
    from gambit.outreach.website_match import name_score

    assert name_score(listing, website) == name_score(website, listing) == 1.0
    assert name_score(listing, "Unrelated Tire Center") < 0.75
