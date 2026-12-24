"""Search says what it did with each word (science audit 1, H7, M4, M7, L3, L5 and the auditor's own questions)."""

import pytest
from opportunity_fixtures import DAY, FakeHttp, build, gh_job, grant

from gambit.opportunities import place as places, query, search, sources, tagging

NIH = "National Institutes of Health"


def notice(n, title, text, agency="HHS-NIH11", name=NIH, **kw):
    row, whole = grant(n, title, text, **kw)
    row["agencyCode"], whole["agencyDetails"] = agency, {"agencyName": name}
    return row, whole


@pytest.fixture(scope="module")
def cat(tmp_path_factory):
    http = FakeHttp()
    http.grants = [notice(1, "Cancer Biology Research (R01)", "<p>Supports cancer research.</p>"), notice(2, "Blood Cancer Program (R21)", "<p>Supports cancer research, with leukemia as one aim.</p>"),
                   notice(3, "Tumor Biology Centers (P30)", "<p>Cancer centers of the National Cancer Institute.</p>"), notice(4, "Climate Change Program", "<p>Climate change research.</p>", "NSF", "U.S. National Science Foundation"),
                   notice(5, "Ocean Drilling", "<p>Ocean research at sea.</p>", "NSF", "U.S. National Science Foundation"), notice(6, "SBIR Phase II Medical Device Program", "<p>Supports medical devices.</p>", who=("23",)),
                   notice(7, "Single Source: Cancer Registry Work", "<p>Cancer registry.</p>"), notice(8, "Postdoctoral Research Fellowships in Biology (PRFB)", "<p>Biology fellowships.</p>", "NSF", "U.S. National Science Foundation", who=("99",))]
    http.greenhouse = {"jobs": [gh_job(1, "Scientist, Oncology", "<p>Cancer biology. Cancer models.</p>")]}
    return build(tmp_path_factory.mktemp("w") / "o.db", http)[0]


def ask(text, **kw):
    return places.from_query(places.to_query(places.searched(places.Place(q=text), frozenset()))).ask   # as the page does it, through the address


def titles(cat, text):
    return [o["title"] for o in search.run(cat, ask(text), DAY).rows]


# ---- a specific word stays in sight

@pytest.mark.parametrize("text,named", [("leukemia grants", ("cancer:leukemia",)), ("malaria research funding", ("microbiology:malaria",)), ("epilepsy", ("neuroscience:epilepsy",)), ("AlphaFold jobs", ("docking:alphafold",)),
                                        ("quantum computing funding", ("physics:quantum computing",)), ("cancer grants", ()), ("neuroscience internships", ()), ("neuroscientist", ()), ("genomic data jobs", ()), ("Kubernetes", ("docker:kubernetes",)), ("heart disease grants", ("physiology:heart disease",)), ("cryo-EM scientist", ("microscopy:cryo-em",)), ("neurodegeneration funding", ("neuroscience:neurodegeneration",)), ("oncology jobs", ()),
                                        ("AI internships", ()), ("artificial intelligence", ()), ("FACS technician", ())])
def test_a_narrow_word_is_remembered_beside_its_field(text, named):
    assert query.read(text).named == named


# ---- short names

def test_an_agencys_short_name_finds_its_notices(cat):
    assert set(titles(cat, "NIH cancer grants")) == {"Cancer Biology Research (R01)", "Blood Cancer Program (R21)", "Tumor Biology Centers (P30)", "Single Source: Cancer Registry Work"}
    assert titles(cat, "NCI grants") == ["Tumor Biology Centers (P30)"]
    assert titles(cat, "NSF postdoctoral fellowship in biology") == ["Postdoctoral Research Fellowships in Biology (PRFB)"]


@pytest.mark.parametrize("name,top,want", [("Office of Science", "Department of Energy - Office of Science", "Department of Energy, Office of Science"), ("NASA Headquarters", "National Aeronautics and Space Administration", "NASA"),
                                           ("DOC NOAA - ERA Production", "Department of Commerce", "National Oceanic and Atmospheric Administration"), ("Munitions Directorate", "Department of Defense", "Department of Defense, Munitions Directorate"),
                                           ("Air Force Office of Scientific Research", "Department of Defense", "Air Force Office of Scientific Research"), ("Geological Survey", "Department of the Interior", "US Geological Survey"),
                                           ("U.S. National Science Foundation", "U.S. National Science Foundation", "National Science Foundation")])
def test_an_agency_is_named_so_a_person_knows_it(name, top, want):
    assert sources.agency_name({"agencyDetails": {"agencyName": name}, "topAgencyDetails": {"agencyName": top}}, {}) == want


# ---- words that cannot all be met

def test_when_no_posting_has_every_word_those_with_some_can_be_shown(cat):
    a = ask("registry zebrafish cancer")
    assert search.count(cat, a, DAY) == 0
    from dataclasses import replace
    some = replace(a, any_word=True)
    assert [o["title"] for o in search.run(cat, some, DAY).rows] == ["Single Source: Cancer Registry Work"]
    assert places.from_query(places.to_query(places.Place(some))).ask.any_word is True


@pytest.mark.parametrize("text,career,applicant", [("immunology grants for early stage investigators", ("faculty",), None), ("grants for new faculty", ("faculty",), None), ("SBIR phase I funding for medical devices", None, ("small_business",)),
                                                   ("STTR grants", None, ("small_business",))])
def test_words_researchers_and_companies_use(text, career, applicant):
    got = query.read(text)
    assert got.filters.get("career") == career and got.filters.get("applicant") == applicant and got.words == ""


@pytest.mark.parametrize("text,state,words", [("MD jobs", None, "md"), ("jobs in MD", ("MD",), ""), ("labs near Rockville, MD", ("MD",), ""), ("Maryland jobs", ("MD",), "")])
def test_md_is_a_degree_unless_a_place_is_meant(text, state, words):
    got = query.read(text)
    assert got.filters.get("state") == state and got.words == words


# ---- who may apply, from the notice's own words

@pytest.mark.parametrize("text,want", [
    ("*Who May Submit Proposals: Proposals may only be submitted by the following: - Institutions of Higher Education (IHEs) accredited in the U.S. -Non-profit, non-academic organizations: Independent museums.", {"university", "nonprofit"}),
    ("Eligible applicants are institutions of higher education, other nonprofits, commercial organizations, international organizations, and state, local and Indian tribal governments. Federal agencies are not eligible to apply.",
     {"university", "nonprofit", "company", "government"}),
    ("This special notice seeks proposals from one or more for-profit firms.", {"company"}),
    ("*Who May Submit Proposals: Proposals may only be submitted by the following: -Non-profit, non-academic organizations: Independent museums located in the U.S. that are directly associated with research. -Institutions of Higher Education (IHEs): Two- and four-year IHEs. *Who May Serve as PI: Anyone at a small business.", {"university", "nonprofit"}),
    ("This competition is open only to, and proposals are to be submitted only by, U.S. institutions of higher education (universities) with degree-granting programs.", {"university"}),
    ("Universities are not eligible to apply.", set()), ("The principal investigator must work at a university.", set()),
])
def test_kinds_of_applicant_named_in_the_text_are_read(text, want):
    assert set(sources.applicants_in(text)) == want and all(q in text for q in sources.applicants_in(text).values())


def test_others_is_shown_but_never_a_filter(tmp_path):
    http = FakeHttp()
    http.grants = [grant(1, "Genomics Program", "<p>Genomics research.</p>", who=("25",))]
    http.grants[0][1]["synopsis"]["applicantEligibilityDesc"] = "<p>See the notice.</p>"
    cat = build(tmp_path / "o.db", http, sources="grants_gov")[0]
    found = search.run(cat, search.Ask(filters={"applicant": ("university",)}), DAY)
    assert found.total == 0 and found.unstated == 1 and {t["value"] for t in cat.all()[0]["tags"] if t["facet"] == "applicant"} == {"other"}


# ---- order and language

def test_a_notice_written_for_one_applicant_comes_last(cat):
    for sort in ("relevance", "newest", "deadline"):
        from dataclasses import replace
        rows = search.run(cat, replace(ask("cancer grants"), sort=sort), DAY).rows
        assert rows[-1]["title"].startswith("Single Source")


@pytest.mark.parametrize("text,other", [("We are looking for a scientist to join our team and work on the genomics of plants. You will design experiments and report the results to the group each week with care, and you will help to run the lab for us all in the city of Boston.", False),
                                        ("Wir suchen eine Person für unser Labor in Berlin. Sie arbeiten im Team und führen Analysen durch, werten Daten aus und dokumentieren die Ergebnisse. Sie haben eine abgeschlossene Ausbildung als Laborant und Erfahrung in der Qualitätskontrolle.", True),
                                        ("フラットアイアンヘルス株式会社はエフ・ホフマン・ラ・ロシュの独立子会社であり、2020年に東京に日本オフィスを設立しました。当社は、より良く長い人生を", True), ("Short text.", False)])
def test_a_posting_in_another_language_is_marked(text, other):
    assert tagging.not_english(text) is other


def test_a_place_written_in_another_script_is_outside_the_us():
    assert tagging.states_in("北海道") == {"intl"} and tagging.states_in("Москва") == {"intl"}


def test_an_award_floor_is_said_as_a_floor():
    from gambit.web import discover_view as view
    o = {"pay_min": None, "pay_max": None, "award_min": 110000.0, "award_max": None, "facts": {}}
    assert view.pay(o) == "Awards from $110,000"
