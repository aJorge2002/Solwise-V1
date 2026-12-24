"""The subject of a degree and years of work count, not only the level (science audit 1, H9)."""

import pytest

from gambit.opportunities import match, profile

TODAY = "2026-12-23"


def job(studies=("electrical_engineering",), least="bachelors", years=0, quote="BS in Electrical Engineering"):
    return {"source": "greenhouse", "type": "research_position", "title": "Engineer", "tags": [{"facet": "studies", "value": s, "strength": "required", "quote": quote} for s in studies],
            "facts": {"degree": {"least": least, "quote": quote, "firm": True}, "years": {"least": years, "quote": f"{years}+ years"} if years else None}}


def me(line, more=""):
    return profile.from_resume(f"{line}\n- Python\n{more}", today=TODAY)


def check(o, who, kind="degree"):
    return next(c for c in match.compare(o, who).checks if c.kind == kind)


@pytest.mark.parametrize("line,studies,state,say", [
    ("B.S. in Electrical Engineering, Test University, 2019", ("electrical_engineering",), "ok", "You have a Bachelor's degree in Electrical Engineering"),
    ("B.S. in Business Administration, Test University, 2019", ("electrical_engineering",), "gap", "Yours is in Business Administration"),
    ("B.S. in Business Administration, minor in Mathematics, Test University, 2019", ("mathematics",), "gap", "Yours is in Business Administration"),
    ("B.S. in Biology, Test University, 2019", ("biochemistry", "molecular_biology"), "unknown", "which is close"),
    ("Ph.D. in Physics, Test University, 2019", ("chemistry", "physics"), "ok", "You have a PhD in Physics"),
])
def test_the_tick_is_only_for_a_subject_on_the_list(line, studies, state, say):
    found = check(job(studies), me(line))
    assert found.state == state and say in found.words


def test_a_posting_that_names_no_subject_and_a_person_with_none():
    assert check(job(()), me("B.S. in Business Administration, Test University, 2019")).state == "ok"
    unknown = check(job(), profile.Profile(skills={"python": "x"}, degree="bachelors"))
    assert unknown.state == "unknown" and "Check that your subject fits" in unknown.words


def test_a_far_subject_is_ranked_after_a_fitting_one():
    who = me("B.S. in Electrical Engineering, Test University, 2019")
    assert match.compare(job(), who).now > match.compare(job(("microbiology",), quote="BS in Microbiology"), who).now


def test_years_said_on_the_resume_are_compared():
    who = me("M.S. in Computer Science, Test University, 2019", "- Senior software engineer, 5 years of experience")
    assert who.years == 5
    assert check(job(("computer_science",), years=4), who, "years").state == "unknown" and "Your résumé says 5" in check(job(("computer_science",), years=4), who, "years").words
    assert check(job(("computer_science",), years=12), who, "years").state == "gap"
    assert check(job(years=4), me("M.S. in Computer Science, Test University, 2019"), "years").state == "unknown"
    assert me("B.S. in Biology, 2019", "- I am 24 years old").years is None


def test_many_years_come_after_few_for_everyone():
    who = me("Ph.D. in Physics, Test University, 2024")
    assert match.compare(job(("physics",), "phd", 2), who).now > match.compare(job(("physics",), "phd", 12), who).now


def test_a_student_sees_when_an_internship_names_other_subjects():
    o = job(("computer_science",)) | {"type": "internship", "title": "Software Intern"}
    o["tags"].append({"facet": "career", "value": "undergraduate", "strength": "required", "quote": "Pursuing a BS in Computer Science"})
    who = me("B.S. in Business Administration, Test University, expected May 2028")
    assert check(o, who, "level").state == "ok" and check(o, who).state == "gap" and "Yours is in Business Administration" in check(o, who).words
