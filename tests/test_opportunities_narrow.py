"""A narrow word narrows, "or" means either, and what had to be relaxed is said (2026-12-23, after measuring the reviewer's questions)."""

import re
from dataclasses import replace

import pytest
from opportunity_fixtures import DAY, FakeHttp, build, gh_job, grant

from gambit.opportunities import place as places, query, search, tagging


@pytest.fixture(scope="module")
def cat(tmp_path_factory):
    http = FakeHttp()
    http.grants = [grant(1, "Cancer Biology Research (R01)", "<p>Supports cancer research.</p>"), grant(2, "Blood Cancer Program (R21)", "<p>Supports cancer research, with leukemia as one aim.</p>"),
                   grant(3, "Climate Change Program", "<p>Climate change research.</p>"), grant(4, "Ocean Drilling", "<p>Ocean research at sea.</p>"), grant(5, "Immune Tolerance (R01)", "<p>Immunology research.</p>"),
                   grant(6, "Ruth L. Kirschstein Predoctoral Fellowship (Parent F31)", "<p>Supports training in any health field.</p>"), grant(7, "Neuroscience Predoctoral Fellowship (F31)", "<p>Supports neuroscience.</p>"),
                   grant(8, "NIH Research Project Grant (Parent R01 Clinical Trial Not Allowed)", "<p>Supports projects.</p>")]
    http.greenhouse = {"jobs": [gh_job(1, "Scientist, Medicinal Chemistry", "<p>Drug discovery with medicinal chemistry every day.</p>"), gh_job(2, "Scientist, In Vitro Pharmacology", "<p>Drug discovery assays every day.</p>"),
                                gh_job(3, "Thin Film Scientist", "<p>Materials science of thin films.</p>"), gh_job(4, "Crystallography Associate", "<p>Research associate using X-ray diffraction in our laboratory.</p>")]}
    return build(tmp_path_factory.mktemp("n") / "o.db", http)[0]


def typed(cat, text):
    return places.from_query(places.to_query(places.typed(cat, places.from_query(places.urlencode({"q": text})), DAY)))


def titles(cat, text):
    p = typed(cat, text)
    return [o["title"] for o in search.run(cat, p.ask, DAY).rows], p.ask


def test_a_narrow_word_narrows_and_can_be_let_go(cat):
    found, ask = titles(cat, "leukemia grants")
    assert found == ["Blood Cancer Program (R21)"] and ask.named == ("cancer:leukemia",) and ask.about == ("cancer",)
    wide = places.without(places.Place(ask), "named", "cancer:leukemia")
    assert search.count(cat, wide.ask, DAY) == 2 and wide.ask.about == ("cancer",)
    assert places.without(places.Place(ask), "about", "cancer").ask.named == ()     # the field goes, and its word with it


def test_the_registrys_own_form_of_the_word_is_looked_for(cat):
    assert titles(cat, "medicinal chemist")[0] == ["Scientist, Medicinal Chemistry"]


def test_a_narrow_word_nobody_uses_is_left_out_and_the_field_stays(cat):
    found, ask = titles(cat, "lymphoma grants")
    assert ask.named == () and set(found) == {"Cancer Biology Research (R01)", "Blood Cancer Program (R21)"}


def close(cat, text):
    p = typed(cat, text)
    found = search.run(cat, p.ask, DAY)
    return found.total, {o["title"]: o["misses"] for o in found.close}


def test_two_subjects_nothing_covers_together_are_shown_apart_with_what_each_misses(cat):
    total, near = close(cat, "funding for climate change and ocean research")
    assert total == 0 and set(near) == {"Climate Change Program", "Ocean Drilling"} and near["Ocean Drilling"] == ["does not mention \u201cclimate change\u201d"]


def test_or_means_either(cat):
    found, ask = titles(cat, "thin film deposition or X-ray diffraction scientist")
    assert ask.any_topic and set(found) == {"Thin Film Scientist", "Crystallography Associate"}


def test_when_nothing_says_the_level_those_that_do_not_say_are_close(cat):
    total, near = close(cat, "immunology grants for early stage investigators")
    assert total == 0 and near["Immune Tolerance (R01)"] == ["does not say it is for new faculty"]


def test_a_near_one_is_never_of_another_kind_and_never_repeats_a_match(cat):
    p = typed(cat, "leukemia grants")
    found = search.run(cat, p.ask, DAY)
    assert [o["title"] for o in found.rows] == ["Blood Cancer Program (R21)"] and [(o["title"], o["misses"]) for o in found.close] == [("Cancer Biology Research (R01)", ["does not mention \u201cleukemia\u201d"]), ("NIH Research Project Grant (Parent R01 Clinical Trial Not Allowed)", [])]
    assert all(o["type"] == "grant" for o in found.close) and found.total == 1   # a near one is not counted as a match
    assert search.run(cat, search.Ask(), DAY).close == [] and search.run(cat, replace(p.ask, sort="newest"), DAY).close == []


def test_one_extra_word_never_empties_the_page(cat):   # science audit 2: "shared instrumentation grant for a mass spectrometer" found nothing
    total, near = close(cat, "shared cancer grants for zebra leukemia people")
    assert "Blood Cancer Program (R21)" in near or total


def test_a_word_no_posting_has_gives_no_list_when_it_was_all_that_mattered(cat):   # science audit 2, N18
    found = search.run(cat, typed(cat, "fulbright funding").ask, DAY)
    assert found.total == 0 and found.close == []


def test_words_are_found_whatever_their_ending(cat):   # the index keeps stems, and a long beginning used to meet none of them
    from gambit.opportunities import query as q
    assert q.looked_for("neuroscience", "neurodegeneration").startswith('"neurodegen')
    assert titles(cat, "heart disease grants")[1].named == () and query.read("heart disease grants").named == ("physiology:heart disease",)


def test_a_phd_students_fellowship_search_shows_the_ones_for_any_health_field(cat):   # science audit 2: "finds nothing, though the F31 is there"
    p = typed(cat, "fellowship for a PhD student in cancer biology")
    found = search.run(cat, p.ask, DAY)
    assert found.total == 1 and found.rows[0]["title"].startswith("Ruth L. Kirschstein") and found.rows[0]["takes_any"]   # it takes any health field: that is a result (design re-check, U6)


def test_a_hostile_named_part_is_dropped():
    for text in ("named=cancer:", "named=nosuch:leukemia", "named=cancer:%22%20OR%20x", "named=" + "cancer:" + "x" * 500, "named=python:python"):
        assert all(re.fullmatch(r"[a-z_]+:[\w '-]{2,60}", n) for n in places.from_query(text + "&about=cancer").ask.named)


def test_parent_notices_are_counted_apart_and_shown_when_asked(cat):
    ask = search.Ask(about=("neuroscience",), filters={"type": ("fellowship",)})
    found = search.run(cat, ask, DAY)
    assert [o["title"] for o in found.rows] == ["Neuroscience Predoctoral Fellowship (F31)"] and found.any_field == 1
    more = search.run(cat, replace(ask, any_field=True), DAY)
    assert [o["title"] for o in more.rows] == ["Neuroscience Predoctoral Fellowship (F31)", "Ruth L. Kirschstein Predoctoral Fellowship (Parent F31)"]
    assert more.rows[1]["takes_any"] and not more.rows[0]["takes_any"]
    assert search.run(cat, search.Ask(about=("physics",), filters={"type": ("fellowship",)}), DAY).any_field == 0      # NIH funds health research
    assert search.run(cat, search.Ask(filters={"type": ("fellowship",)}), DAY).any_field == 0                          # already in the list
    assert search.run(cat, search.Ask(about=("neuroscience",)), DAY).any_field == 0                                    # not a search for funding
    assert places.from_query(places.to_query(places.Place(replace(ask, any_field=True)))).ask.any_field


@pytest.mark.parametrize("title,kind", [("Associate Director, International Market Access and Pricing, Immunology", ""), ("Publications Manager- Immunology", ""), ("Account Supervisor - Neuroscience", ""), ("Staff Product Manager, AI Product", ""),
                                        ("Associate Director, Immunology Training", ""), ("Director, Medical Payer Strategy, Immunology (Gastroenterology)", ""), ("Senior Manager, Regulatory Affairs US Advertising and Promotion - Immunology", ""),
                                        ("Senior Manager, Market Insights & Analytics - Neuroscience Pipeline", ""), ("Information Research M&A Integration Lead", ""), ("EHS Manager - Industrial Hygiene and Lab Safety", ""),
                                        ("Vice President, Head of Immunology and Inflammation Development", "science"), ("Director, Epidemiology", "science"), ("Senior Director, Translational Medicine", "science"), ("Scientist, Product Development", "science"),
                                        ("Medical Science Liaison Oncology", "science"), ("Associate Dir, Protein Sciences", "science"), ("Postdoctoral Researcher, Training Program", "science")])
def test_a_disease_area_in_an_office_title_is_not_a_science_role(title, kind):
    assert tagging.role_kind(title) == kind


@pytest.mark.parametrize("title,field", [("Postdoctoral Fellow, Hahn Lab - Brain Aging", "neuroscience"), ("Postdoctoral Fellow, Ruby Lab - Extracellular Matrix in Aging", "physiology"), ("Scientist, Computational Chemistry", "chemistry"),
                                         ("Postdoctoral Fellow, Coarse-Grained Modeling", "chemistry")])
def test_fields_named_by_a_lab(title, field):
    body = "<p>Molecular simulations and force fields are our tools here.</p>" if "Coarse" in title else "<p>Work with us.</p>"
    assert field in {t.value for t in tagging.read_posting(title, tagging.lines(f"{body}{body.replace('our', 'the')}")).tags if t.facet == "discipline"}


def test_every_line_a_fact_was_read_from_is_kept_in_the_text(tmp_path):
    http = FakeHttp()
    http.greenhouse = {"jobs": [gh_job(n, f"Scientist {n}, Genomics", f"<p>Genomics for project {n}.</p><p><strong>Ph.D. in Biology required</strong></p><p>We cannot sponsor visas.</p><p><strong>The base salary for this position is $95,000.</strong></p>") for n in range(1, 6)]}
    cat = build(tmp_path / "o.db", http, sources="boards")[0]
    for o in (x for x in cat.all() if x["title"].startswith("Scientist ")):
        f = o["facts"]
        assert f["degree"]["quote"] in o["body"] and f["limits"][0]["quote"] in o["body"] and f["pay_quote"] in o["body"]


def test_an_employers_http_address_is_opened_over_https(tmp_path):
    http = FakeHttp()
    http.greenhouse["jobs"][0]["absolute_url"] = "http://www.example-lab.org/careers/?gh_jid=1"
    cat = build(tmp_path / "o.db", http, sources="boards")[0]
    assert "https://www.example-lab.org/careers/?gh_jid=1" in {o["url"] for o in cat.all()}


@pytest.mark.parametrize("text,filters,words", [("research training programs for undergraduates", {"type": ("training",), "career": ("undergraduate",)}, ""), ("single cell RNA-seq analysis in R", {}, "")])
def test_general_words_do_not_empty_a_search(text, filters, words):
    got = query.read(text)
    assert got.filters == filters and got.words == words


# ---- found while judging results (2026-12-23)

def test_a_full_job_is_never_shown_as_a_postdoc_or_student_post_that_does_not_say(tmp_path):
    http = FakeHttp()
    http.greenhouse = {"jobs": [gh_job(1, "Machine Learning Scientist, Protein Design", "<p>Protein design with machine learning.</p><p>Protein design.</p>"), gh_job(2, "Postdoctoral Fellow, Machine Learning", "<p>Machine learning for biology.</p>"),
                                gh_job(3, "Protein Design Intern", "<p>Protein design.</p><p>Protein design tools.</p>")]}
    cat = build(tmp_path / "o.db", http, sources="boards")[0]
    for level in ("postdoctoral", "undergraduate"):
        found = search.run(cat, search.Ask(about=("structural_biology",), filters={"career": (level,)}, unstated=True), DAY)
        assert "Machine Learning Scientist, Protein Design" not in [o["title"] for o in found.rows]
    assert [o["title"] for o in search.run(cat, search.Ask(about=("structural_biology",), filters={"career": ("undergraduate",)}, unstated=True), DAY).rows] == ["Protein Design Intern"]
    assert "Machine Learning Scientist, Protein Design" in [o["title"] for o in search.run(cat, search.Ask(filters={"career": ("experienced",)}, unstated=True), DAY).rows]
    p = typed(cat, "postdoc in protein design and machine learning")
    found = search.run(cat, p.ask, DAY)
    assert found.rows == [] and [o["title"] for o in found.close] == ["Postdoctoral Fellow, Machine Learning"] and "protein design" in found.close[0]["misses"][0]


def test_a_students_best_match_is_an_internship_before_a_full_job(tmp_path):
    from gambit.opportunities import match, profile
    me = profile.from_resume("B.S. in Business Administration, Fresno Test University, expected May 2099\n- Python, SQL and pandas projects", today=DAY)
    def o(kind, title, skills, **facts):
        return {"source": "greenhouse", "type": kind, "title": title, "facts": {"degree": None, "years": None, **facts}, "tags": [{"facet": "skill", "value": s, "strength": "required", "quote": s} for s in skills]}
    intern, job = o("internship", "Data Intern", ["python"]), o("research_position", "Applied AI Data Scientist", ["python", "sql", "pandas"], years={"least": 3, "quote": "3 years"})
    assert match.compare(intern, me).now > match.compare(job, me).now


@pytest.mark.parametrize("title,level", [("Animal Technician IV", "experienced"), ("Animal Technician I", "entry"), ("Research Associate III", "experienced"), ("Lab Analyst 4", "experienced"), ("Research Associate", "entry"), ("Lab Technician II", "entry")])
def test_a_grade_in_the_title_is_read(title, level):
    assert {t.value for t in tagging.read_posting(title, [("Work with us.", "")]).tags if t.facet == "career"} == {level}


@pytest.mark.parametrize("title,needs,kind", [("Scientist", "<p>Bachelor's degree and 1 year of experience.</p>", "research_position"), ("Technical Student, Physics", "<p>Physics.</p>", "internship"),
                                              ("Short Term Programme 2027 - Physics", "<p>Currently enrolled in a degree in physics.</p>", "internship"), ("Scientist, Physics", "<p>This internship lasts six months.</p>", "internship")])
def test_an_employers_internship_box_is_believed_only_when_the_posting_agrees(tmp_path, title, needs, kind):
    from opportunity_fixtures import smart_job

    from gambit.opportunities import sync
    from gambit.opportunities.catalog import Catalog
    http, cat = FakeHttp(), Catalog(tmp_path / "o.db")
    http.smart = [smart_job(1, title, "internship", needs=needs)]
    sync.run(cat, http, today=DAY, boards=(("smartrecruiters", "TestLab", "Test Lab"),), only="boards")
    assert [o["type"] for o in cat.all()] == [kind]


@pytest.mark.parametrize("title,kind", [("Senior Research Scientist, Open Ecosystem", "science"), ("Research Internship, Open Ecosystem", "science"), ("Predoctoral Young Investigator, Open Ecosystem", "science"), ("Young Investigator, Climate Modeling", "science"),
                                        ("Scientist, Market Insights", "science"), ("Research Associate, Product Management", "science"), ("Ecosystem Manager, AI Materials Foundry", ""), ("Sales Scientist", ""), ("Account Manager, Research", ""), ("Recruiter, Research Scientists", "")])
def test_a_title_that_opens_with_a_research_role_stays(title, kind):
    assert tagging.role_kind(title) == kind


def test_pre_and_postdoctoral_posts_by_their_other_names():
    level = lambda title: {t.value for t in tagging.read_posting(title, [("Work with us.", "")]).tags if t.facet == "career"}  # noqa: E731
    assert tagging.job_type("Young Investigator, Climate Modeling") == "postdoc" and level("Young Investigator, Climate Modeling") == {"postdoctoral"}
    for title in ("Predoctoral Young Investigator, Open Ecosystem", "Post-baccalaureate Research Fellow", "Postbac Researcher"):
        assert tagging.job_type(title) == "research_position" and level(title) == {"entry"}, title
