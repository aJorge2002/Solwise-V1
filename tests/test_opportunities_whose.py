"""Whose a degree is, and what is asked instead of guessed (final check, 2026-12-23: F1 to F4). Every person is fictional."""

from __future__ import annotations

import pytest

from gambit.opportunities import degrees, match, profile, tagging

TODAY = "2026-12-23"
BS = "SAM LEE\nsam@example.test\nEDUCATION\nBS Biology, Test University, 2022\nEXPERIENCE\nLab Technician, Test Lab, 2022-2024\n"


def got(text):
    r = degrees.read(text.splitlines(), TODAY)
    return r.degree, r.student, r.sure


@pytest.mark.parametrize("line", [
    "Lab Technician, Roe Lab (Mary Roe, PhD), 2022-2024", "Lab Technician — Dr. Mary Roe, PhD — 2022-2024", "Mary Roe, PhD (PI)", "Dr. J. A. van der Berg, PhD", "Thesis: Kinases in Yeast (Mary Roe, PhD), 2022", "Applied to PhD programs in Genetics, 2024",
    "Completed PhD-level coursework in statistics, 2023", "Master's coursework in Biochemistry, 2023", "Research Assistant to Mary Roe, MD, PhD, 2021-present", "Roe M, PhD; Lee S. Kinases. J Test Biol 2023", "Committee: Tom Hill, PhD; Mary Roe, MD", "Honors thesis with Tom Hill, Ph.D., 2022",
    "Tom Hill, PhD, Associate Professor, tom@example.test", "Works daily with PhD scientists", "Trained by Mary Roe, DVM, 2023",
])
@pytest.mark.parametrize("layout", ["inside", "outside", "plain"])
def test_a_technician_stays_a_bachelor_whoever_else_is_named(line, layout):
    text = BS.replace("EXPERIENCE\n", f"{line}\nEXPERIENCE\n") if layout == "inside" else BS + line + "\n" if layout == "outside" else BS.replace("EDUCATION\n", "").replace("EXPERIENCE\n", "") + line + "\n"
    assert got(text) == ("bachelors", "", True)


@pytest.mark.parametrize("text,want", [
    ("ANA DIAZ\nEducation\nPhD, Neuroscience, Test University, 2019\nBA Psychology, Test College, 2012", "phd"), ("ANA DIAZ\nTest University, PhD in Physics, 2015", "phd"), ("ANA DIAZ\n2015-2020 PhD Chemistry, Test University", "phd"), ("ANA DIAZ\nEducation\nChemistry, PhD, Test University, 2020", "phd"),
    ("ANA DIAZ\nI hold a PhD in Immunology from Test University (2018).", "phd"), ("ANA DIAZ, DDS\nEducation\nDDS, Test School of Dentistry, 2014", "md"), ("ANA DIAZ\nEducation\nDMD, Test University, 2016", "md"), ("ANA DIAZ, DO\nEducation\nDO, Test College of Osteopathic Medicine, 2012", "md"),
    ("ANA DIAZ\nEducation\nPsyD in Clinical Psychology, Test University, 2017", "md"), ("ANA DIAZ\nEducation\nDr. rer. nat., Chemistry, University of Test, 2011", "phd"), ("ANA DIAZ\nEducation\nM.Tech in Biotechnology, Test Institute, 2018", "masters"), ("ANA DIAZ\nEducation\nSc.B. in Biology, Test University, 2020", "bachelors"),
    ("ANA DIAZ\nEducation\nDoctorate in Microbiology, Test University, 2016", "phd"), ("ANA DIAZ\nEducation\nTest University | PhD | Genetics | 2017", "phd"), ("ANA DIAZ\nCREDENTIALS\nPhD, Test University, 2010\nBS, Test University, 2004", "phd"), ("ANA DIAZ, PhD\nana@example.test\nScientist, Test Bio, 2020-present", "phd"),
])
def test_the_persons_own_degree_is_read_in_every_layout(text, want):
    assert got(text) == (want, "", True)


@pytest.mark.parametrize("text", ["Ian Moss, PhD\nEDUCATION\nBS Chemistry, Test University, 2009", "IAN MOSS\nEducation\nDiplom-Biologe, Universität Test, 2008", "IAN MOSS\nEducation\nMagister en Química, Universidad Test, 2010"])
def test_when_it_is_not_clear_the_person_is_asked(text):
    assert got(text) == ("", "", False)


def test_a_licence_line_is_never_the_subject():
    held = degrees.read(["EVA RUIZ, PharmD", "Licensed Pharmacist, California", "Education", "PharmD, Test University, 2015"], TODAY).held
    assert [(h.degree, h.subject, h.kind) for h in held] == [("md", "", "pharmacist")]


def test_an_md_phd_is_an_md_for_a_physicians_job_and_a_phd_for_a_scientists():
    who = profile.from_resume("LEO KANT, MD, PhD\nEducation\nMD, Test School of Medicine, 2010\nPhD in Immunology, Test University, 2008\n- Python", today=TODAY)
    for line in ("MD or DO required", "PhD in immunology required", "Medical degree required"):
        r = tagging.read_posting("Director", [(line, "required")])
        o = {"source": "ashby", "type": "research_position", "title": "Director", "tags": [{"facet": t.facet, "value": t.value, "strength": t.strength, "quote": t.quote} for t in r.tags], "facts": {"degree": {"least": r.degree[0], "quote": r.degree[1], "firm": r.degree[2], "md": r.takes_md, "of": list(r.doctors)}, "years": None}}
        said = next(c for c in match.compare(o, who).checks if c.kind == "degree")
        assert said.state == "ok", said


# --- F5 to F11 -------------------------------------------------------------------------------------------------------------------------

def read(*lines, title="Scientist"):
    return tagging.read_posting(title, [(x, "required") for x in lines])


def test_experience_that_may_replace_the_degree_makes_it_no_bar():
    assert read("BS or BA in chemistry or related field.", "3 years of laboratory experience may substitute for degree").degree[2] is False


def test_an_upper_limit_on_years_is_kept():
    got = read("a Master's degree with 2 to 6 years of post-graduation professional experience;", "or a PhD with no more than 3 years of post-graduation professional experience.")
    assert got.most_by == {"phd": 3, "masters": 6} and got.by_degree["masters"] == 2
    assert read("By the application deadline, you have a maximum of two years of professional experience since graduation in Physics and your highest qualification is a Bachelor's degree.").at_most[0] == 2
    assert tagging.lines("<p>Ph. D. in Chemistry with 8+ years of experience</p>")[0][0].startswith("Ph. D. in Chemistry with 8+")


def test_food_allergens_and_public_health_need_are_no_field():
    kinds = lambda *x: {t.value for t in read(*x).tags if t.facet == "discipline"}  # noqa: E731
    assert "immunology" not in kinds("Exposure to potential food allergens.", "Handles food allergens daily.") and "epidemiology" not in kinds("Addresses a public health need.", "Of public health importance.")


@pytest.mark.parametrize("line,want", [("Bachelor's degree or equivalent education", " or equivalent education"), ("Bachelor's degree or equivalent", " or equivalent"), ("Bachelor's degree or equivalent work experience", " or equivalent experience")])
def test_equivalent_is_said_as_the_posting_says_it(line, want):
    assert match._equivalent(line) == want


def test_sentences_people_type():
    from gambit.opportunities import query
    assert query.read("pharmacist jobs in industry").doctor == "pharmacist" and query.read("jobs for veterinarians").doctor == "veterinarian"
    assert "High school" in query.read("high school student summer research").notes[0]


def test_a_lab_technician_is_no_fixed_title_and_a_research_coordinator_is():
    from gambit.opportunities import search
    assert search._role("entry level lab technician") == {"technician"} and search._role("clinical research coordinator Boston") == {"clinical", "research", "coordinator"}


def test_sbir_is_a_kind_of_funding_and_never_one_programs_name():
    from types import SimpleNamespace

    from gambit.opportunities import search
    ix = SimpleNamespace(rows={"a": {"title": "Small Business Innovation Research (SBIR) program, Phase I"}, "b": {"title": "Faculty Early Career Development Program (CAREER)"}})
    status = {"a": "open", "b": "open"}
    assert search.titled(ix, "SBIR for a diagnostic test company", status) == set() and search.titled(ix, "NSF CAREER award", status) == {"b"}


def test_not_meant_for_phds_is_said_and_is_never_what_the_job_asks_for():
    for line in ("PhDs are not encouraged to apply.", "This role is structured for BS to MS level only and is not aligned with PhD-level graduate level."):
        assert read(line).shut_out[0] == ("phd",)
    got = read("BS degree in Chemistry.", "The Analyst role is for early career professionals only and is not aligned with PhD level candidates.")
    assert got.degree[0] == "bachelors" and got.shut_out


def test_a_degree_that_is_only_preferred_is_kept_as_that():
    got = tagging.read_posting("Staff Scientist", [("Ph.D. in Genetics or a related field", "preferred")])
    assert not got.degree[0] and got.degree_wish == ("phd", "Ph.D. in Genetics or a related field")


def test_bench_jobs_are_in_and_supply_jobs_are_out():
    assert tagging.role_kind("Applications Lab Associate II", "Sales, Marketing & Customer Support")
    job = tagging.read_posting("Supplier Quality Engineer", [("B.S. in Materials Science", "required"), ("Comfortable with mechanical engineering", "required")])
    assert not tagging.about_science(job, "Supplier Quality Engineer – Plastics")
    vivo = tagging.read_posting("R&D Technician II", [("Technical procedures (in vivo) in mice", "")])
    assert tagging.about_science(vivo, "R&D Technician II")


def test_a_new_direction_starts_with_a_skill_you_have_and_never_by_directing_it():
    who = profile.from_resume("TOM TEST\nM.S., Statistics, Test University, 2013\n- R\n- SAS", today=TODAY).edited(goals=["epidemiology"])
    tag = lambda facet, value: {"facet": facet, "value": value, "strength": "required", "quote": value}  # noqa: E731

    def ahead(title, *skills):
        o = {"source": "ashby", "type": "research_position", "title": title, "tags": [tag("discipline", "epidemiology"), *(tag("skill", s) for s in skills)], "facts": {"degree": None, "years": None}}
        return match.compare(o, who).next
    assert ahead("Epidemiologist", "r") > ahead("Director, Epidemiology", "r") and ahead("Epidemiologist", "r") > ahead("Epidemiologist", "pcr")
