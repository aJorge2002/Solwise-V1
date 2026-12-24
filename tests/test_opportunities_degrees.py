"""Ways people really write a degree (science audit 1, finding C3). Today is 2026-12-23; every person is fictional."""

from __future__ import annotations

import pytest

from gambit.opportunities import degrees

TODAY = "2026-12-23"


@pytest.mark.parametrize("text,degree,student", [
    ("B.S. in Biology, Test University, 2021", "bachelors", ""), ("BS Biology, Test University, May 2021", "bachelors", ""), ("Bachelor of Science in Chemistry | Test College | 2019", "bachelors", ""),
    ("Test University, Fresno, CA\nBachelor of Arts, Economics\nMay 2020", "bachelors", ""), ("A.B. in Physics, Test College, 2018", "bachelors", ""), ("BBA, Test State University, 2022", "bachelors", ""),
    ("B.S. in Business Administration, Test University, expected May 2028", "none", "undergraduate"),
    ("Test University            Aug 2024 – May 2028\nBachelor of Science in Business Administration", "none", "undergraduate"),   # the auditor's own case
    ("Bachelor of Science in Biology\nTest University\n2023 - Present", "none", "undergraduate"), ("Undergraduate student, Test University, class of 2027", "none", "undergraduate"),
    ("B.S. Computer Science, GPA 3.9, Expected 05/2027", "none", "undergraduate"), ("BSc (Hons) Biochemistry, University of Test, 2015–2018", "bachelors", ""),
    ("M.S. in Statistics, Test University, 2021\nB.S. in Mathematics, Test University, 2019", "masters", ""), ("MS, Computer Science, Test University, 2016", "masters", ""), ("MBA, Test School of Business, 2020", "masters", ""),
    ("Master of Public Health, Test University, 2017", "masters", ""), ("MSc Bioinformatics, University of Test, Sept 2025 - Sept 2027\nBSc Biology, 2024", "bachelors", "graduate"),
    ("Ph.D. in Neuroscience, Test University, 2020", "phd", ""), ("Ph.D. candidate, Molecular Biology, Test Institute (expected 2028)\nB.S. Biology, 2022", "bachelors", "graduate"), ("DPhil in Physics, University of Test, 2014", "phd", ""),
    ("PhD Student in Chemistry, Test University, 2023-present", "bachelors", "graduate"), ("Doctor of Medicine, Test Medical School, 2012\nMaster of Public Health, 2015", "md", ""), ("M.D., Test University School of Medicine, 2010", "md", ""),
    ("DVM, Test College of Veterinary Medicine, 2018", "md", ""), ("PharmD, Test University, 2019", "md", ""), ("Associate of Science in Biotechnology, Test Community College, 2020", "associate", ""), ("A.A.S., Laboratory Technology, Test College, 2017", "associate", ""),
    ("Associate's degree in Chemistry, 2016\n- Ran samples on high-resolution MS instruments.", "associate", ""),   # the auditor's own case
    ("B.S. Biology, Test University", "", ""), ("- 5 years with LC-MS/MS and MS Excel in Boston, MA", "", ""), ("Lab Technician, Baltimore, MD 21201, 2019", "", ""),
    ("Dr. Anika Rao, Ph.D.\nStructural biologist\nPosition | Place | Dates\nPostdoctoral Fellow | Test Institute | Aug 2024 - Present\nPh.D. | Biophysics | Example University | 2024", "phd", ""),   # a job's "present" is not the degree's
    ("Associate of Applied Science\nBiotechnology\nTest Community College\nMay 2020", "associate", ""),
    ("- Mentored three PhD students in 2021", "", ""), ("High school diploma, 2024", "", ""), ("", "", ""),
])
def test_a_degree_is_read_as_the_person_means_it(text, degree, student):
    got = degrees.read(text.splitlines(), TODAY)
    assert (got.degree, got.student) == (degree, student), got


def test_a_degree_with_no_date_is_asked_about_not_assumed():
    got = degrees.read(["B.S. Biology, Test University"], TODAY)
    assert got.sure is False and got.quote == "B.S. Biology, Test University" and got.degree == ""


@pytest.mark.parametrize("text,subject,fields", [
    ("B.S. in Business Administration, Test University, 2021", "Business Administration", ("business",)), ("Ph.D. in Neuroscience, Test University, 2020", "Neuroscience", ("neuroscience",)),
    ("Bachelor of Science in Chemistry, 2019", "Chemistry", ("chemistry",)), ("MS, Computer Science, Test University, 2016", "Computer Science", ("computer_science",)),
])
def test_the_subject_is_kept_in_the_persons_words_and_as_fields(text, subject, fields):
    got = degrees.read([text], TODAY)
    assert (got.subject, got.fields) == (subject, fields)
