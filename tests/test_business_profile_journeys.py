"""The five business profile journeys (2026-12-19), through the real pages with fictional businesses: A commercial HVAC,
B freelance web designer, C independent evaluator, D AI automation agency with two services, E commercial drone
photography. Also: CSRF, another owner's data, stale forms, page loads that never search or load a model, facts that
are never approved for the owner, archived services, account deletion. Demo mode and injected adapters only: no
network, no AI call, and nothing is ever sent or queued."""

from __future__ import annotations

import html as htmllib
import re

import pytest
from test_business_profile_web import PROFILE, main_text, page, pstore
from test_outreach_web import OutEnv, text
from test_proposal_manual_web import stores
from test_proposal_match_web import PAGE as MATCH, approve, signed
from test_proposal_requests import outbound_blocked
from test_proposal_sources import BOARD, Fetch

from gambit.web.outreach_routes import delete_preview_owner


@pytest.fixture
def env(tmp_path):
    e = OutEnv(tmp_path)
    e.fetch = Fetch()
    e.encoded = []
    e.app.config.update(PROPOSAL_FETCH=e.fetch, PROPOSAL_SOURCES=[BOARD], PROPOSAL_WEB_SEARCH=None,
                        PROPOSAL_ENCODER=lambda texts: e.encoded.append(len(texts)) or [[1.0, 0.0] for _ in texts])
    return e


def owner(email):
    return f"id-{email}"


def rev(html_):
    return re.search(r'name="revision" value="(\d+)"', html_).group(1)


def setup(client, csrf, **over):
    form = {"csrf": csrf, "revision": "", "about": "", "service_name": "", "service_description": "", "customer_types": ["business"],
            "delivery": ["onsite"], "areas": "Fresno, Clovis", "reach": "local", "opportunities": "both",
            "provider_type": "contractor", "team_size": "2-5", **over}
    response = client.post(f"{PROFILE}/setup", data=form)
    assert response.status_code == 303, text(response)[:500]
    return response.headers["Location"]


def decide(client, csrf, sid, decision, *cats, **extra):
    html_ = page(client, f"{PROFILE}/services/{sid}/customers")
    response = client.post(f"{PROFILE}/services/{sid}/decide", data={"csrf": csrf, "revision": rev(html_), "decision": decision,
                                                                     "category": list(cats), **extra})
    assert response.status_code == 303
    return page(client, f"{PROFILE}/services/{sid}/customers")


def outbox_empty(env):
    return not env.outbox.exists() or not any(env.outbox.iterdir())


def add_fact(client, csrf, words):
    assert client.post(f"{PROFILE}/facts/add", data={"csrf": csrf, "text": words}).status_code == 303
    facts = page(client, f"{PROFILE}/facts")
    fid = re.findall(r'name="fact_id" value="(S\d+)"', facts)[-1]
    return facts, fid


# ------------------------------------------------------------------------------------------- safety
def test_a_post_without_the_security_token_changes_nothing(env):
    client = env.signed_in("a@test.co")
    env.csrf(client)
    assert client.post(f"{PROFILE}/setup", data={"service_name": "Audits", "areas": "Fresno"}).status_code in (400, 403)
    assert pstore(env).profile(owner("a@test.co")) is None


def test_another_owners_profile_cannot_be_read_or_changed(env):
    a, b = env.signed_in("a@test.co"), env.signed_in("b@test.co")
    setup(a, env.csrf(a), service_name="Commercial HVAC maintenance", about="Rooftop units")
    csrf_b = env.csrf(b)
    assert "Rooftop units" not in main_text(page(b, PROFILE)) and "Commercial HVAC maintenance" not in main_text(page(b, PROFILE))
    assert b.get(f"{PROFILE}/services/V1").status_code == 303                     # "That service was not found."
    b.post(f"{PROFILE}/services/save", data={"csrf": csrf_b, "service_id": "V1", "name": "Hijacked"})
    b.post(f"{PROFILE}/services/V1/status", data={"csrf": csrf_b, "action": "archive"})
    b.post(f"{PROFILE}/services/V1/decide", data={"csrf": csrf_b, "decision": "accept", "category": "schools"})
    mine = pstore(env).service(owner("a@test.co"), "V1")
    assert mine["name"] == "Commercial HVAC maintenance" and mine["status"] == "active" and mine["categories"] == []


def test_page_loads_never_search_fetch_or_load_the_model(env):
    client = env.signed_in("a@test.co")
    csrf = env.csrf(client)
    setup(client, csrf, service_name="Forklift fixes", service_description="We fix forklifts")
    for url in (PROFILE, f"{PROFILE}/edit", f"{PROFILE}/facts", f"{PROFILE}/find", f"{PROFILE}/services/V1",
                f"{PROFILE}/services/V1/customers", f"{PROFILE}/services/new"):
        page(client, url)
    assert env.encoded == [] and env.fetch.calls == []
    response = client.post(f"{PROFILE}/services/V1/meaning", data={"csrf": csrf})
    assert response.status_code == 200 and env.encoded                            # only on the press
    assert "Nothing was sent anywhere" in htmllib.unescape(text(response))


def test_a_form_opened_before_another_change_is_refused_and_keeps_the_entries(env):
    client = env.signed_in("a@test.co")
    csrf = env.csrf(client)
    setup(client, csrf, service_name="Audits")
    old = rev(page(client, f"{PROFILE}/edit"))
    assert client.post(f"{PROFILE}/save", data={"csrf": csrf, "revision": old, "about": "First tab"}).status_code == 303
    response = client.post(f"{PROFILE}/save", data={"csrf": csrf, "revision": old, "about": "Second tab, older"})
    body = htmllib.unescape(text(response))
    assert response.status_code == 409 and "changed in another tab" in body and "Second tab, older" in body
    assert pstore(env).profile(owner("a@test.co"))["about"] == "First tab"


def test_facts_typed_here_wait_for_approval_and_an_edit_drops_it(env):
    client = env.signed_in("a@test.co")
    csrf = env.csrf(client)
    facts, fid = add_fact(client, csrf, "Licensed C-20 HVAC contractor since 2015.")
    assert "Not approved" in facts and "Not independently verified" in facts
    sender = stores(env)[0].sender(owner("a@test.co"))
    assert sender["facts"][0]["approved"] is False
    stale = client.post(f"{PROFILE}/facts/approve", data={"csrf": csrf, "fact_id": fid, "text": "Different words"})
    assert stale.status_code == 303 and stores(env)[0].sender(owner("a@test.co"))["facts"][0]["approved"] is False
    client.post(f"{PROFILE}/facts/approve", data={"csrf": csrf, "fact_id": fid, "text": "Licensed C-20 HVAC contractor since 2015."})
    assert stores(env)[0].sender(owner("a@test.co"))["facts"][0]["approved"] is True
    client.post(f"{PROFILE}/facts/edit", data={"csrf": csrf, "fact_id": fid, "text": "Licensed HVAC contractor since 2014."})
    fact = stores(env)[0].sender(owner("a@test.co"))["facts"][0]
    assert fact["text"] == "Licensed HVAC contractor since 2014." and fact["approved"] is False


def test_a_resume_excerpt_is_never_edited_here(env):
    client, csrf = signed(env, "c@test.co")
    fid = stores(env)[0].sender(owner("c@test.co"))["facts"][-1]["id"]
    client.post(f"{PROFILE}/facts/edit", data={"csrf": csrf, "fact_id": fid, "text": "Better words"})
    fact = stores(env)[0].sender(owner("c@test.co"))["facts"][-1]
    assert fact["source"] == "resume" and fact["approved"] is True and fact["text"] != "Better words"


def test_a_legacy_user_starts_from_their_saved_service_and_nothing_else_is_assumed(env):
    client = env.signed_in("old@test.co")
    csrf = env.csrf(client)
    main = stores(env)[0]
    main.save_profile(owner("old@test.co"), website="", business_name="Clear View Windows", facts=[],
                      profile={"service": "Commercial window cleaning"})
    main.confirm_profile(owner("old@test.co"))
    overview = page(client, PROFILE)
    assert "Commercial window cleaning" in overview
    assert client.post(f"{PROFILE}/import", data={"csrf": csrf, "revision": ""}).status_code == 303
    p, svc = pstore(env).profile(owner("old@test.co")), pstore(env).service(owner("old@test.co"), "V1")
    assert svc["name"] == "Commercial window cleaning" and svc["categories"] == []
    assert p["areas"] == [] and p["customers"]["types"] == [] and p["customers"]["sizes"] == []


def test_deleting_the_account_removes_the_profile(env):
    client = env.signed_in("gone@test.co")
    setup(client, env.csrf(client), service_name="Audits")
    delete_preview_owner(stores(env)[0], owner("gone@test.co"))
    assert pstore(env).profile(owner("gone@test.co")) is None and pstore(env).services(owner("gone@test.co")) == []


# ------------------------------------------------------------------------------------------- journey A
def test_journey_a_commercial_hvac_from_setup_to_explained_businesses_and_unsent_drafts(env, monkeypatch):
    from gambit.outreach import runs
    from gambit.outreach.sources import Candidate
    hooks = []
    real_execute = runs.execute

    def execute(owner_id, run_id, **kw):
        hooks.append(kw["deps"].service_for)
        return real_execute(owner_id, run_id, **kw)

    monkeypatch.setattr(runs, "execute", execute)
    client = env.signed_in("hvac@test.co")
    csrf = env.csrf(client)
    client.post("/work/outreach/sender", data={"csrf": csrf, "business_name": "Cool Valley Mechanical", "sender_name": "Ana Ruiz",
                                               "postal_address": "1 Main Street, Fresno, CA 93721", "reply_to": "", "facts": ""})
    where = setup(client, csrf, about="Five-person commercial HVAC company", service_name="Commercial HVAC maintenance",
                  service_description="Preventive maintenance and repair of rooftop units for commercial buildings")
    customers = page(client, where)
    assert "Property management companies" in customers and "Strong category fit" in customers
    decide(client, csrf, "V1", "accept", "property_managers")
    after = decide(client, csrf, "V1", "exclude", "homeowners")
    assert "Excluded from every search" in after
    _, fid = add_fact(client, csrf, "We maintain rooftop units for 30 commercial buildings in Fresno.")
    client.post(f"{PROFILE}/facts/approve", data={"csrf": csrf, "fact_id": fid,
                                                    "text": "We maintain rooftop units for 30 commercial buildings in Fresno."})
    find = page(client, f"{PROFILE}/find")
    assert "Property management companies" in find and "Fresno, Clovis" in find
    with outbound_blocked() as calls:
        response = client.post(f"{PROFILE}/find/prospects", data={"csrf": csrf, "revision": rev(find), "services": ["V1"],
                                                                  "count": "3"})
        assert response.status_code == 303, htmllib.unescape(text(response))[:600]
        run_id = int(re.search(r"/runs/(\d+)", response.headers["Location"]).group(1))
        run_page = page(client, response.headers["Location"])
        assert "Searched from your business profile for Commercial HVAC maintenance" in run_page
        assert "Why this matches" in run_page and "a customer type you chose for" in run_page
        results = main_text(page(client, f"{PROFILE}/results/{run_id}"))
        assert calls == []
    assert "Property management companies: a customer type you chose for Commercial HVAC maintenance" in results
    assert "not a request for contact" in results
    run = stores(env)[0].run(owner("hvac@test.co"), run_id)
    assert run["inputs"]["categories"] == ["property_managers"]
    drafts = stores(env)[0].drafts(owner("hvac@test.co"), run_id)
    assert drafts and all(d["status"] in ("proposed", "held") for d in drafts)
    assert outbox_empty(env)
    snap = pstore(env).search_for_run(owner("hvac@test.co"), run_id)["config"]
    assert snap["services"][0]["excluded_categories"] == ["homeowners"] and "facts" not in snap["services"][0]
    # 2026-12-19 (contact intelligence): people found during this search are ranked for the profile service
    found = list(pstore(env).search_for_run(owner("hvac@test.co"), run_id)["attribution"])
    assert hooks and hooks[-1] is not None and found
    assert hooks[-1](owner("hvac@test.co"), run_id, Candidate(found[0], "", "fixture")) == "Commercial HVAC maintenance"
    assert hooks[-1](owner("hvac@test.co"), run_id, Candidate("Unknown Business", "", "fixture")) == ""


# ------------------------------------------------------------------------------------------- journey B
def test_journey_b_web_designer_changes_size_for_one_search_without_saving_it(env):
    client = env.signed_in("web@test.co")
    csrf = env.csrf(client)
    setup(client, csrf, service_name="Website design", service_description="Freelance website design and redesigns",
          delivery=["remote"], provider_type="freelancer", team_size="1", areas="Fresno")
    decide(client, csrf, "V1", "accept", "property_managers", "fitness_studios")
    edit = page(client, f"{PROFILE}/edit")
    client.post(f"{PROFILE}/save", data={"csrf": csrf, "revision": rev(edit), "sizes_sent": "1", "sizes": ["2-10"],
                                         "size_rule": "preferred"})
    find = page(client, f"{PROFILE}/find")
    preview = client.post(f"{PROFILE}/find/preview", data={"csrf": csrf, "services": ["V1"], "override_sizes": "1",
                                                           "search_sizes": ["11-50"], "search_size_rule": "preferred"})
    assert "11–50" in htmllib.unescape(text(preview)) and "This search" in htmllib.unescape(text(preview))
    response = client.post(f"{PROFILE}/find/prospects", data={"csrf": csrf, "revision": rev(find), "services": ["V1"],
                                                              "override_sizes": "1", "search_sizes": ["11-50"],
                                                              "search_size_rule": "preferred", "count": "2"})
    assert response.status_code == 303
    p = pstore(env).profile(owner("web@test.co"))
    assert p["customers"]["sizes"] == ["2-10"]                                  # the profile kept its own size
    snap = pstore(env).last_search(owner("web@test.co"), "prospects")["config"]["services"][0]
    assert snap["sizes"] == ["11-50"] and "sizes" in snap["overrides"]
    assert outbox_empty(env)


def test_a_required_known_size_is_explained_instead_of_an_empty_search(env):
    client = env.signed_in("web@test.co")
    csrf = env.csrf(client)
    setup(client, csrf, service_name="Website design", service_description="Website design")
    decide(client, csrf, "V1", "accept", "property_managers")
    response = client.post(f"{PROFILE}/find/prospects", data={"csrf": csrf, "services": ["V1"], "override_sizes": "1",
                                                              "search_sizes": ["11-50"], "search_size_rule": "required_known"})
    assert response.status_code == 400 and "does not publish employee counts" in htmllib.unescape(text(response))
    assert stores(env)[0].runs(owner("web@test.co")) == []


# ------------------------------------------------------------------------------------------- journeys C and D (posted)
def search_posted(client, csrf, services):
    response = client.post(f"{MATCH}/search", data={"csrf": csrf, "profile": "1", "services": services})
    assert response.status_code == 303
    return htmllib.unescape(text(client.get(MATCH)))


def test_journey_c_evaluator_searches_posted_projects_by_service_and_takes_one_into_review_unsent(env):
    client, csrf = signed(env, "eval@test.co")
    setup(client, csrf, service_name="Strategic planning facilitation", delivery=["remote"], provider_type="freelancer",
          team_size="1", customer_types=["nonprofit"],
          service_description="Facilitate a five year strategic plan with staff and board of nonprofits")
    with outbound_blocked() as calls:
        html_ = search_posted(client, csrf, ["V1"])
        assert calls == []
    assert "Searched from your business profile" in html_ and "Strategic planning facilitation" in html_
    assert 'id="match-services-' in html_ and "Why this matches" in html_
    assert "</strong>: Remote" in html_ and "</strong>: remote" not in html_   # labels, not stored keys
    assert pstore(env).last_search(owner("eval@test.co"), "posted")["config"]["services"][0]["service"] == \
        "Strategic planning facilitation"
    assert outbox_empty(env)


def test_journey_d_two_services_are_checked_separately_and_an_archived_one_cannot_be_taken(env):
    client, csrf = signed(env, "agency@test.co")
    setup(client, csrf, service_name="AI receptionist", delivery=["remote"], team_size="2-5",
          service_description="AI receptionist that answers calls and books appointments")
    svc = page(client, f"{PROFILE}/services/new")
    client.post(f"{PROFILE}/services/save", data={"csrf": csrf, "revision": rev(svc), "name": "Strategy facilitation",
                                                  "description": "Facilitate a five year strategic plan with staff and board",
                                                  "inherit_delivery": "1", "inherit_areas": "1", "inherit_sizes": "1",
                                                  "inherit_value": "1"})
    phone = decide(client, csrf, "V1", "accept", "dental_offices")
    assert "Dental offices" in phone
    html_ = search_posted(client, csrf, ["V1", "V2"])
    rows = re.findall(r'data-service="(V\d)" data-status="(\w+)"', html_)
    assert {sid for sid, _ in rows} == {"V1", "V2"}
    assert "This service shares no words with the request." in html_          # the receptionist, on a planning request
    form = re.search(r'name="key" value="([^"]+)"><input type="hidden" name="origin" value="(\w+)">'
                     r'<input type="hidden" name="version" value="([0-9a-f]+)">', html_)
    overview = page(client, PROFILE)
    for sid in ("V1", "V2"):
        overview = page(client, PROFILE)
        client.post(f"{PROFILE}/services/{sid}/status", data={"csrf": csrf, "revision": rev(overview), "action": "archive"})
    assert form, "no request could be taken"
    key, origin, version = form.groups()
    assert origin != "list"
    taken = client.post(f"{MATCH}/take", data={"csrf": csrf, "key": key, "origin": origin, "version": version})
    assert taken.status_code == 409 and "archived or removed" in htmllib.unescape(text(taken))
    assert stores(env)[2].get(owner("agency@test.co")) is None                 # nothing went into review
    assert outbox_empty(env)


# ------------------------------------------------------------------------------------------- journey E
def test_journey_e_drone_photography_with_an_own_customer_type_and_honest_coverage(env):
    client = env.signed_in("drone@test.co")
    csrf = env.csrf(client)
    env.app.config["PROPOSAL_ENCODER"] = "the semantic model is not set up on this computer"   # words only here
    setup(client, csrf, service_name="Commercial drone photography",
          service_description="Aerial photos and video of commercial properties and construction progress")
    customers = page(client, f"{PROFILE}/services/V1/customers")
    assert "Real estate agencies" in customers or "Builders" in customers
    after = decide(client, csrf, "V1", "custom", custom_name="Solar farm operators")
    assert "Solar farm operators" in main_text(after) and "Searchable by name" in main_text(after)   # 2026-12-19: searched by name
    mapped = decide(client, csrf, "V1", "custom", custom_name="real estate brokers")
    assert "the closest Solwise customer type" in main_text(mapped)
    assert pstore(env).service(owner("drone@test.co"), "V1")["categories"] == ["real_estate_agencies"]
    edit = page(client, f"{PROFILE}/edit")
    client.post(f"{PROFILE}/save", data={"csrf": csrf, "revision": rev(edit), "reach": "national"})
    overview = main_text(page(client, PROFILE))
    assert "western United States" in overview                                     # coverage said plainly


# ------------------------------------------------------------------------------------------- review 2026-12-19
def test_a_verified_list_request_blocked_by_the_profile_cannot_be_taken(env):
    """Review finding 2: list requests skipped the profile's hard rules when taken into review."""
    from proposal_discovery_fixtures import OPEN, write
    client, csrf = signed(env, "list@test.co")
    write(env.app.config["OUTREACH_STORE"]().path.parent, [OPEN])
    setup(client, csrf, service_name="Strategic planning facilitation", delivery=["remote"],
          service_description="Facilitate a five year strategic plan with staff and board")
    svc = page(client, f"{PROFILE}/services/V1")
    client.post(f"{PROFILE}/services/save", data={"csrf": csrf, "revision": rev(svc), "service_id": "V1",
                                                  "name": "Strategic planning facilitation", "service_exclude_words": "harbor",
                                                  "inherit_delivery": "1", "inherit_areas": "1", "inherit_sizes": "1",
                                                  "inherit_value": "1"})
    assert pstore(env).service(owner("list@test.co"), "V1")["exclude_words"] == ["harbor"]
    html_ = search_posted(client, csrf, ["V1"])
    card = html_[html_.index("Harbor Test Alliance"):]
    form = take_form_any(card)
    assert form["origin"] == "list"
    taken = client.post(f"{MATCH}/take", data={"csrf": csrf, **form})
    assert taken.status_code == 409 and "blocked for your services" in htmllib.unescape(text(taken))
    assert stores(env)[2].get(owner("list@test.co")) is None


def take_form_any(html_):
    found = re.search(r'name="key" value="([^"]+)"><input type="hidden" name="origin" value="(\w+)">'
                      r'<input type="hidden" name="version" value="([0-9a-f]+)">', html_)
    assert found, "no take form"
    return dict(zip(("key", "origin", "version"), found.groups()))


def test_a_profile_posted_search_needs_an_approved_fact_even_when_posted_directly(env):
    """Review finding 5: the services' own words counted as a capability with no approved fact."""
    client = env.signed_in("nofacts@test.co")
    csrf = env.csrf(client)
    setup(client, csrf, service_name="Strategic planning facilitation", service_description="Facilitate strategic plans")
    response = client.post(f"{MATCH}/search", data={"csrf": csrf, "profile": "1", "services": ["V1"]})
    assert response.status_code == 303 and env.fetch.calls == []
    assert "Approve at least one supporting fact first" in htmllib.unescape(text(client.get(response.headers["Location"])))
    assert pstore(env).last_search(owner("nofacts@test.co"), "posted") is None


def test_a_businesses_only_profile_does_not_search_posted_projects(env):
    client, csrf = signed(env, "biz@test.co")
    setup(client, csrf, service_name="Strategic planning", opportunities="prospects")
    response = client.post(f"{MATCH}/search", data={"csrf": csrf, "profile": "1", "services": ["V1"]})
    assert response.status_code == 303 and env.fetch.calls == []
    assert "businesses to approach only" in htmllib.unescape(text(client.get(response.headers["Location"])))


def test_service_ids_from_past_searches_are_never_given_to_a_new_service(env):
    """Review finding 6: after Delete profile, a new service became V1 and an old search's V1 pointed at it."""
    client, csrf = signed(env, "ids@test.co")
    setup(client, csrf, service_name="Strategic planning", delivery=["remote"], service_description="Facilitate strategic plans")
    search_posted(client, csrf, ["V1"])
    assert client.post(f"{PROFILE}/delete", data={"csrf": csrf, "confirm": "delete"}).status_code == 303
    assert pstore(env).profile(owner("ids@test.co")) is None
    setup(client, csrf, service_name="Bookkeeping")
    assert [s["id"] for s in pstore(env).services(owner("ids@test.co"))] == ["V2"]
