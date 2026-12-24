"""What the independent re-test of 2026-12-23 found in searches and in what is said of a posting. Findings 4, 5, 8 and 9."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from gambit.opportunities import match, profile, query, search, tagging

TODAY = "2026-12-23"


def read(*lines, title="Scientist"):
    return tagging.read_posting(title, [(x, "required") for x in lines])


@pytest.mark.parametrize("text,place", [("jobs in Switzerland for a mechanical engineer", "Switzerland"), ("swiss chemistry jobs", "Switzerland"), ("jobs in Germany microbiology", "Germany"), ("chemistry jobs in the UK", "United Kingdom"), ("biology jobs in the US", "United States"), ("machine learning jobs in Europe", "Europe"), ("biology jobs in Indiana", "")])
def test_a_country_is_a_place(text, place):
    got = query.read(text)
    assert got.place == place and not got.words.startswith(("switz", "germ", "swiss"))


def test_a_city_with_a_us_state_is_not_abroad():
    rows = {"a": {"place": "Manchester, NH"}, "b": {"place": "Fordham, United Kingdom"}, "c": {"place": "Cambridge, MA USA; London, UK"}, "d": {"place": "Indianapolis, IN"}, "e": {"place": "Hyderabad"}}
    ix = SimpleNamespace(rows=rows, stated={"state": frozenset("acd")})
    assert search.in_place(ix, "United Kingdom") == {"b", "c"} and search.in_place(ix, "India") == {"e"} and search.in_place(ix, "United States") == {"a", "c", "d"}


def test_an_award_for_clinicians_is_found_by_profession():
    award = {"source": "grants_gov", "title": "NIDCR Dentist Scientist Career Transition Award", "facts": {"award": {"needs": "research"}}}
    k08 = {"source": "grants_gov", "title": "Mentored Clinical Scientist Career Development Award (K08)", "facts": {"award": {"needs": "clinical"}}}
    job = {"source": "ashby", "title": "Medical Director", "facts": {"degree": {"of": ["physician"]}}}
    assert search.for_doctor(award, "dentist") and search.for_doctor(k08, "dentist") and not search.for_doctor(job, "dentist") and search.for_doctor(job, "physician")
    assert "career_award" in query.read("dentist research career award").filters["type"] and "research_position" in query.read("dentist jobs").filters["type"]


def test_words_around_a_wish_are_not_searched_for():
    assert query.read("I just finished my PhD in chemistry, what jobs are there in Massachusetts").words in ("", "phd")
    got = query.read("part-time lab assistant for college student")
    assert got.words == "lab assistant" and any("Part-time" in n for n in got.notes)
    assert query.read("women\u2019s health grants").words == query.read("women's health grants").words
    assert search._title_words({"title": "Histotechnician I"}) >= {"histology", "technician"}


def test_md_beside_simulations_is_no_medical_degree():
    got = read("PhD in Chemistry or a related field", "Deep background in molecular dynamics (MD) simulations", "Uses coarse-grained MD")
    assert got.degree[0] == "phd" and not got.takes_md and not got.doctors
    assert read("MD required").doctors == ("physician",)


def test_a_degree_or_years_is_either():
    assert read("Bachelor or Associate degree or with 1+ years experience", title="Technician").degree[2] is False
    assert read("B.S. with 7 years of relevant experience", "Or an equivalent combination of education and experience").degree[2] is False


def posting(title, *lines, type="research_position"):
    r = read(*lines, title=title)
    return {"source": "ashby", "type": type, "title": title, "tags": [{"facet": t.facet, "value": t.value, "strength": t.strength, "quote": t.quote} for t in r.tags],
            "facts": {"degree": {"least": r.degree[0], "quote": r.degree[1], "firm": r.degree[2], "md": r.takes_md, "of": list(r.doctors)} if r.degree[0] else None, "studying": {"levels": list(r.studying[0]), "quote": r.studying[1]} if r.studying else None,
                      "years": {"least": r.years[0], "quote": r.years[1]} if r.years else None, "years_by_degree": r.by_degree, "most_by_degree": r.most_by, "year_lines": list(r.year_lines)}}


def test_a_pharmd_student_is_taken_where_the_posting_says_pharmd():
    me = profile.from_resume("ANA LIU\nEducation\nPharmD, Test University, expected May 2028\nBS Biology, Test College, 2023", today=TODAY)
    o = posting("2027 Clinical Pharmacology Intern (PhD)", "Currently enrolled in university, pursuing a PharmD or PhD in Pharmacokinetics", type="internship")
    assert not [c for c in match.compare(o, me).checks if c.state == "conflict"]


def test_a_dentist_is_not_given_a_pharmacists_years():
    me = profile.from_resume("INES ROCHA, DDS\nEducation\nDDS, Test School of Dentistry, 2015\n- clinical trials", today=TODAY)
    o = posting("Manager, Clinical Development", "Bachelor's degree with 11+ years experience or PharmD/PhD with 1+ years")
    said = [c.words for c in match.compare(o, me).checks if c.kind == "years"]
    assert said and "1 or more years" not in said[0].replace("11 or more", "")


# --- the second re-test, the same day ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["biotech jobs in Boston", "pharma jobs in New Jersey", "entry level biotech jobs", "jobs at pharmaceutical companies"])
def test_biotech_means_the_companies(text):
    got = query.read(text)
    assert got.sector == "biotech" and "biotechnology" not in got.about
    assert not query.read("biotechnology grants").sector and not query.read("funding for a biotech startup").sector


@pytest.mark.parametrize("text,about,words", [
    ("I have a master's in bioinformatics and need visa sponsorship", ("bioinformatics",), ""), ("I have a bachelor's in chemistry looking for lab work in New Jersey", ("chemistry",), ""), ("I have a PhD in physics and want to work in biology", (), "biology"),
    ("PhD student in neuroscience looking for a summer internship", ("neuroscience",), ""), ("nurse looking for clinical trial jobs in Chicago", ("clinical_research",), ""), ("I am a biology major looking for research experience", (), "biology"),
])
def test_what_people_say_of_themselves_is_not_what_they_look_for(text, about, words):
    got = query.read(text, {"Chicago"})
    assert (got.about, got.words) == (about, words)


def test_what_was_said_of_oneself_and_not_used_is_told():
    assert any("is about you" in n for n in query.read("I have a PhD in physics and want to work in biology").notes) and "graduate" in query.read("PhD student in neuroscience looking for a summer internship").filters["career"]


@pytest.mark.parametrize("text,pay", [("remote biostatistics jobs over $120k", 120_000), ("biostatistician jobs above 120k remote", 120_000), ("jobs paying more than $120,000", 120_000), ("lab jobs that pay at least $30 an hour in Boston", 62_400), ("lab jobs $25/hr", 52_000), ("R01 grants", 0), ("internships 2027", 0), ("p53 jobs", 0), ("jobs under $50k", 0), ("10 jobs", 0)])
def test_pay_is_read_as_pay(text, pay):
    got = query.read(text)
    assert got.pay == pay and "over" not in got.words.split() and (pay == 0 or not any(c.isdigit() for c in got.words))


def test_pay_is_compared_over_a_full_year_and_only_in_dollars():
    row = lambda pay, period, money="USD": {"pay_max": pay, "pay_period": period, "pay_currency": money}  # noqa: E731
    assert search.yearly(row(30, "hour")) == 62_400 and search.yearly(row(90_000, "year")) == 90_000 and search.yearly(row(5_266, "month", "CHF")) is None and search.yearly(row(None, "")) is None


def test_a_notice_code_means_funding_and_a_diploma_is_not_called_unused():
    assert "research_position" not in query.read("R01 cancer immunotherapy").filters["type"] and "type" not in query.read("p53 cancer").filters
    assert not query.read("lab jobs for someone with only a high school diploma").notes


# --- the third re-test, the same day: how people really type --------------------------------------------------------------------------


@pytest.mark.parametrize("text,place,state", [("research associate cambridge ma", "Cambridge", "MA"), ("lab jobs in tx", "", "TX"), ("chemist austin tx", "Austin", "TX"), ("jobs in nyc", "New York City", ""), ("new york biology jobs", "New York", ""), ("jobs in or near boston", "Boston", ""), ("tell me about jobs", "", "")])
def test_places_as_people_type_them(text, place, state):
    got = query.read(text, {"Cambridge", "Austin", "Boston"})
    assert got.place == place and got.filters.get("state", ()) == ((state,) if state else ())


def test_new_york_as_postings_write_it():
    rows = {k: {"place": v} for k, v in {"a": "NY office", "b": "New York; Cambridge, MA", "c": "Rochester, New York", "d": "New York, New York; Salt Lake City, Utah", "e": "Florham Park, NJ", "f": "NY (Hybrid)"}.items()}
    ix = SimpleNamespace(rows=rows, stated={})
    assert search.in_place(ix, "New York City") == {"a", "b", "d", "f"} and search.in_place(ix, "New York") == {"a", "b", "c", "d", "f"}


@pytest.mark.parametrize("text,pay", [("jobs over $90000", 90_000), ("jobs over 100,000", 100_000), ("salary above 80000", 80_000), ("grants closing in 2027", 0), ("jobs with 5000 samples", 0)])
def test_pay_without_a_k(text, pay):
    assert query.read(text).pay == pay


@pytest.mark.parametrize("text,takes", [("what jobs can I get with an associate's degree in biotechnology", "associate"), ("masters in public health jobs", "masters"), ("recent grad with a BS in microbiology looking for work in Missouri", "bachelors"), ("I have a PhD in physics", ""), ("phd in chemistry jobs", ""), ("basic research jobs", "")])
def test_the_degree_a_person_has_is_what_they_can_apply_with(text, takes):
    got = query.read(text)
    assert got.takes == takes and not {"masters", "associate", "associate's", "bs"} & set(got.words.split())


def test_a_postdoc_who_wants_industry_is_shown_jobs():
    got = query.read("I'm a postdoc in immunology and want to move to industry")
    assert got.filters["type"] == ("research_position",) and "career" not in got.filters and got.about == ("immunology",)


@pytest.mark.parametrize("text,closing", [("grants closing in january", ("month", 1)), ("internships with deadline in the next month", ("days", 31)), ("fellowships due in 2 weeks", ("days", 14)), ("grants closing soon", ("days", 30)), ("january internships", ("", 0))])
def test_a_closing_date_is_read(text, closing):
    assert query.read(text).closing == closing


def test_a_job_title_is_what_the_job_is_called():
    row = lambda title: {"title": title}  # noqa: E731
    assert search._role("lab tech jobs in austin") == {"technician"} and search._role("lab manager") == {"lab", "manager"} and search._role("research scientist") == {"scientist"}
    assert search.is_called({"technician"}, row("Histotechnician I")) and search.is_called({"lab", "manager"}, row("Laboratory Manager"))
    assert search.is_called({"research", "associate"}, row("Senior Research Associate")) and not search.is_called({"research", "associate"}, row("Associate Director, Research Operations"))


def test_what_was_not_used_is_said():
    assert any("does not know where you are" in n for n in query.read("lab jobs near me").notes) and query.read("lab jobs near me").words == ""
    assert query.read("python jobs biology").words == "biology" and query.read("cancer biology").about == ("cancer",)


# --- the fourth re-test --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text,state,takes", [("MS in chemistry", (), "masters"), ("MA in psychology", (), "masters"), ("jobs in MS", ("MS",), ""), ("Boston, MA", ("MA",), ""), ("CT imaging scientist", (), ""), ("chemist jobs CT", ("CT",), ""), ("MD jobs", (), ""), ("jobs for bachelors in biology", (), "bachelors")])
def test_two_letters_are_a_degree_or_a_state_by_what_stands_around_them(text, state, takes):
    got = query.read(text, {"Boston"})
    assert got.filters.get("state", ()) == state and got.takes == takes


@pytest.mark.parametrize("text,place", [("science jobs in LA", "Los Angeles area"), ("lab work in portland oregon", "Portland, Oregon"), ("chemist st louis", "St. Louis"), ("raleigh durham lab technician", "Research Triangle")])
def test_more_towns_as_people_type_them(text, place):
    got = query.read(text)
    assert got.place == place and "state" not in got.filters


@pytest.mark.parametrize("text,closing", [("grants due before march 1", ("before", 301)), ("NIH deadlines in june 2027", ("month 2027", 6)), ("grants due by april 15 2027", ("before 2027", 415)), ("fellowships closing in may", ("month", 5))])
def test_before_a_date_means_before_it(text, closing):
    assert query.read(text).closing == closing


def test_only_a_slip_is_put_right_and_never_a_name():
    for typed, word in (("protien", "protein"), ("fransisco", "francisco"), ("immunolgy", "immunology"), ("nueroscience", "neuroscience")):
        assert search._slip(typed, word)
    for typed, word in (("moderna", "modern"), ("electrician", "electrical"), ("maize", "maze"), ("electrician", "electric")):
        assert not search._slip(typed, word)


@pytest.mark.parametrize("text", ["postdoc looking for industry jobs", "I'm a postdoc and want to move into industry", "PhD leaving academia, chemistry"])
def test_leaving_academia_is_not_another_postdoc(text):
    got = query.read(text)
    assert "career" not in got.filters and got.filters["type"] == ("research_position",)
    assert "internship" in query.read("second year phd student in chemistry looking for industry internship").filters["type"]


def test_a_phd_that_is_not_required_is_a_limit_and_a_pension_is_no_pay():
    assert query.read("bioinformatics jobs phd not required").no_phd and query.read("jobs with 401k benefits").pay == 0
    assert set(query.read("grants for physician scientists").filters["type"]) >= {"career_award", "grant"} and "grant" in query.read("who funds research on sickle cell disease").filters["type"]
    assert query.read("teacher looking to switch to biotech").words == ""


# --- the fifth re-test ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text,place", [("scientist jobs in the uk", "United Kingdom"), ("jobs in the us", "United States"), ("jobs in la", "Los Angeles area"), ("chemistry jobs usa", "United States"), ("jobs in la jolla", "La Jolla"), ("tell us about jobs", "")])
def test_countries_in_small_letters(text, place):
    assert query.read(text).place == place


def test_a_town_with_no_posting_is_still_the_place():
    got = query.read("jobs in oakland ca")
    assert got.place == "Oakland" and got.filters["state"] == ("CA",) and got.words == ""
    assert query.read("mobile app developer").place == "" and query.read("jobs in mobile al").place == "Mobile"


def test_not_having_a_degree_is_heard():
    assert query.read("i dont have a degree but want to work in a lab").no_degree and query.read("I don't have a PhD, biology jobs").no_phd


def test_the_persons_own_subject_is_kept():
    assert query.read("I have an MS in data science").words == "data science" and "biotechnology" in query.read("I have a BS in biotechnology").about
    assert query.read("funding to start a biotech company").first == "sbir" and query.read("mass spec jobs").about == ("mass_spec",)


def test_the_end_of_a_month_is_all_of_it():
    assert query.read("grants due before the end of march 2027").closing == ("before 2027", 401)
    assert query.read("grants due by the end of december 2026").closing == ("before 2027", 101)
    assert query.read("grants due before march 1").closing[1] == 301


def test_a_gap_year_is_work_for_someone_starting_out():
    got = query.read("gap year research jobs before med school")
    assert got.filters["career"] == ("entry",) and got.words == "" and got.about == ()
