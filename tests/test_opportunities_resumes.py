"""Whole résumés, written by an independent tester who did not write the reader (re-test, 2026-12-23), with the answer decided before it
was run. Every person is fictional. Header of each: name | highest finished degree | student now | a word of the subject."""

from __future__ import annotations

from pathlib import Path

import pytest

from gambit.opportunities import profile

TODAY = "2026-12-23"
HERE = Path(__file__).parent / "fixtures"


def blocks(name):
    return list(_blocks(name))


def _blocks(name):
    for block in (HERE / name).read_text(encoding="utf8").split("### ")[1:]:
        head, _, text = block.partition("\n")
        yield pytest.param([x.strip() for x in head.split("|")], text.rstrip("\n"), id=head.split("|")[0].strip())


@pytest.mark.parametrize("head,text", blocks("resumes_retest.txt"))
def test_an_ordinary_resume_is_read_right_and_nobody_is_asked(head, text):
    want, student = head[1], head[2]
    me = profile.from_resume(text, today=TODAY)
    assert me.level_sure and me.student == ("" if student == "phd" else student)
    if want == "md|phd" or student == "phd":   # one person with both
        assert {h.degree for h in me.held if h.done} >= {"md", "phd"}
    else:
        assert me.degree == (want or "none")


BASE = "KIM SOTO\nkim@example.test\nEDUCATION\nBS Biology, Test College, 2019\n{A}EXPERIENCE\nLab Technician, Test Bio, 2019-2025\n{B}"


@pytest.mark.parametrize("head,text", blocks("resumes_retest_tricky.txt"))
def test_a_tricky_line_never_gives_or_takes_a_degree(head, text):
    name, want = head[0], head[1]
    if name.endswith("full"):
        me = profile.from_resume(text, today=TODAY)
        assert (me.degree, me.level_sure) == (want, True)
        return
    line = "\n".join(x.lstrip("@") for x in text.splitlines()) + "\n"
    for resume in (BASE.format(A=line, B=""), BASE.format(A="", B=line)):
        me = profile.from_resume(resume, today=TODAY)
        assert (me.degree, me.student, me.level_sure) == ("bachelors", "", True)


E = "KIM SOTO\nEducation\n"


@pytest.mark.parametrize("line,want", [
    *((x, "bachelors") for x in ("BS Biology 2015", "BS Biology May 2015", "BS Biology Test University 2015", "BS Biology \u201915, Test College", "Test University BA Psychology 2012", "BACHELOR OF SCIENCE, CHEMISTRY, 2009", "BS CHEMISTRY, 2009", "BPharm, 2015", "B.E. Biotechnology, 2015", "Bachelor of Medical Laboratory Science, 2015")),
    *((x, "masters") for x in ("MS Chemistry 2018, Test University", "MSci Biology, 2015", "MChem, University of Test, 2015", "ScM, 2015", "MHS Epidemiology, 2015", "MS/BS Biology, 2015", "MASTER'S DEGREE, BIOLOGY, 2015")),
    *((x, "phd") for x in ("PHD, GENETICS, 2015", "DOCTOR OF PHILOSOPHY, GENETICS, 2015", "PhD Genetics 2018")), *((x, "md") for x in ("BDS, 2012", "BVSc, 2012", "MD 2015 Test University", "PHARMD, 2015")),
    ("High School Diploma, 2015", "none"), ("AS Biotechnology 2020", "associate"),
])
def test_a_plain_degree_is_never_lost(line, want):
    me = profile.from_resume(E + line, today=TODAY)
    assert (me.degree, me.student, me.level_sure) == (want, "", True)


@pytest.mark.parametrize("text,want", [
    ("Example University   Aug 2024 - May 2028\nBachelor of Science in Biology\nHigh School of Test   2020-2024", ("none", "undergraduate")),
    ("Example University   Sept 2022 - Present\nPhD in Biology\nTest College   2018 - 2022\nBS in Biology", ("bachelors", "graduate")),
    ("Example University, Boston, MA   Expected May 2027\nMaster of Science in Data Science\nTest College, Troy, NY   May 2025\nBachelor of Science in Biology", ("bachelors", "graduate")),
    ("Example University   Boston, MA\nPhD in Biology   Sept 2023 - Present\nTest College   Troy, NY\nBS in Biology   May 2023", ("bachelors", "graduate")),
    ("Example University\nExpected May 2027\nBS in Biology\nTest High School\n2019-2023", ("none", "undergraduate")),
    ("BS in Biology\nExample University\nMay 2022\nMS in Biology\nTest University\nExpected 2027", ("bachelors", "graduate")),
])
def test_a_degree_takes_the_date_of_its_own_entry(text, want):
    me = profile.from_resume(E + text, today=TODAY)
    assert (me.degree, me.student, me.level_sure) == (*want, True)


@pytest.mark.parametrize("line", ["MD/PhD, Test University, 2016", "MD-PhD, Test University, 2016", "M.D./Ph.D., Test University, 2016", "PharmD/PhD, Test University, 2016", "DVM/PhD, Test University, 2016"])
def test_two_doctorates_on_one_line_are_two(line):
    assert {h.degree for h in profile.from_resume(E + line, today=TODAY).held} == {"md", "phd"}


def test_a_job_title_under_the_name_is_never_the_subject():
    me = profile.from_resume("NADIA ISMAIL, PhD\nDirector, Bioanalysis\nExample Biotech, 2019-Present\nEDUCATION\nTest University, PhD Pharmacology, 2012", today=TODAY)
    assert me.subject == "Pharmacology" and [h.subject for h in me.held] == ["Pharmacology"]


def test_an_education_part_we_cannot_read_is_asked_about():
    me = profile.from_resume("KIM SOTO\nEducation\nStudied at Test Academy of Things\nExperience\nCook, 2019-2025", today=TODAY)
    assert (me.degree, me.level_sure) == ("", False)


# --- a second independent tester, the same day: 90 new ones ----------------------------------------------------------------------------
ASKED_ONLY = {"C06", "F04", "F05", "G01", "G03"}   # these say too little, or come broken from a PDF: asking is right, a guess would not be


@pytest.mark.parametrize("head,text", [*blocks("resumes_retest2.txt"), *blocks("resumes_retest2_tricky.txt")])
def test_ninety_more_resumes_are_never_read_wrong(head, text):
    degrees, student = [x.strip() or "none" for x in head[1].split("/")], [x.strip() for x in head[2].split("/")]
    me = profile.from_resume(text, today=TODAY)
    if head[0][:3] in ASKED_ONLY:
        assert me.degree == "" and (not me.level_sure or not me.level_quote)
        return
    assert me.level_sure and me.student in student
    finished = {h.degree for h in me.held if h.done}
    assert (me.degree or "none") in degrees or {"md", "phd"} <= finished and {"md", "phd"} <= set(degrees)


WITH_BS = "NORA QUIST\nLeeds\nEDUCATION\n{P}\nBSc Biology, University of Leeds, 2020\nEXPERIENCE\nLab Technician, Acme Bio, 2020 - 2022\nPCR, cell culture\n"


@pytest.mark.parametrize("line", ["PhD in Chemistry, University of York, since 2023", "PhD in Chemistry, University of York, started 2023", "PhD in Chemistry, University of York, 2023 \u2013", "PhD in Chemistry, University of York, 2023 - now", "PhD in Chemistry, University of York, 2023 to date",
                                  "PhD in Chemistry, University of York, 2023 onwards", "PhD in Chemistry (Year 2), University of York, 2025", "PhD in Chemistry, University of York, defense scheduled for March 2027", "MSc Data Science, since September 2025", "2nd year PhD in Chemistry, University of York",
                                  "MD/PhD, Emory University, 2022-present\nPhD in Neuroscience, thesis advisor Dr. Lee"])
def test_a_degree_begun_with_no_end_is_not_finished(line):
    me = profile.from_resume(WITH_BS.format(P=line), today=TODAY)
    assert (me.degree, me.student, me.level_sure) == ("bachelors", "graduate", True) and {h.degree for h in me.held if h.done} == {"bachelors"}


def test_a_degree_begun_long_ago_with_no_end_is_asked_about():
    assert not profile.from_resume(WITH_BS.format(P="PhD in Chemistry, University of York, since 2009"), today=TODAY).level_sure


@pytest.mark.parametrize("text", ["Boston University, Boston MA\nBA Biology, 2019", "Towson University, Towson MD, May 2019\nBS Biology", "BS Biology | Boston University | Boston MA | 2019", "Bachelor of Science in Biology 2019 Towson University Towson MD", "Jackson State University, Jackson MS\nBS Biology, 2019",
                                  "Sep 2010 - Jun 2014\nBachelor of Science, Chemical Engineering\nDrexel University", "May 2014\nDrexel University\nBS Chemical Engineering", "Licenciatura en Biolog\u00eda, UNAM, 2019"])
def test_a_town_and_its_state_are_no_degree_and_a_date_may_come_first(text):
    me = profile.from_resume("NORA QUIST\nEDUCATION\n" + text + "\nEXPERIENCE\nLab Technician, Acme Bio, 2020 - 2022", today=TODAY)
    assert (me.degree, me.student, me.level_sure) == ("bachelors", "", True) and len(me.held) == 1


@pytest.mark.parametrize("text,want", [("Associate in Applied Science, Biotechnology, Durham Tech, 2022", "associate"), ("ADN, Bunker Hill Community College, 2022", "associate"), ("Some college, Bakersfield College, 2018 - 2019", "none"), ("MBBCh, Cairo University, 2016", "md"), ("Dr. med., LMU Munich, 2016", "md"),
                                       ("Doctorado en Biolog\u00eda, UNAM, 2016", "phd"), ("10/2005 \u2013 12/2008 Promotion zum Dr. rer. nat. in Physik, TU M\u00fcnchen", "phd")])
def test_degrees_as_people_write_them(text, want):
    me = profile.from_resume("NORA QUIST\nEDUCATION\n" + text, today=TODAY)
    assert (me.degree, me.student, me.level_sure) == (want, "", True)


def test_a_bachelors_and_masters_together_are_not_finished():
    me = profile.from_resume("NORA QUIST\nEDUCATION\nTest University\nCombined BS/MS in Computer Science and Engineering\nExpected June 2027", today=TODAY)
    assert (me.degree, me.student) == ("none", "undergraduate") and not any(h.done for h in me.held)


@pytest.mark.parametrize("line,want", [("Master of Public Health, Epidemiology, Test University, 2020", "Public Health, Epidemiology"), ("Bachelor of Science in Business Administration, Accounting, 2020", "Business Administration, Accounting"), ("B.S.E. Electrical Engineering, 2020", "Electrical Engineering")])
def test_the_subject_behind_a_wide_degree_name(line, want):
    assert profile.from_resume("NORA QUIST\nEDUCATION\n" + line, today=TODAY).subject == want
