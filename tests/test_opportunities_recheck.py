"""What the independent re-check found (science audit 3, 2026-12-23: R1 to R14). Lines are the postings' own; every person is fictional."""

from __future__ import annotations

import pytest
from opportunity_fixtures import FakeHttp, build, grant

from gambit.opportunities import awards, degrees, match, profile, tagging
from gambit.web import discover_view as view

TODAY = "2026-12-23"


def level(text):
    got = degrees.read(text.splitlines(), TODAY)
    return got.degree, got.student


# --- R1: somebody else's degree -----------------------------------------------------------------------------------------------------

BS = "SAM LEE\nEducation\nBS Biology, Test University, 2022\nExperience\nLab Technician, Test Institute, 2022 - {end}\n{line}\n"


@pytest.mark.parametrize("line", ["Principal Investigator: Mary Roe, Ph.D.", "Advisor: Dr. Tom Hill, PhD", "PI: Tom Hill, PhD", "Reported to Tom Hill, MD, PhD", "Supervisor: Mary Roe, PhD", "Mary Roe, PhD, Professor of Biology", "Worked in the laboratory of Mary Roe, Ph.D.",
                                  "- Assisted Dr. Tom Hill, MD with cell culture"])
@pytest.mark.parametrize("end", ["2024", "present"])
def test_a_supervisors_degree_is_never_the_persons(line, end):
    assert level(BS.format(line=line, end=end)) == ("bachelors", "")
    assert level(BS.format(line=line, end=end).replace("Education\n", "")) == ("bachelors", "")   # without a heading too


@pytest.mark.parametrize("text,want", [
    ("PhD program in Chemistry, Test University, 2018-2020 (withdrew)\nBS in Chemistry, Test University, 2017", ("bachelors", "")), ("M.S. in Biology, Test University, 2019, degree not awarded\nBS in Biology, Test University, 2017", ("bachelors", "")),
    ("Maria Lopez, PhD\nmaria@example.test\nEDUCATION\nPh.D. in Immunology, Test University, 2018", ("phd", "")), ("Tom Reed, MD, MPH\nPhysician\nEDUCATION\nMD, Test School of Medicine, 2010", ("md", "")),
    ("PhD candidate in Neuroscience, Example University (advisor: Dr. A. Test, PhD), 2023-present\nB.A. in Psychology, 2022", ("bachelors", "graduate")),
])
def test_a_degree_left_unfinished_does_not_count_and_the_persons_own_header_does(text, want):
    assert level(text) == want


def subjects(text):
    return [(h.degree, h.subject) for h in degrees.read(text.splitlines(), TODAY).held]


def test_a_heading_is_never_a_subject_and_the_line_that_has_one_wins():   # R2
    assert subjects("Maria Lopez, PhD\nmaria@example.test\nEDUCATION\nPh.D. in Immunology, Test University, 2018\nB.S. in Biology, Test University, 2012") == [("phd", "Immunology"), ("bachelors", "Biology")]
    assert subjects("Maria Lopez, PhD\nEDUCATION") == [("phd", "")] and subjects("Ann Poe, PhD Candidate\nEducation\nPhD, Physics, Test University, expected 2028")[0] == ("phd", "Physics")


# --- R3: Master's and PhD students ----------------------------------------------------------------------------------------------------

def post(title, *lines, strength="required", **kw):
    got = tagging.read_posting(title, [(x, strength) for x in lines], **kw)
    o = {"source": "smartrecruiters", "type": tagging.job_type(title), "title": title, "tags": [{"facet": t.facet, "value": t.value, "strength": t.strength, "quote": t.quote} for t in got.tags],
         "facts": {"degree": {"least": got.degree[0], "quote": got.degree[1], "firm": got.degree[2], "md": got.takes_md, "of": list(got.doctors)} if got.degree[0] else None, "studying": {"levels": list(got.studying[0]), "quote": got.studying[1]} if got.studying else None,
                   "years": {"least": got.years[0], "quote": got.years[1]} if got.years else None, "years_by_degree": got.by_degree, "limits": [], "shut_out": None}}
    return got, o


def me(text, **kw):
    return profile.from_resume(text + "\n- Python and PCR", today=TODAY).edited(**kw)


MASTERS, DOCTOR, YOUNG = "M.S. student in Statistics, Test University, expected 2027\nB.S. in Biology, 2024", "PhD candidate in Biology, Test University, expected 2028\nB.S. in Biology, 2023", "B.S. in Biology, Test University, expected May 2028"


@pytest.mark.parametrize("title,line,open_to", [
    ("2027 Epidemiology Intern (PhD)", "Currently enrolled in university, pursuing a PhD in Epidemiology or other related field", {"phd"}), ("2027 PDS&T Cell Line Development Co-Op", "Currently enrolled in a university, pursuing a Master’s degree in Cell/Molecular Biology or a related field", {"masters"}),
    ("Research Associate Intern", "Currently enrolled in a Master's program or an undergraduate program in biology or a related field", {"masters", "bachelors"}), ("Research Intern", "Pursuing a Bachelor's, Master's or PhD in biology", {"bachelors", "masters", "phd"}),
])
def test_an_internship_is_open_to_the_students_it_names_and_to_no_others(title, line, open_to):
    got, o = post(title, line)
    assert set(got.studying[0]) == open_to and got.degree[0] == "none"
    for who, kind in ((MASTERS, "masters"), (DOCTOR, "phd"), (YOUNG, "bachelors")):
        said = [c for c in match.compare(o, me(who)).checks if c.kind == "level"]
        assert [c.state for c in said] == ["ok" if kind in open_to else "conflict"], (who, said)
    assert "Bachelor's degree" not in view.studying_words(o["facts"]) and view.studying_words(o["facts"]).startswith("A current")


def test_a_graduate_student_whose_kind_we_do_not_know_is_asked_not_told():
    _, o = post("2027 Epidemiology Intern (PhD)", "Currently enrolled in university, pursuing a PhD in Epidemiology")
    said = next(c for c in match.compare(o, profile.Profile(skills={"python": "x"}).edited(degree="bachelors", student="graduate")).checks if c.kind == "level")
    assert said.state == "unknown" and "PhD student" in said.words


# --- R4 and R5: which day a notice's last day is ---------------------------------------------------------------------------------------

def notice(tmp_path, title, close, number, agency="HHS-NIH11", name="National Institutes of Health", opened="02/11/2025", **kw):
    http = FakeHttp()
    row, whole = grant(1, title, "<p>Research.</p>", close=close, **kw)
    row |= {"agencyCode": agency, "number": number, "openDate": opened}
    whole["agencyDetails"] = {"agencyName": name}
    http.grants = [(row, whole)]
    return build(tmp_path / "o.db", http, sources="grants_gov")[0].all()[0]


def test_nsf_gives_the_next_due_date_not_the_end(tmp_path):
    from gambit.opportunities import prepare
    o = notice(tmp_path, "Faculty Early Career Development Program (CAREER)", "01/15/2027", "22-586", "NSF", "U.S. National Science Foundation", responseDateDesc="<p>January 15, Annually Thereafter</p>")
    assert view.closes(o, TODAY) == ("Next due date Jan 15, 2027, in 23 days. NSF programs often repeat", False)
    assert o["facts"]["dates_said"] == "January 15, Annually Thereafter" and "only the last one" not in " ".join(s["words"] for s in prepare.checklist(o, profile.Profile()))


def test_an_nih_notice_with_no_usual_date_left_says_so(tmp_path):
    over = notice(tmp_path, "Modular R01s in Cancer Control (R01 Clinical Trial Optional)", "01/07/2027", "PAR-25-069")
    assert view.closes(over, TODAY) == ("Its usual due dates have passed. Notice ends Jan 7, 2027", True)
    left = notice(tmp_path / "b", "Modular R01s in Cancer Control (R01 Clinical Trial Optional)", "05/08/2028", "PAR-26-069")
    assert view.closes(left, TODAY)[0] == "Notice ends May 8, 2028, several due dates a year"


# --- R6 and R7: years and degrees ------------------------------------------------------------------------------------------------------

def read(*lines, title="Scientist"):
    return tagging.read_posting(title, [(x, "required") for x in lines])


@pytest.mark.parametrize("lines,each,least", [
    (("Bachelor's degree in biology, chemistry, or equivalent directly-related experience (two years of directly related industry experience is equivalent to one full-time year of college in related major)", "1-2 years of previous laboratory experience"), {}, 1),
    (("BS or BA in chemistry or related field.", "3 years of laboratory experience may substitute for degree"), {}, None), (("PhD, or 5+ years of equivalent industry experience in computational biology.",), {}, None),
    (("Bachelor’s Degree in Statistics required;", "8+ years of experience in data science (or 6+ years with a PhD), with a track record"), {"phd": 6}, 8), (("Bachelors in Statistics or Mathematics", "10+ years of relevant experience. (or 8+ with a Masters)"), {"masters": 8}, 10),
    (("PhD (or MD/PhD) in statistics, with 10+ years of experience and strong publication record", "5+ years’ experience managing a team of PhD-level scientists"), {"phd": 10, "md": 10}, 10),
    (("Without bachelor’s degree four years are required", "With bachelor’s degree no experience is required"), {"bachelors": 0}, None), (("PhD degree from an accredited food science program", "Non-PhD candidates would have a minimum of 2 years practical experience in product development"), {}, None),
    (("Ph.D. in immunology, cell biology, or a related field or BS/MS with 6+ years of relevant industry experience",), {"bachelors": 6, "masters": 6}, 6), (("PhD in a relevant science field with strong independent ideation or BS/MS with extensive industry experience (> 5 years).",), {"bachelors": 5, "masters": 5}, 5),
    (("Bachelor’s degree in Physics, or a related technical discipline, or equivalent experience.", "Minimum 2 years of direct process engineering experience in high-complexity environments, or an advanced degree (MS/PhD) supported by extensive fabrication research."), {}, 2),
    (("You explicitly wish to use this experience to gain entry into a PhD program and can commit to a minimum of two years to build a portfolio.", "BS degree with 2+ years of relevant experience, or MS degree with 0–2+ years of relevant experience"), {"bachelors": 2, "masters": 0}, 2),
    (("Bachelor's or Master's degree in Chemistry with at least 2 years of GMP laboratory experience, or a minimum of 5 years of hands-on LCMS experience.",), {"bachelors": 2, "masters": 2}, 2),
    (("Ph.D. in cell biology, biochemistry or a related field or equivalent industry experience (5+ years for Scientist;", "8+ years for Senior Scientist)"), {}, None), (("A completed PhD, or a PhD expected within one year, in machine learning. Research experience.",), {}, None),
    (("The Postdoctoral Fellowship is a fixed-term educational assignment (three years with a potential fourth year extension) for research experience.",), {}, None),
    (("PhD;", "MS;", "BS in Cancer Biology or related field with 8+ years (PhD);", "14+ years (MS); or 16+ years (BS)"), {"phd": 8, "masters": 14, "bachelors": 16}, 16), (("Master's degree in Biostatistics", "At least 8 years of relevant industry experience, preferably within molecular diagnostics.", "Minimum of 4 years practical experience with R"), {}, 8),
    (("Typically requires a minimum of 3 years of relevant experience for a Senior MSL", "Typically requires a minimum of 0-2 years of relevant experience for an MSL"), {}, None), (("Bachelor of Science (Chemistry preferred) with 0–2 years of experience, or", "2+ years of experience in a manufacturing or laboratory environment."), {"bachelors": 0}, None),
])
def test_a_number_of_years_goes_only_where_the_line_puts_it(lines, each, least):
    got = read(*lines)
    assert (got.by_degree, got.years and got.years[0]) == (each, least)


@pytest.mark.parametrize("lines,want", [
    (("PhD in a relevant area; at least 4 years of work experience.", "Experience with structural data (X-ray, EM, NMR, HDX-MS)."), "phd"), (("Tools such as MZmine, OpenMS, MS-DIAL, Skyline, or SIRIUS;",), ""),
    (("Bachelor’s Degree in Computer Science or a related field plus 7 years of relevant experience;", "Master's Degree plus 6 years of experience;"), "bachelors"), (("Requires a high school education.", "Associates Degree in a Science (strongly preferred)"), "school"),
    (("Bachelor’s degree in Biological Sciences or a related field (preferred).",), ""), (("PhD in computational biology, or a degree in computer science, applied mathematics or statistics that was focused on biology.",), "bachelors"),
    (("Advanced healthcare or scientific degree preferred (Ph.D., Pharm.D., M.D., D.N.P.), with a minimum of a Master's degree required.",), "masters"), (("Bachelor’s degree in a science-related field - Microbiology majors preferred",), "bachelors"),
    (("Bachelors in Data Science, Statistics, Life Sciences, or a related discipline required, advanced degree preferred.",), "bachelors"), (("3+ years of work experience in a research laboratory, preferably with mammalian cell culture AND a Bachelor’s Degree or higher in Biology.",), "bachelors"),
    (("BS in Chemistry or Biochemistry with a minimum of 2 years of experience working in a laboratory environment, QC laboratory preferred.",), "bachelors"), (("MD / DO with 2+ years of residency and Master Public Health is preferred in addition to MD / DO but not required",), "md"),
    (("M.D. or equivalent degree, preferably M.D.-PhD",), "md"), (("PhD in biology, chemistry or a related field preferred",), ""), (("A minimum of an Associate of Science degree in Chemistry or equivalent experience",), "associate"), (("AA in Chemistry or Biology",), "associate"),
    (("Advanced degree required (i.e., Pharm D, MD/DO, PhD, APP (i.e.: Physician Associate or Nurse Practitioner) in a relevant scientific discipline.",), "masters"), (("You are a skilled experimental biologist with a PhD in molecular biology and 10+ years of industry experience.",), "phd"),
])
def test_the_degree_is_the_one_the_line_asks_for(lines, want):
    assert read(*lines).degree[0] == want


def test_a_heading_with_a_requirement_and_or_between_lines_are_read():
    rows = tagging.lines("<h3>Requirements</h3><p><b>Bachelor's degree and minimum of 4 years relevant industry experience, OR:</b></p><p>Master's degree and minimum 2 years of relevant industry experience</p>", heads=True)
    got = tagging.read_posting("Technician", rows)
    assert got.degree[0] == "bachelors" and got.by_degree == {"bachelors": 4, "masters": 2}
    rows = tagging.lines("<h3>Requirements</h3><p>High School Diploma or Associate's Degree with 2+ years of manufacturing experience</p><p>OR</p><p>Bachelor's Degree in a scientific or technical field.</p>", heads=True)
    assert tagging.read_posting("Technician", rows).degree[0] == "school"


# --- R8: three doctors -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line,who,state", [
    ("MD / DO degree required", "Doctor of Pharmacy, Test University, 2015", "conflict"), ("MD / DO degree required", "Doctor of Medicine, Test University, 2015", "ok"), ("Doctor of Veterinary Medicine required", "Doctor of Medicine, Test University, 2015", "conflict"),
    ("Doctor of Veterinary Medicine required", "DVM, Test University, 2015", "ok"), ("MD, PharmD or DVM required", "PharmD, Test University, 2015", "ok"), ("Medical degree required", "Doctor of Pharmacy, Test University, 2015", "conflict"), ("PhD or PharmD required", "Doctor of Pharmacy, Test University, 2015", "ok"),
    ("PhD or MD required", "Doctor of Pharmacy, Test University, 2015", "unknown"),
])
def test_a_physician_a_pharmacist_and_a_vet_are_not_the_same(line, who, state):
    _, o = post("Medical Director", line)
    said = next(c for c in match.compare(o, me(who)).checks if c.kind == "degree")
    assert said.state == state, said


# --- R9 to R14 -------------------------------------------------------------------------------------------------------------------------

def test_a_phd_in_a_clinical_field_is_not_turned_away_from_a_clinical_award():
    words, _, enough, _ = awards.NEEDS["clinical"]
    assert "clinical field" in words and "alone does not count" not in words and enough == ("md",)
    assert awards.find("NIDCD Research Dissertation Fellowship for Au.D. Audiologists (F32)", "", "National Institutes of Health").needs == "profession"


@pytest.mark.parametrize("title,kind", [("Technical Studentship - Material & Surface Science 2027-2", "science"), ("Associate Director, Computational Biology - Business Development", "science"), ("Sr. Director, Translational Science", "science"), ("Study Director, Preclinical", "science"),
                                        ("In Vivo Technician", "science"), ("Director, Clinical Imaging", "science"), ("Cloud Economics Engineer", "technical"), ("Senior Product Designer", "")])
def test_science_posts_are_kept_whatever_team_they_sit_in(title, kind):
    assert tagging.role_kind(title) == kind


def fields(*lines, title="Scientist"):
    return {t.value for t in read(*lines, title=title).tags if t.facet == "discipline"}


def test_a_list_of_industries_or_a_licence_is_not_a_field():
    assert "biomedical_engineering" not in fields("Experience in pharmaceutical, biotechnology, food, medical device, or related regulated industries.", "Work in a pharmaceutical, medical device or cosmetics company.")
    assert "genetics" not in fields("California Clinical Genetic Molecular Biologist Scientist license or genetics certification required.", "Current genetics license.") and "genetics" in fields("Study genetics of plants.", "Genetics models.")


def test_a_related_discipline_means_one_near_the_subjects_named():
    engineer, chemist = me("B.S. in Mechanical Engineering, Test University, 2020"), me("B.S. in Chemistry, Test University, 2020")
    _, o = post("Analyst", "Bachelor's degree in biology, biochemistry, microbiology or a related scientific discipline")
    said = lambda who: next(c for c in match.compare(o, who).checks if c.kind == "degree").state  # noqa: E731
    assert said(engineer) != "ok" and said(chemist) in ("ok", "unknown")
    _, plain = post("Analyst", "Bachelor's degree in a scientific discipline")
    assert next(c for c in match.compare(plain, engineer).checks if c.kind == "degree").state == "ok"


def test_small_facts_from_the_recheck():
    assert tagging.read_posting("Scientist", [("Work Authorization/Security Clearance Requirements:", "head"), ("Authorization to work in the United States", "")]).limits == [("permission", "Authorization to work in the United States")]
    assert tagging.closing_in([("January 3 at 11:59 PM PST — Application Deadline", "head")], TODAY) == ("2027-01-03", "January 3 at 11:59 PM PST — Application Deadline")
    assert not [t for t in read("B.S. with 8+ years of in vivo research", title="Associate Scientist, In Vivo Pharmacology").tags if t.facet == "career"] and [t.value for t in read("B.S. required", title="Associate Scientist").tags if t.facet == "career"] == ["entry"]
    assert tagging.pay_in([("Minimum: CAD $44,800 / yearly", ""), ("Maximum: CAD $56,000 / yearly", "")])[:4] == (44800, 56000, "CAD", "year")
    many = [("Research Intern, Undergrad: $94,320 (Annually)", ""), ("Research Intern, PhD: $140,000 (Annually)", "")]
    assert tagging.pay_in(many)[:4] == (94320, 140000, "USD", "year")
    assert match.degree_word({"least": "school", "quote": "High school diploma or equivalent", "firm": True}) == "high school diploma or equivalent"


def test_an_employers_form_setting_is_said_as_it_is_and_never_quoted():   # design re-check, U4
    _, o = post("Scientist I", "Bachelor's degree in biology")
    o["tags"].append({"facet": "career", "value": "experienced", "strength": "stated", "quote": "Level set by the employer on the posting"})
    said = next(c for c in match.compare(o, me(YOUNG)).checks if c.kind == "seniority")
    assert said.words == "Mid to senior level, and you are studying now." and said.quote == "" and said.short == "mid to senior level"


def test_nasas_standard_paragraph_is_not_a_field():
    text = "This synopsis is for NASA's Research Opportunities in Space and Earth Science. NASA released its announcement for Earth Science, Heliophysics, Planetary Science, Astrophysics."
    assert "earth_science" not in tagging.term_hits([(text, ""), (text, "")], blank=tagging.INSTITUTES)
