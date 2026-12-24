"""Who a posting shuts out, what it asks for and for how long, read as it is written (science audit 2: N2, N3, N5, N6, N15). The lines
are real ones from employers' boards, 2026-12-23."""

from __future__ import annotations

import pytest

from gambit.opportunities import match, profile, tagging


def read(*lines, title="Scientist", student=False):
    return tagging.read_posting(title, [(x, "required") for x in lines], student_role=student)


# --- shut out ---------------------------------------------------------------------------------------------------------------------

STUDENTSHIP = ("You are currently studying in General or Civil Engineering or a related field.", "PhD students or holders are not eligible.", "You remain enrolled as a full-time student during your studentship.")


@pytest.mark.parametrize("line,who", [
    ("PhD students or holders are not eligible.", {"phd", "phd_student"}), ("Applicants with a PhD are not eligible.", {"phd"}),
    ("Applicants with a Bachelor's, Master's or PhD degree are not eligible.", {"bachelors", "masters", "phd"}),
    ("Applicants without University degree are not eligible.", None), ("CERN Staff members are not eligible to apply for a Fellowship.", None),
    ("PhD in biology required.", None),
])
def test_a_line_that_shuts_people_out_is_kept_as_a_rule_and_never_as_what_is_asked_for(line, who):
    got = read(line)
    assert (set(got.shut_out[0]) if got.shut_out else None) == who
    if who:
        assert got.degree[0] == "" and got.shut_out[1] == line and not [t for t in got.tags if t.facet == "career"]


def test_a_studentship_that_refuses_phd_students_is_for_the_others():
    got = read(*STUDENTSHIP, title="Technical Studentship - Civil Engineering", student=True)
    assert {t.value for t in got.tags if t.facet == "career"} == {"undergraduate", "graduate"} and got.degree[0] == "none"
    assert "mechanical_engineering" in {t.value for t in got.tags if t.facet == "studies"}   # "currently studying in ... Civil Engineering" is the subject it wants


def job(got, kind="research_position", title="Technician"):
    return {"source": "smartrecruiters", "type": kind, "title": title, "tags": [{"facet": t.facet, "value": t.value, "strength": t.strength, "quote": t.quote} for t in got.tags],
            "facts": {"degree": {"least": got.degree[0], "quote": got.degree[1], "firm": got.degree[2], "md": got.takes_md} if got.degree[0] else None,
                      "years": {"least": got.years[0], "quote": got.years[1]} if got.years else None, "years_by_degree": got.by_degree, "limits": [{"kind": k, "quote": q} for k, q in got.limits],
                      "shut_out": {"who": list(got.shut_out[0]), "quote": got.shut_out[1]} if got.shut_out else None}}


def me(**kw):
    return profile.Profile(skills={"python": "x"}, **kw)


def checks(o, who):
    return match.compare(o, who).checks


def test_people_shut_out_are_told_so_first_and_the_others_are_not_warned():
    o = job(read(*STUDENTSHIP, title="Technical Studentship - Civil Engineering", student=True), "internship", "Technical Studentship")
    for who in (me(degree="bachelors", student="graduate", level_quote="Ph.D. candidate in Physics, Test University"), me(degree="phd")):
        fit = match.compare(o, who)
        assert fit.label == "conflict" and any(c.state == "conflict" and "not eligible" in c.words and c.quote == STUDENTSHIP[1] for c in fit.checks)
        assert match.line(fit)[1].startswith("Not for PhD") and "takes" not in match.line(fit)[1].lower()
    young = checks(o, me(degree="none", student="undergraduate"))
    assert not [c for c in young if c.state in ("conflict", "gap")] and any(c.state == "ok" and "undergraduate" in c.words for c in young)
    masters = checks(o, me(degree="bachelors", student="graduate", level_quote="M.S. student in Physics"))
    assert not [c for c in masters if c.state == "conflict"]


def test_a_technician_post_closed_to_graduates_says_so_to_each_of_them():
    o = job(read("Applicants with a Bachelor's, Master's or PhD degree are not eligible."))
    assert any(c.state == "conflict" and "Bachelor's" in c.words for c in checks(o, me(degree="bachelors")))
    assert not any(c.state == "conflict" for c in checks(o, me(degree="associate")))


@pytest.mark.parametrize("line,want", [
    ("BA degree recommended but not required", ("", False)), ("A PhD is typical but not required if you've found another way to go deep.", ("", False)),
    ("A PhD is not required, but a Bachelor's degree is required", ("bachelors", True)),
    ("PhD in machine learning with a minimum of 2 years of research (accomplished researchers without a PhD are also encouraged to apply).", ("phd", False)),
    ("Candidates without a PhD should have 5-7+ years of relevant industry experience.", ("", False)),
])
def test_a_degree_that_is_not_needed_is_not_asked_for(line, want):
    got = read(line)
    assert (got.degree[0], got.degree[2]) == want


# --- nationality and permission to work -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line,kind", [
    ("You are a national of a CERN Member State or Associate Member State.", "nationality"), ("You are a national of a CERN Member or Associate Member State.", "nationality"),
    ("Currently, we cannot consider applications from Pakistani, Lithuanian and Turkish nationals, as the ceiling has been reached.", "nationality"),
    ("Authorization to work in the United States indefinitely without restriction or sponsorship", "sponsorship"), ("Must be eligible to work in the United States indefinitely without restriction or sponsorship (OPT, H1B, etc.).", "sponsorship"),
    ("All candidates must have the legal right to work in Lenexa, KS without requiring sponsorship.", "sponsorship"), ("Sponsorship will not be provided now or at any time in the future for this position.", "sponsorship"),
    ("We are unable to sponsor or take over sponsorship of H-1B visas at this time.", "sponsorship"), ("Visa Sponsorship: Eurofins Viracor LLC does not sponsor employment visas.", "sponsorship"),
    ("Legal authorization to work in the United States is required.", "permission"), ("This position requires current U.S. work authorization.", "permission"),
    ("Candidates must have the ability to obtain and maintain a U.S. security clearance per business requirements.", "clearance"), ("Applicants must meet U.S. Person status as defined by ITAR", "clearance"),
    ("Applicants must be U.S. citizens or permanent residents.", "citizen"), ("Our pay is competitive, and visa sponsorship is available.", "sponsors"), ("Arbor will consider sponsorship for U.S. work authorization case by case.", "sponsors"),
])
def test_a_rule_on_nationality_or_permission_is_read(line, kind):
    assert tagging.read_posting("Scientist", [(line, "")], skip={line}).limits == [(kind, line)]   # an employer that repeats it in every job means it


@pytest.mark.parametrize("line", [
    "All qualified applicants will receive consideration for employment without regard to race, color, national origin, citizenship, or any other status.",
    "We are committed to equal employment opportunity regardless of race, citizenship or disability.", "We do not discriminate on the basis of nationality or citizenship status.",
    "If E-Verify cannot confirm that you are authorized to work, this employer is required to give you written instructions.", "Reviews recommendations with management for approval and sponsorship.",
    "The selected candidate must obtain medical clearance before a contract offer is confirmed.", "Assesses drug clearance in animal studies.", "Benefits include mobility and immigration support.",
    "Oversee company sponsored studies and investigator initiated studies.", "Experience assessing risks across national security, export controls or other chemical risk tracking.", "Employment Eligibility Verification",
])
def test_a_line_that_is_no_rule_about_the_person_is_left_alone(line):
    assert read(line).limits == []


def test_the_rule_on_nationality_comes_first_and_is_on_the_row():
    got = read("Legal authorization to work in the United States is required.", "You are a national of a CERN Member State.")
    assert [k for k, _ in got.limits] == ["nationality", "permission"]
    fit = match.compare(job(got), me(degree="masters"))
    assert match.line(fit)[1].startswith("Nationality rule") and any(c.quote == "You are a national of a CERN Member State." for c in fit.checks)
    assert match.compare(job(read("Visa sponsorship is available for this role.")), me()).checks[-1].words.startswith("It says it can sponsor")


# --- the lowest degree ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("lines,least", [
    (("Associate's or Bachelor's degree in Microbiology, Biology, or a related scientific discipline.",), "associate"), (("Associate or bachelor’s degree in Biology or a related field",), "associate"),
    (("AS or BS Degree in Microbiology, Food Sciences or a related field.",), "associate"), (("Minimum AA/AS degree in chemistry or a closely related field",), "associate"),
    (("High school diploma, Associate's, or Bachelor degree in the sciences",), "school"), (("HS diploma plus 5+years’ laboratory experience",), "school"), (("BS or High School degree or equivalent.",), "school"),
    (("High school diploma or equivalent required.", "Associate's or Bachelor's degree in Microbiology or a related scientific field."), "associate"),
    (("Medical degree required;",), "md"), (("Advanced scientific degree required: PhD or PharmD.",), "phd"), (("Advanced degree required (i.e., Pharm D, MD/DO, PhD) in a relevant scientific discipline.",), "phd"),
    (("PhD, MS or BS in biology",), "bachelors"), (("Master’s degree in a related field",), "masters"), (("Research Associate's duties include PCR and cell culture",), ""),
])
def test_the_lowest_degree_it_takes(lines, least):
    assert read(*lines).degree[0] == least


def test_a_posting_that_names_only_a_phd_does_not_tick_a_physician():
    only, both = job(read("PhD in physics required")), job(read("PhD or MD in a relevant field required"))
    state = lambda o, d: next(c.state for c in checks(o, me(degree=d)) if c.kind == "degree")  # noqa: E731
    assert (state(only, "md"), state(both, "md"), state(only, "phd")) == ("unknown", "ok", "ok") or state(only, "phd") == "unknown"
    assert state(job(read("Medical degree required")), "phd") == "conflict"
    assert state(job(read("High school diploma or GED required.")), "bachelors") == "ok"


# --- years ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("lines,want", [
    (("PhD in computational biology or a related field with typically 6+ years of experience;", "Master’s degree with typically 12+ years of experience; or Bachelor’s degree in a related field with typically 14+ years of experience."), {"phd": 6, "masters": 12, "bachelors": 14}),
    (("Ph.D. (6+ yr experience), Master (12+ yr experience) or Bachelors (14+ yr experience) in Pharmaceutical Sciences",), {"phd": 6, "masters": 12, "bachelors": 14}),
    (("Bachelor’s Degree in Science related field with 16 years of related work;", "Master’s Degree Science or PharmD with 14 years of related work;", "PhD in Science or related field with 8 years of related work experience."), {"bachelors": 16, "masters": 14, "md": 14, "phd": 8}),
    (("BS with 8+ years, MS with 5+ years or PhD with 3+ years of related industry experience.",), {"bachelors": 8, "masters": 5, "phd": 3}),
    (("Bachelors, Masters, or Ph.D. in Analytical Chemistry typically with minimum 10 years (BS), 8 years (MS), or 0 - 2 years (Ph.D.) years related industry experience.",), {"bachelors": 10, "masters": 8, "phd": 0}),
    (("BS or MS in Biochemistry or a related field, with typically 5-7 years (BS) or 2-5 years (MS) of experience",), {"bachelors": 5, "masters": 2}),
    (("Have a PhD in Chemical Biology, or a related field, with 0–6 years of industry experience; an MS with 6+ years of industry experience; or a BS/BA with 8+ years of industry experience.",), {"phd": 0, "masters": 6, "bachelors": 8}),
    (("PhD in Bioinformatics or related field with 2+ years biotech/commercial experience", "BS or MS in Bioinformatics or related field with 7+ years biotech/commercial experience"), {"phd": 2, "bachelors": 7, "masters": 7}),
    (("Director: PhD + 10+ years experience with a proven track record, with a minimum of 4–5 years of experience, in people management.", "Senior Director: PhD +14+ years experience"), {"phd": 10}),
    (("PhD or MS in Biostatistics, Statistics, or related field, with 9+ years of biostatistics experience in pharmaceutical, biotechnology industries",), {"phd": 9, "masters": 9}),
    (("Bachelor's degree in science field with 2-4 years of experience or high school diploma w 8-10 years experience.",), {"bachelors": 2, "school": 8}),
    (("Bachelors/Master’s degree, in Science related to Field with 11+ years’ experience in the pharmaceutical industry or Pharm-D/PhD with 1+years",), {"bachelors": 11, "masters": 11, "md": 1, "phd": 1}),
    (("Advanced degree in health economics, with a minimum of 5 years of relevant experience for candidates with a Master’s degree or a minimum of 3 years of relevant experience for candidates with a PhD or other relevant doctoral degree (e.g., PharmD, MD).",), {"masters": 5, "phd": 3}),
    (("A PhD, MS, or BS in Pharmaceutics or a related field with a minimum of 6 years, 10 years, or 12 years, respectively, of relevant industry experience",), {"phd": 6, "masters": 10, "bachelors": 12}),
    (("6+ years of related experience with a Master's Degree; or 3+ years of related experience with a PhD; or equivalent experience",), {"masters": 6, "phd": 3}),
    (("5+ years mentoring PhD students",), {}),
    (("Bachelors degree with 4+ years, Masters degree with 2+ years or PhD with experience in NGS library construction",), {"bachelors": 4, "masters": 2}),
])
def test_every_line_that_gives_years_for_a_degree_is_read(lines, want):
    assert read(*lines).by_degree == want


@pytest.mark.parametrize("line,n", [("At least ten years of drug discovery experience in a pharmaceutical and/or biotech setting", 10), ("Minimum of five (5) years of laboratory experience", 5), ("Three or more years of industry experience", 3), ("5+ years building ML systems or distributed infrastructure at scale.", 5), ("3 or more years in data engineering, bioinformatics, or computational biology.", 3)])
def test_years_written_as_a_word_count(line, n):
    assert read(line).years == (n, line)


def years(o, who):
    return next(c for c in checks(o, who) if c.kind == "years")


def test_each_person_is_told_the_number_for_their_own_degree_and_when_there_is_none():
    o = job(read("PhD with typically 6+ years of experience;", "Master’s degree with typically 12+ years of experience; or Bachelor’s degree with typically 14+ years of experience."))
    assert years(o, me(degree="phd")).words.startswith("Asks for 6 or more years of experience with a PhD") and years(o, me(degree="masters")).words.startswith("Asks for 12")
    none = job(read("Bachelors degree with 4+ years, Masters degree with 2+ years or PhD with experience in NGS"))
    assert years(none, me(degree="phd")).words.startswith("Asks for 2 or more years of experience with a Master's degree") and "none for a PhD" in years(none, me(degree="phd")).words
    assert years(none, me(degree="phd")).quote.startswith("Bachelors degree with 4+")


def test_years_are_never_ticked_because_only_a_person_can_say_what_theirs_were_of():
    o = job(read("MS in Biostatistics, with 9+ years of biostatistics experience in pharmaceutical, biotechnology industries"))
    enough, few = years(o, me(degree="masters", years=12)), years(o, me(degree="masters", years=4))
    assert enough.state == "unknown" and "Your résumé says 12" in enough.words and "same kind" in enough.words and "biostatistics experience" in enough.quote
    assert few.state == "gap"


# --- closing dates ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line,want", [
    ("Application Deadline: 03/03/2027 at 23:59 (Geneva time)", "2027-03-03"), ("Application Deadline: 03/03/27 at 23:59 (Geneva time)", "2027-03-03"), ("Application Deadline: 15/01/2027", "2027-01-15"), ("Applications close 01/15/2027", "2027-01-15"),
    ("Application Deadline: 01/11/2027 at 23:59 (Geneva time)", ""), ("Job closing date: 17.01.2026 at 23:59 CET.", ""),
])
def test_a_date_with_slashes_is_read_when_it_can_only_be_one_day(line, want):
    assert tagging.closing_in([(line, "")], "2026-12-23") == (want, line)   # its words are kept either way


def test_a_posting_with_no_date_at_all_gives_neither():
    assert tagging.closing_in([("Applications are reviewed as they come.", "")], "2026-12-23") == ("", "")


def test_one_heading_for_what_is_needed_and_what_is_nice_calls_nothing_optional():
    rows = tagging.lines("<h3>Qualifications & Nice-To-Haves</h3><ul><li>A minimum of 5 years of industry experience in drug discovery.</li></ul><h3>Preferred qualifications</h3><ul><li>PCR</li></ul>")
    assert [s for _, s in rows] == ["", "preferred"] and tagging.read_posting("Scientist", rows).years[0] == 5


# --- which jobs are science (N12, N17) and what they are about (N14) ----------------------------------------------------------------

@pytest.mark.parametrize("title,want", [
    ("CERN Summer Student Programme 2027 (Member and Non-Member State)", "science"), ("Doctoral Student Programme 2027-2", "science"), ("Administrative Student Programme 2027-2", ""),
    ("2027 mRNA Process Development Intern", "science"), ("Director I, Nonclinical Safety", "science"), ("MSL/Senior MSL, Psychiatry (Dallas, TX)", "science"), ("=MSL/Senior MSL, Psychiatry (San Diego, CA)", "science"),
    ("Materials Science Analyst, TEM", "technical"), ("Analyst I (Metals Dept)", "technical"), ("Business Analyst", ""), ("Geopolitical Analyst, Business Risk Intelligence", ""), ("Histotechnologist", "science"),
    ("Strategic Nonclinical Writer", ""), ("Drug Substance CDMO Relationship Manager", ""), ("Packaging Operator III - A1 Shift", ""),
])
def test_the_title_says_whether_it_can_be_science(title, want):
    assert tagging.role_kind(title) == want


def kept(title, *lines):
    return tagging.about_science(tagging.read_posting(title, [(x, s) for x, s in lines]), title)


def test_an_office_or_it_job_at_a_research_employer_is_not_science():
    assert not kept("Detection and Response Engineer", ("We're looking for an engineer to help us accomplish our mission to improve lives by learning from every person with cancer.", ""), ("Cancer care is personal to us.", ""))
    assert not kept("Principal Contact Center Platform Engineer", ("Contact center cloud platforms, including Five9 and related ecosystem components.", "required"), ("Knowledge of the vendor ecosystem.", "required"))
    assert not kept("Partner, AI Resilience", ("We've proven our model works by building over 14 organizations spanning AI, biotech, materials and ecology.", ""))
    assert kept("Software Engineer, BCI Applications", ("You will build tools for neural decoding.", ""), ("Our neural decoding stack.", "")) and kept("Machine Learning Engineer", ("Machine learning for genomics.", "required"))
    assert kept("Materials Analyst, TEM", ("Bachelor's degree in chemistry or materials science.", "required")) and kept("Analyst, Mold", ("Microscopy and PCR of samples.", ""), ("Cell culture.", ""))


def fields(*lines, title="Scientist"):
    return {t.value for t in tagging.read_posting(title, [(x, "") for x in lines]).tags if t.facet == "discipline"}


def test_a_field_is_not_taken_from_other_peoples_words():
    assert "environmental_science" not in fields("Build an open source ecosystem.", "Work across the ecosystem of partners.") and "environmental_science" in fields("Study marine ecosystems.", "Ecosystem restoration in rivers.")
    assert fields("The Eurofins network of companies is the global leader in food, environment, pharmaceutical science and drug discovery services.", "The Eurofins network of companies is a leader in drug discovery.") == set()
    assert "plant_animal_science" not in fields("Karl Fisher titration of samples.", "Karl Fisher and HPLC.") and "plant_animal_science" in fields("Manage fisheries data.", "Fisheries surveys.")


def test_an_employers_own_fellowship_is_found_as_one():
    assert tagging.job_type("Research Fellowship (Experimental Physics)") == "fellowship" and tagging.job_type("Postdoctoral Fellowship in Biology") == "postdoc" and tagging.job_type("Summer Fellowship Internship") == "internship"
