"""What the page says must be so, and what a person rules out must not come first (experience review 2, 2026-12-23)."""

from dataclasses import replace

import pytest
from opportunity_fixtures import DAY, FakeHttp, build, gh_job, grant

from gambit.opportunities import match, place as places, prepare, profile, query, search, tagging
from gambit.opportunities.catalog import status_on
from gambit.web import discover_view as view


def notice(n, title, text, **kw):
    return grant(n, title, text, **kw)


@pytest.fixture(scope="module")
def cat(tmp_path_factory):
    http = FakeHttp()
    http.greenhouse = {"jobs": [gh_job(1, "Genomics Scientist", "<p>Genomics.</p>", "San Diego, California, United States"), gh_job(2, "Genomics Scientist II", "<p>Genomics work.</p><p>Pay: $30 - $42 per hour.</p>", "Boston, MA"),
                                gh_job(3, "Genomics Intern (PhD)", "<p>Genomics with us.</p>"), gh_job(4, "Genomics Intern (MS or PhD)", "<p>Genomics with them.</p>"), gh_job(5, "Postdoctoral Fellow, Genomics", "<p>Genomics for all.</p>")]}
    http.grants = [notice(1, "Medical Device Research (R01)", "<p>Medical devices.</p>", who=("20", "23")), notice(2, "PHS 2026 Omnibus Solicitation for SBIR Grant Applications (Parent SBIR [R43/R44])", "<p>Any health topic.</p>", who=("23",)),
                   notice(3, "NIH Research Project Grant (Parent R01)", "<p>Any topic.</p>", who=("20", "23"))]
    http.grants[0][0]["openDate"], http.grants[0][0]["closeDate"] = "07/01/2011", ""
    return build(tmp_path_factory.mktemp("s") / "o.db", http)[0]


def typed(cat, text):
    p = places.from_query(places.to_query(places.typed(cat, places.from_query(places.urlencode({"q": text})), DAY)))
    return [o["title"] for o in search.run(cat, p.ask, DAY).rows], p


def test_what_is_ruled_out_does_not_come_first(cat):
    assert query.wanted("genomics jobs not in California") == "genomics jobs"
    found, p = typed(cat, "genomics jobs not in California")
    assert found == ["Genomics Scientist II"] and p.ask.not_state == ("CA",) and query.read("jobs not in California").notes == ()
    assert places.without(p, "not_state", "CA").ask.not_state == () and "was not used" in query.read("jobs not at Calico").notes[0]


def test_does_not_ask_for_a_phd_means_it(cat):
    found = search.run(cat, search.Ask(about=("genomics",), no_phd=True), DAY)
    assert {o["title"] for o in found.rows} == {"Genomics Scientist", "Genomics Scientist II", "Genomics Intern (MS or PhD)"}


def test_each_row_names_only_what_it_does_not_state(cat):
    found = search.run(cat, search.Ask(about=("genomics",), filters={"career": ("experienced",)}, paid=True, unstated=True), DAY)
    row = next(o for o in found.rows if o["title"] == "Genomics Scientist II")
    assert row["silent"] == [] and next(o for o in found.rows if o["title"] == "Genomics Scientist")["silent"] == ["career", "paid"]
    assert view.silent_words(["career", "paid"]) == "Does not state a career level or pay" and view.silent_words([]) == ""


def test_a_search_for_sbir_starts_with_sbir_notices(cat):
    found, p = typed(cat, "SBIR phase I funding for medical devices")
    assert p.ask.first == "sbir" and found[0].startswith("PHS 2026 Omnibus") and "NIH Research Project Grant (Parent R01)" not in found and "Medical Device Research (R01)" in found


def test_a_very_old_notice_without_a_closing_date_is_not_called_open(cat):
    old = next(o for o in cat.all() if o["title"].startswith("Medical Device"))
    assert old["posted"] == "2011-07-01" and status_on(old, DAY) == "unconfirmed"
    old |= {"status": "unconfirmed", "fit": None}
    assert view.row(old, DAY, frozenset(), "")["status_line"] == "Posted Jul 1, 2011 with no closing date. Check that it is still open."


def test_removing_a_part_of_the_sentence_clears_the_box(cat):
    _, p = typed(cat, "genomics jobs")
    left = places.without(p, "about", "genomics")
    assert left.q == "" and left.ask.text == "" and places.without(replace(p, read=()), "type").q == "genomics jobs"


def test_who_applies_names_the_kinds_the_notice_lists(cat):
    o = next(o for o in cat.all() if o["title"].startswith("Medical Device"))
    said = next(c for c in match.compare(o, profile.Profile()).checks if c.kind == "applicant")
    assert said.words == "Organizations apply: universities and small companies. A person goes through one, starting with its research office."


def test_the_count_is_about_the_person_not_their_resume():
    o = {"source": "greenhouse", "type": "research_position", "title": "Scientist", "facts": {"degree": None, "years": None}, "tags": [{"facet": "skill", "value": v, "strength": "required", "quote": v} for v in ("python", "sql")]}
    me = profile.Profile(skills={"python": "x"})
    assert match.compare(o, me).words == "You have 1 of the 2 skills we found in it."
    assert match.compare({**o, "tags": o["tags"][:1]}, me).words == "You have the one skill we found in it." and match.compare({**o, "tags": []}, me).words == ""
    assert match.line(match.compare(o, me))[0] == "plain"           # colour only for what stands in the way


def test_language_models_are_seen_on_a_resume():
    assert "llm" in profile.from_resume("B.S. Computer Science, 2019\n- Helped a professor compare language models for reading papers.", today=DAY).skills


def test_a_different_subject_is_named():
    o = {"source": "greenhouse", "type": "research_position", "title": "Engineer", "facts": {"degree": {"least": "bachelors", "quote": "BS in computer science or statistics", "firm": True}, "years": None},
         "tags": [{"facet": "studies", "value": v, "strength": "required", "quote": "q"} for v in ("computer_science", "statistics")]}
    assert match.line(match.compare(o, profile.from_resume("B.S. in Business Administration, Test University, 2019\n- Python", today=DAY)))[1].startswith("Wants Computer science or similar")


def test_words_do_not_run_together_where_markup_was():
    assert tagging.lines("<p><span>Subject to eligibility.</span><span>Foreign groups may not apply.</span></p>") == [("Subject to eligibility.", ""), ("Foreign groups may not apply.", "")]
    assert tagging.lines("<p>See Grants.gov and node.js, e.g. here.</p>") == [("See Grants.gov and node.js, e.g. here.", "")]


@pytest.mark.parametrize("place,want", [("South San Francisco, California, United States", "South San Francisco, CA"), ("Boston, MA, USA", "Boston, MA"), ("San Francisco, CA USA", "San Francisco, CA"), ("Remote, United States", "Remote, United States"), ("Zürich", "Zürich"), ("New York, New York, United States", "New York, NY"),
                                        ("Austin, Texas, United States; South San Francisco, California, United States", "Austin, TX; South San Francisco, CA")])
def test_a_place_is_written_short(place, want):
    assert view.where({"place": place}) == want


def test_getting_ready_agrees_with_who_can_apply(cat):
    person = {"source": "grants_gov", "type": "challenge", "title": "Open Prize", "org": "NIH", "url": "https://x.example", "deadline": "2027-01-01", "facts": {"award": None, "number": "P-1", "limits": []}, "tags": [{"facet": "applicant", "value": "individual", "strength": "stated", "quote": "Individuals may apply."}, {"facet": "skill", "value": "python", "strength": "required", "quote": "q"}]}
    me = profile.Profile(skills={"python": "Built Python tools."})
    steps = " ".join(s["words"] for s in prepare.checklist(person, me))
    assert "A person can apply" in steps and "Check who may submit" not in steps and "whether I could" not in prepare.note(person, me, name="")
    job = {**person, "source": "greenhouse", "type": "research_position", "title": "Neuroengineer Intern", "org": "Lab", "tags": [{"facet": "skill", "value": v, "strength": "required", "quote": "q"} for v in ("python", "ml_methods")]}
    assert "I am applying for the Neuroengineer Intern role. You ask for Python and machine learning." in prepare.note(job, profile.Profile(skills={"python": "Built Python tools.", "ml_methods": "Built Python tools."}), name="")
