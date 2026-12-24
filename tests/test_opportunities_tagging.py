"""Research & Science (2026-12-23): reading fields, skills, degrees, level, place and pay from a posting, always with the
posting's own words. All postings here are fictional."""

from __future__ import annotations

import pytest

from gambit.opportunities import tagging, taxonomy

HTML = """<h3>About us</h3><p>Westbridge is a genomics company.</p>
<h3>What you will do</h3><ul><li>Build machine learning models for single-cell RNA-seq data.</li></ul>
<h3>Requirements</h3><ul><li>Currently pursuing a Bachelor's or Master's degree in biology or computer science.</li>
<li>Python and PyTorch.</li></ul>
<h3>Nice to have</h3><ul><li>Experience with Nextflow.</li></ul>
<p>The base salary range is $30 - $42 per hour.</p>"""


def tags(html=HTML, title="Computational Biology Intern", **kw):
    return tagging.read_posting(title, tagging.lines(html), **kw)


def values(found, facet, strength=None):
    return {t.value for t in found.tags if t.facet == facet and (strength is None or t.strength == strength)}


def test_every_registry_key_is_unique_and_every_facet_value_has_a_label():
    keys = [t.key for t in taxonomy.TERMS]
    assert len(keys) == len(set(keys))
    assert all(t.kind in taxonomy.TERM_KINDS and t.label for t in taxonomy.TERMS)
    for f in taxonomy.FACETS:
        assert f.label and f.key


def test_fields_skills_and_methods_are_kept_apart():
    found = tags()
    assert "computational_biology" in values(found, "discipline")
    assert {"python", "pytorch"} <= values(found, "skill")
    assert "single_cell" in values(found, "skill")
    assert "python" not in values(found, "discipline")


def test_fields_in_a_degree_list_are_studies_accepted_not_what_the_job_is_about():
    found = tags("<h3>Requirements</h3><ul><li>PhD in chemistry, physics or neuroscience.</li><li>Experience in genomics and Python.</li></ul>", title="Scientist")
    assert values(found, "discipline") == {"genomics"}
    assert values(found, "studies") == {"chemistry", "physics", "neuroscience"}
    assert "python" in values(found, "skill")


def test_non_pharmacological_is_not_pharmacology():
    assert "pharmacology" not in values(tags("<p>Non-pharmacological care.</p><p>More non-pharmacological care.</p>", title="Non-Pharmacological Trials Scientist"), "discipline")
    assert values(tags("<p>x</p>", title="Toxicology Scientist"), "discipline") == {"toxicology"}


def test_a_list_of_many_fields_in_one_line_is_not_what_it_is_about():
    many = "It draws on neuroscience, physics, chemistry, genomics and robotics."
    assert values(tags(f"<p>{many}</p><p>{many} Again.</p>", title="Program Scientist"), "discipline") == set()
    assert "genomics" in values(tags(f"<p>{many}</p><p>Genomics tools.</p><p>Genomics data.</p>", title="Program Scientist"), "discipline")


def test_required_and_preferred_come_from_the_heading_above():
    found = tags()
    assert {"python", "pytorch"} <= values(found, "skill", "required")
    assert values(found, "skill", "preferred") == {"nextflow"}
    assert "single_cell" in values(found, "skill", "mentioned")


def test_each_tag_carries_the_postings_own_words():
    text = " ".join(t for t, _ in tagging.lines(HTML)) + " Computational Biology Intern"
    for t in tags().tags:
        assert t.quote and t.quote in text


def test_a_student_role_and_its_lowest_degree():
    found = tags()
    assert {"undergraduate", "graduate"} <= values(found, "career")
    assert found.degree == ("none", "Currently pursuing a Bachelor's or Master's degree in biology or computer science.", True)


@pytest.mark.parametrize("line,degree,firm", [
    ("PhD in computational biology or a related field is required.", "phd", True),
    ("PhD with 3 years, or MS with 6 years of experience.", "masters", True),
    ("BS/MS/PhD in a life science.", "bachelors", True),
    ("Bachelor's degree or equivalent experience.", "bachelors", False),
    ("You will work with PhD scientists.", "", False),
    # real wording the first version misread or missed (2026-12-23 audit)
    ("Strong LC-MS interpretation skills and LC-MS/MS experience is required.", "", False),
    ("Ability to rapidly master our core technologies is required.", "", False),
    ("PhD in computer science, or 5+ years of equivalent applied research experience.", "phd", False),
    ("PhD or equivalent industrial/research experience in Neuroscience.", "phd", False),
    ("Bachelor's degree in life sciences or a related field; advanced degree preferred.", "bachelors", True),
    ("Advanced degree in pharmacology or other relevant disciplines.", "masters", True),
    ("Degree in biology or a related field, or equivalent hands-on experience.", "bachelors", False),
    ("M.D. or equivalent degree, with trial experience.", "md", True),
    ("Current PhD student applicants should be within 12 months of completing their PhD.", "phd", True),
])
def test_the_lowest_degree_accepted_is_read_from_requirements(line, degree, firm):
    found = tags(f"<h3>Qualifications</h3><ul><li>{line}</li></ul>", title="Scientist")
    assert (found.degree[0], found.degree[2]) == (degree, firm)


@pytest.mark.parametrize("heading", ["What sets you up for success", "", "Education & tenure"])
def test_a_line_that_opens_with_a_degree_is_a_requirement_under_any_heading(heading):
    head = f"<h3>{heading}</h3>" if heading else ""
    assert tags(f"{head}<ul><li>PhD in Chemistry or a related field</li></ul>", title="Scientist").degree[0] == "phd"
    assert tags("<h3>Nice to have</h3><ul><li>PhD in Chemistry</li></ul>", title="Scientist").degree[0] == ""


def test_years_are_the_lowest_degrees_own_or_the_most_any_line_asks():
    assert tags("<h3>Requirements</h3><ul><li>2+ years of experience with embedded systems</li><li>At least 6 years of industry experience</li></ul>").years == (6, "At least 6 years of industry experience")
    found = tags("<h3>Requirements</h3><ul><li>2+ years of experience with embedded systems</li><li>MS with 5 years or BS with 8 years of experience</li>"
                 "<li>10+ years of experience preferred</li></ul>")
    assert found.years == (8, "MS with 5 years or BS with 8 years of experience")   # a Bachelor's is the least it takes, and that needs 8 (science audit 1, H3)


def test_pay_is_read_only_from_a_pay_sentence():
    assert tags().pay == (30.0, 42.0, "USD", "hour", "The base salary range is $30 - $42 per hour.")
    assert tags("<p>We raised $120,000,000 - $150,000,000 last year.</p>").pay is None
    yearly = tags("<p>Salary: $142,000 to $198,500 annually.</p>").pay
    assert yearly[:4] == (142000.0, 198500.0, "USD", "year")


def test_boilerplate_shared_by_a_board_is_not_read_as_the_job():
    posting = tagging.lines("<p>We are a genomics company.</p><p>You will keep the office stocked.</p>")
    found = tagging.read_posting("Office Coordinator", posting, skip={"We are a genomics company."})
    assert values(found, "discipline") == set()


@pytest.mark.parametrize("title,department,want", [
    # the title alone says science
    ("Senior Scientist, Immunology", "Research", "science"), ("Research Associate II", "", "science"), ("Bioinformatics Co-op", "", "science"),
    ("Postdoctoral Fellow", "", "science"), ("Machine Learning Scientist, Protein Design", "", "science"),
    # real titles the first version lost (2026-12-23 audit)
    ("Intern, Proteomics (BS or MS)", "INTERNSHIPS", "science"), ("Intern, Structure-Based Drug Discovery (BS)", "INTERNSHIPS", "science"),
    ("Research Associate, Protein Sciences (Contract)", "Protein science", "science"), ("Senior Histopathologist", "Pipeline", "science"),
    ("Tissue Culture Core Returnship", "HTS", "science"), ("Field Application Scientist, FAS - NGS", "Sales, Marketing & Customer Support", "science"),
    ("Director, Chemical Synthesis", "", "science"), ("Sr. Quality Control Analyst, Method Lifecycle", "Quality", "science"),
    # technical: kept only when the posting itself is about a field of science
    ("Machine Learning Engineer", "", "technical"), ("Software Engineer, Cloud Infrastructure", "Engineering", "technical"), ("Mechanical Engineer", "", "technical"),
    ("Software Engineering Intern", "", "technical"), ("Technical Studentship - Mechanical Engineering 2027", "", "science"), ("Immunology Thought Leader Liaison - West Region", "Marketing", ""),
    # not science
    ("Accountant", "Finance", ""), ("Director, Business Development", "Commercial", ""), ("Account Executive, Genomics", "Sales", ""), ("Recruiter, Research", "People", ""),
    ("Executive Assistant to the Chief Scientific Officer", "", ""), ("Patent Counsel", "Legal", ""), ("Clinical Oncology Specialist", "Oncology Sales", ""),
    ("Materials Science Account Manager", "Sales/BD - EU", ""), ("Senior Red Team Security Engineer", "Engineering", ""), ("Network Engineer", "Software", ""),
    ("Staff Engineer, Identity & Access Management (IAM)", "IT", ""), ("Facilities Technician", "Construction & Facilities", ""), ("Marketing Intern", "", ""), ("Shipping Technician, Environment Testing", "", ""), ("Maintenance Technician", "", ""),
    # not a real opening
    ("Eikon Research Talent Community", "", ""), ("General Application - Register Your Interest", "", ""),
    ("Submit your resume for future Research Associate roles", "", ""), ("Scientist - Expression of Interest", "", ""),
])
def test_roles_are_science_technical_or_left_out(title, department, want):
    assert tagging.role_kind(title, department) == want


@pytest.mark.parametrize("raw,states", [
    ("Salt Lake City, Utah", {"UT"}), ("San Diego, CA; Cambridge, MA", {"CA", "MA"}), ("London, England", {"intl"}),
    ("South San Francisco, California, United States", {"CA"}), ("Remote", set()), ("Washington, DC", {"DC"}),
    ("Seattle, Washington", {"WA"}),
    ("South San Francisco", {"CA"}), ("San Francisco office", {"CA"}), ("NY office", {"NY"}), ("Boston", {"MA"}), ("London", {"intl"}), ("Hyderabad", {"intl"}),
    ("Toronto, Ontario, CA", {"intl"}), ("Cambridge, England", {"intl"}), ("Cambridge", set()), ("US Remote", set()), ("San Diego, CA; London", {"CA", "intl"}),
])
def test_states_are_read_from_the_stated_place(raw, states):
    assert tagging.states_in(raw) == states


def test_r_and_go_are_not_found_in_ordinary_words():
    assert "r" not in values(tags("<h3>Requirements</h3><p>R&amp;D experience. Go above and beyond.</p>"), "skill")
    assert "r" in values(tags("<h3>Requirements</h3><p>Fluency in Python or R.</p>"), "skill")


@pytest.mark.parametrize("line,day", [
    ("Job closing date: 24.01.2027 at 23:59 CET.", "2027-01-24"), ("Applications close on January 5, 2027.", "2027-01-05"), ("Application deadline: 15 February 2027", "2027-02-15"),
    ("Please apply by 2027-03-01.", "2027-03-01"), ("Apply by Jan. 9th, 2027", "2027-01-09"), ("The programme starts on 1 June 2027.", ""), ("Closing date: 05/06/2027", ""),   # May 6 or June 5: not guessed
    ("Applications closed on January 5, 2019.", ""), ("We close deals by January 5, 2027.", ""),
])
def test_a_closing_date_is_read_only_when_it_is_said_and_sure(line, day):
    assert tagging.closing_in([("Hello.", ""), (line, "")], "2026-12-23")[0] == day


@pytest.mark.parametrize("title,kind", [("Technical Studentship - Mechanical Engineering 2027", "internship"), ("Summer Student Programme", "internship"), ("Doctoral Student, Physics", "internship"),
                                        ("Laboratory Trainee", "internship"), ("Student Services Scientist", "research_position"), ("Scientist, Student Health", "research_position")])
def test_a_studentship_is_a_student_role(title, kind):
    assert tagging.job_type(title) == kind
