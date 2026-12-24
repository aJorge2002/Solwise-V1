"""What the design re-check found in the engine and on the page (ux-audit-3, 2026-12-23: U1 to U19)."""

from __future__ import annotations

import re

import pytest
from opportunity_fixtures import DAY, FakeHttp, build, gh_job, grant

from gambit.opportunities import place as places, profile, query, search, tagging


@pytest.fixture(scope="module")
def cat(tmp_path_factory):
    http = FakeHttp()
    http.greenhouse = {"jobs": [gh_job(1, "Genomics Scientist", "<p>Genomics.</p><p>Visa sponsorship is available for this role.</p>"), gh_job(2, "Senior Genomics Scientist", "<p>Genomics.</p><p>We are unable to sponsor visas for this role.</p>"),
                                gh_job(3, "Genomics Scientist II", "<p>Genomics work.</p>"), gh_job(4, "Research Internship, Open Ecosystem", "<p>Machine learning research with us.</p><p>Machine learning.</p>"), gh_job(5, "Lab Technician", "<h3>Requirements</h3><p>PCR and cell culture.</p>"),
                                gh_job(6, "Machine Learning Scientist", "<h3>Requirements</h3><p>Python and PyTorch. Works with a lab technician.</p><p>Machine learning.</p>"), gh_job(7, "Biology Intern", "<p>Cell culture in our laboratory.</p><p>Genomics.</p>", "Boston, MA")]}
    http.grants = [grant(1, "Climate Program", "<p>Climate change research.</p>"), grant(2, "Fellowship in Oceans", "<p>Ocean research.</p>", who=("21",)), grant(3, "Old Climate Work", "<p>Climate change research.</p>", close="")]
    http.grants[0][0]["agencyCode"], http.grants[0][1]["agencyDetails"] = "NSF", {"agencyName": "U.S. National Science Foundation"}
    http.grants[2][0]["openDate"] = "07/01/2011"
    return build(tmp_path_factory.mktemp("u") / "o.db", http)[0]


def ask(cat, text):
    return places.from_query(places.to_query(places.typed(cat, places.from_query(places.urlencode({"q": text})), DAY))).ask


def found(cat, text, me=None):
    return search.run(cat, ask(cat, text), DAY, me)


@pytest.mark.parametrize("text", ["genomics jobs that sponsor visas", "visa sponsorship genomics", "H-1B genomics jobs"])
def test_a_visa_search_never_shows_an_employer_who_refuses(cat, text):   # U1
    got = found(cat, text)
    assert ask(cat, text).visa and [o["title"] for o in got.rows] == ["Genomics Scientist"] and "Senior Genomics Scientist" not in [o["title"] for o in got.close]
    assert next(o for o in got.close if o["title"] == "Genomics Scientist II")["misses"] == ["does not say it can sponsor a visa"]
    assert places.without(places.Place(ask(cat, text)), "visa").ask.visa is False


def test_a_real_title_is_found_first(cat):   # U2
    assert found(cat, "Research Internship Open Ecosystem").rows[0]["title"] == "Research Internship, Open Ecosystem"


def test_a_typed_job_title_comes_before_what_the_resume_likes(cat):   # U3
    me = profile.from_resume("M.S. in Computer Science, Test University, 2020\n- Python and PyTorch, machine learning", today=DAY)
    assert found(cat, "lab technician", me).rows[0]["title"] == "Lab Technician" and ask(cat, "lab technician").words == "lab technician"
    unsaid = found(cat, "lab technician no degree")   # one that names no degree is near, never a match (re-test 3)
    assert query.read("lab technician no degree").no_degree and unsaid.total == 0 and unsaid.close[0]["title"] == "Lab Technician" and "does not state a degree" in unsaid.close[0]["misses"]
    odd = found(cat, "clinical research coordinator Boston")
    assert odd.total == 0 and all("a different job title" in o["misses"] for o in odd.close)


def test_a_funders_letters_are_the_funder_and_small_words_are_nothing(cat):   # U7
    assert ask(cat, "NSF grants for climate change").org == "National Science Foundation" and [o["title"] for o in found(cat, "NSF grants for climate change").rows] == ["Climate Program"]
    assert query.read("I am a high school student looking for a summer internship").words == ""   # a season orders the list (re-test 3)
    assert [o["title"] for o in found(cat, "climate change grants").rows][-1] == "Old Climate Work"


def test_a_place_and_a_level_alone_still_show_what_is_near(cat):   # U8
    got = found(cat, "internships for undergraduates in Boston")
    assert got.total == 0 and ("Biology Intern", ["does not say it is for undergraduates"]) in [(o["title"], o["misses"]) for o in got.close]
    assert [w.words for w in search.wider(cat, ask(cat, "fulbright scholarship"), DAY)] == ["Fellowships here"]


def test_words_do_not_run_together_where_a_tag_stood():   # N18
    assert tagging.lines("<p>Other Eligible <b>Applicants</b>Indian/Native Governments and<i>Tribes</i> mRNA</p>") == [("Other Eligible Applicants Indian/Native Governments and Tribes mRNA", "")]


def test_a_goal_needs_something_the_person_brings():   # U10
    from test_opportunities_person import me, posting

    from gambit.opportunities import match
    who = me("B.S. in Biology, Test University, 2024").edited(goals=("neuroscience",))
    lab, shop = posting("Neuroscience Research Associate", "Bachelor's degree in biology", "Neuroscience experiments and PCR"), posting("Mechanical Engineer, Neuroscience Devices", "Bachelor's degree in mechanical engineering", "Neuroscience devices, CAD")
    assert match.compare(lab, who).next > match.compare(shop, who).next + 3
