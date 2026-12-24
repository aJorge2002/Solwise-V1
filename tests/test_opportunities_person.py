"""What Solwise says about the person must be true (science audit 2: N4, N7). Every person here is fictional."""

from __future__ import annotations

import pytest

from gambit.opportunities import degrees, match, profile, tagging

TODAY = "2026-12-23"


def held(text):
    return [(h.degree, h.subject, h.done) for h in degrees.read(text.splitlines(), TODAY).held]


@pytest.mark.parametrize("text,want", [
    ("B.S. Biology, Example University, 2021", [("bachelors", "Biology", True)]), ("B.S. Biology, College of Arts and Sciences, Example University, 2021", [("bachelors", "Biology", True)]),
    ("Doctor of Medicine, Test School of Medicine, 2013", [("md", "", True)]), ("Bachelor of Arts, College of Arts and Sciences, Example University, 2019", [("bachelors", "", True)]),
    ("Ph.D. candidate in Neuroscience, Example University, expected 2028\nB.A. in Psychology, Example College, 2022", [("phd", "Neuroscience", False), ("bachelors", "Psychology", True)]),
    ("M.S. in Statistics, Test University, 2021\nB.S. in Mathematics, Test University, 2019", [("masters", "Statistics", True), ("bachelors", "Mathematics", True)]),
    ("Example Institute of Technology\nBS, Computer Science, 2020", [("bachelors", "Computer Science", True)]), ("Master of Public Health, Test University, 2017", [("masters", "Public Health", True)]),
    ("MBA, Test School of Business, 2020", [("masters", "Business Administration", True)]), ("BSc (Hons) Biochemistry, University of Test, 2015–2018", [("bachelors", "Biochemistry", True)]),
    ("B.S. in Biology, minor in Chemistry, Test University, 2020", [("bachelors", "Biology", True)]), ("Bachelor of Science in Molecular and Cell Biology | Test University | 2019", [("bachelors", "Molecular and Cell Biology", True)]),
    ("PhD Student in Chemistry, Test University, 2023-present", [("phd", "Chemistry", False)]), ("Ph.D. candidate, Molecular Biology, Test Institute (expected 2028)", [("phd", "Molecular Biology", False)]),
    ("B.S., Example University, Fresno, CA, 2021", [("bachelors", "", True)]), ("B.S. magna cum laude, Example University, 2021", [("bachelors", "", True)]), ("Bachelor of Arts, Economics\nMay 2020", [("bachelors", "Economics", True)]),
    ("Bachelor of Science\nMajor: Chemical Engineering\nExample State University, 2018", [("bachelors", "Chemical Engineering", True)]), ("Ph.D., Example University Department of Physics, 2015", [("phd", "", True)]),
    ("B.S. with Honors in Physics, Example University, 2017", [("bachelors", "Physics", True)]), ("Associate of Applied Science\nBiotechnology\nTest Community College\nMay 2020", [("associate", "Biotechnology", True)]), ("LUCIA MARTEN, MD\nNeurologist\nDoctor of Medicine, Test School of Medicine, 2013", [("md", "", True)]),
    ("Associate of Science in Biotechnology, Test Community College, 2020", [("associate", "Biotechnology", True)]),
])
def test_each_degree_keeps_its_own_subject_and_a_school_is_never_one(text, want):
    assert held(text) == want


def me(text):
    return profile.from_resume(text + "\n- Python and PCR", today=TODAY)


def job(line, title="Scientist"):
    got = tagging.read_posting(title, [(line, "required")])
    return {"source": "greenhouse", "type": "research_position", "title": title, "tags": [{"facet": t.facet, "value": t.value, "strength": t.strength, "quote": t.quote} for t in got.tags],
            "facts": {"degree": {"least": got.degree[0], "quote": got.degree[1], "firm": got.degree[2], "md": got.takes_md}, "years": None}}


def degree(line, text):
    return next(c for c in match.compare(job(line), me(text)).checks if c.kind == "degree")


def test_the_page_never_says_a_degree_is_in_a_school_or_in_another_degrees_subject():
    school = degree("Bachelor's degree required", "B.S. Biology, Example University, 2021")
    assert "Biology" in school.words and "University" not in school.words
    two = degree("Bachelor's degree required", "Ph.D. candidate in Neuroscience, Example University, expected 2028\nB.A. in Psychology, Example College, 2022")
    assert "a Bachelor's degree in Psychology" in two.words and "Bachelor's degree in Neuroscience" not in two.words
    doctor = degree("Medical degree required", "Doctor of Medicine, Test School of Medicine, 2013")
    assert doctor.state == "ok" and "School" not in doctor.words


@pytest.mark.parametrize("line,text,state", [
    ("Bachelor's degree in biology, chemistry, or other related degree concentration", "B.S. Biology, Example University, 2021", "ok"),
    ("BS in Biology, Chemistry, Biochemistry or a related field", "B.S. in Biology, Example University, 2021", "ok"), ("Advanced degree in Statistics or related field", "Ph.D. in Statistics, Example University, 2019", "ok"),
    ("BS in Molecular Biology or Genetics", "B.S. in Biology, Example University, 2021", "unknown"),          # close, not the same
    ("BS in biology", "B.S. in Molecular Biology, Example University, 2021", "ok"), ("Bachelor's degree in Engineering", "B.S. in Electrical Engineering, Example University, 2021", "ok"),
    ("BS in Life Sciences", "B.S. in Microbiology, Example University, 2021", "ok"), ("Bachelor's degree in a scientific discipline", "B.S. in Chemistry, Example University, 2021", "ok"),
    ("Bachelor's degree in food science or microbiology", "B.S. in Food Science, Example University, 2021", "ok"), ("BS in Electrical Engineering", "B.S. in Biology, Example University, 2021", "gap"),
    ("BS in neuroscience or psychology", "Ph.D. candidate in Neuroscience, Example University, expected 2028\nB.A. in History, Example College, 2022", "ok"),   # what they study now counts
    ("MS or BS in mathematics", "M.S. in Statistics, Test University, 2021\nB.S. in Mathematics, Test University, 2019", "ok"), ("BS in Horticulture, Botany or a related field", "B.S. in Botany, Example University, 2021", "ok"),
    ("Bachelor's degree in a scientific discipline", "B.A. in History, Example University, 2021", "gap"),
])
def test_the_subject_is_compared_in_the_persons_own_word_first(line, text, state):
    assert degree(line, text).state == state, degree(line, text)


def test_the_list_of_subjects_has_the_plain_ones_too():
    keys = lambda line: {t.value for t in tagging.read_posting("Scientist", [(line, "required")]).tags if t.facet == "studies"}  # noqa: E731
    assert keys("Bachelor's degree in biology, chemistry, or related") == {"biology", "chemistry"} and keys("BS in molecular biology") == {"molecular_biology"}
    assert {"plain_statistics"} <= keys("Advanced degree in Statistics") and "engineering" in keys("BS in computer science, physics or engineering") and "engineering" not in keys("BS in chemical engineering")


def test_a_person_can_say_what_their_degree_is_in():
    who = me("B.S., Example University, 2021").edited(subject="Plant Pathology")
    assert who.subject == "Plant Pathology" and who.held[0].subject == "Plant Pathology" and who.held[0].degree == "bachelors"
    typed = profile.Profile(skills={"python": "x"}).edited(degree="masters", subject="Statistics")
    assert (typed.held[0].degree, typed.held[0].subject) == ("masters", "Statistics")
    both = me("Ph.D. candidate in Neuroscience, Example University, expected 2028\nB.A. in Psychology, Example College, 2022").edited(study="Computational Neuroscience")
    assert [h.subject for h in both.held] == ["Computational Neuroscience", "Psychology"]


def test_a_wish_is_not_a_field_the_person_has():
    who = profile.from_resume("M.S. in Statistics, Test University, 2013\n- Models in R\nInterests: moving into biostatistics and public health", today=TODAY)
    assert "epidemiology" not in who.fields and "r" in who.skills


# --- order: field, then level, then skills ------------------------------------------------------------------------------------------

def posting(title, *lines, kind="research_position", **facts):
    got = tagging.read_posting(title, [(x, "required") for x in lines], student_role=kind == "internship")
    return {"source": "greenhouse", "type": kind, "title": title, "tags": [{"facet": t.facet, "value": t.value, "strength": t.strength, "quote": t.quote} for t in got.tags],
            "facts": {"degree": {"least": got.degree[0], "quote": got.degree[1], "firm": got.degree[2], "md": got.takes_md} if got.degree[0] else None, "years": {"least": got.years[0], "quote": got.years[1]} if got.years else None, "years_by_degree": got.by_degree, **facts}}


def award(key, needs, careers, submits="sponsor", **facts):
    return {"source": "grants_gov", "type": "fellowship", "title": key, "tags": [{"facet": "career", "value": c, "strength": "stated", "quote": key} for c in careers],
            "facts": {"award": {"key": key, "submits": submits, "words": "It is for some.", "short": "With a sponsor", "citizen": "", "needs": needs, "careers": careers, "link": ""}, "any_field": True, **facts}}


def test_an_internship_in_the_persons_field_comes_before_one_that_only_shares_a_tool():
    who = me("B.S. in Biology, Example University, expected May 2028")
    bio, chips = posting("Cell Biology Intern", "Pursuing a Bachelor's degree in biology", "Cell biology assays", kind="internship"), posting("Electrical Engineer Intern", "Pursuing a Bachelor's degree", "Electrical engineering", "Python and PCR", kind="internship")
    assert match.compare(bio, who).now > match.compare(chips, who).now


def test_an_award_a_person_can_win_comes_before_a_job_they_cannot_get_and_before_one_only_a_university_can_win():
    who = me("Ph.D. candidate in Neuroscience, Example University, expected 2028\nB.A. in Psychology, Example College, 2022").edited(goals=("computational_neuroscience",))
    f31, k08, t32 = award("F31", "", ["graduate"]), award("K08", "clinical", ["faculty"]), award("T32", "", ["graduate"], submits="university")
    job = posting("Senior Scientist, Neuroscience", "PhD in neuroscience required", "8+ years of experience")
    for order in ("now", "next"):
        value = lambda o: getattr(match.compare(o, who), order)  # noqa: E731
        assert value(f31) > max(value(job), value(k08), value(t32)), order


def test_a_physician_sees_medical_directors_before_posts_for_beginners():
    who = me("Doctor of Medicine, Test School of Medicine, 2013\n- Neurologist with 9 years of clinical practice and research experience")
    director, helper = posting("Medical Director, Neuroscience", "MD required", "Clinical development in neuroscience"), posting("Clinical Research Associate", "Bachelor's degree required", "Clinical research in neuroscience")
    assert match.compare(director, who).now > match.compare(helper, who).now


def test_a_technician_is_told_when_a_scientist_job_names_no_degree():
    who = me("Associate of Applied Science in Biotechnology, Test Community College, 2020")
    scientist, tech = posting("Scientist, Microbiology", "Microbiology assays and PCR"), posting("Laboratory Technician, Microbiology", "Associate's or Bachelor's degree in microbiology", "Microbiology assays and PCR")
    said = next(c for c in match.compare(scientist, who).checks if c.kind == "degree")
    assert said.state == "unknown" and "usually ask for a Bachelor's" in said.words and match.compare(tech, who).now > match.compare(scientist, who).now
