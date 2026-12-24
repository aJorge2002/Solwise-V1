"""Facts a posting states in a heading, in a line its employer repeats, or in one number (science audit 1, C1, H3, H4, M2, M9). The
lines are real ones from employers' boards, 2026-12-23."""

import pytest

from gambit.opportunities import sources, tagging

SHOWN = [("$186,000.00 - $272,000.00", (186000, 272000, "USD", "year"))]


@pytest.mark.parametrize("line,want", [
    ("Salary Range For Associate, Medical Director: $186,000.00 - $272,000.00.", (186000, 272000, "USD", "year")),
    ("Base Salary Range: $178,662.29 – $213,680.10/year", (178662.29, 213680.10, "USD", "year")),
    ("Base salary 85,600 USD - 120,200 USD Annual - Actual pay within this range will depend on experience", (85600, 120200, "USD", "year")),
    ("Rate: $50-$72/hour", (50, 72, "USD", "hour")),
    ("Remote | Full-Time | $315,000-$340,000", (315000, 340000, "USD", "year")),
    ("$139K – $246K + Bonus + Equity", (139000, 246000, "USD", "year")),
    ("$228,000—$358,000 USD", None),                                             # an amount alone says nothing without the heading above it
    ("The base salary for this position is $75,900.", (75900, 75900, "USD", "year")),
    ("Estimated base salary: $90,000.", (90000, 90000, "USD", "year")),
    ("The minimum base salary for this position is $80,000.", (80000, None, "USD", "year")),
    ("Hourly rate starts at $18.", (18, None, "USD", "hour")),
    ("This role pays up to $37 per hour, if performed in California, and your actual base pay will depend on your skills.", (None, 37, "USD", "hour")),
    ("$35/Hr USD", (35, 35, "USD", "hour")),
    ("$25.00/hr USD", (25, 25, "USD", "hour")), ("A monthly net stipend of either 6372 or 7004 Swiss Francs per month depending on your degree.", (6372, 7004, "CHF", "month")),
    ("A monthly allowance of 3486 Swiss Francs (tax free).", (3486, 3486, "CHF", "month")), ("A 94 CHF per calendar day (tax free) subsistence allowance.", None), ("Compensation: $159,650.00", (159650, 159650, "USD", "year")),
    ("$5,000 per year educational reimbursement", None),
    ("Many $0 premium options for you and your family", None),
    ("The expected annual salary is $75,000 for biology roles and $100,000 for software roles.", None),   # two jobs' pay: not one figure
    ("You will manage an annual budget of $250,000 - $500,000.", None),
    ("We raised a $200 million series B.", None),
    ("An annual learning stipend of $1,500", None),
    ("Relocation support of up to $10,000 per year", None),
])
def test_pay_is_read_as_the_line_says_it(line, want):
    found = tagging.pay_in([(line, "")])
    assert (found[:4] if found else None) == want


def test_pay_in_a_heading_counts_and_each_level_is_kept():
    rows = tagging.lines("<p><strong>Base Salary Range:</strong></p><p><strong>$228,000—$358,000 USD</strong></p>", heads=True)
    assert tagging.pay_in(rows)[:4] == (228000, 358000, "USD", "year")
    rows = tagging.lines("<p>The base salary range is:</p><ul><li>Director: $297,400 - $381,300</li><li>Senior Director $305,800- $392,100</li></ul><p>Bonus of $5,000 to $9,000 a year</p>", heads=True)
    read = tagging.read_posting("Scientist", rows)
    assert read.pay[:4] == (297400, 392100, "USD", "year") and read.pay_lines == ("Director: $297,400 - $381,300", "Senior Director $305,800- $392,100")


def test_a_hiring_range_for_two_places_and_levels_is_one_span():
    rows = tagging.lines("<p><strong>The hiring range for Redwood City, CA:</strong></p><p>Director: $265,400 - $340,200</p><p>Senior Director $347,700- $445,800</p><p><strong>The hiring range for San Diego, CA:</strong></p><p>Director: $261,500- $335,300</p>", heads=True)
    assert tagging.pay_in(rows)[:2] == (261500, 445800) and len(tagging.read_posting("Director, Biology", rows).pay_lines) == 3


@pytest.mark.parametrize("line,want", [
    ("#LI-Hybrid", "hybrid"), ("#LI-HYBRID #LI-AB1", "hybrid"), ("#LI-Onsite", "onsite"), ("#LI-REMOTE", "remote"),
    ("This role is on-site five days a week.", "onsite"), ("Location: Onsite – Brisbane, CA", "onsite"), ("Ability to work on-site 5 days a week.", "onsite"),
    ("This is an onsite role at our Emeryville, California headquarters, where daily proximity matters.", "onsite"),
    ("Able to work in-person at our offices in South San Francisco", "onsite"), ("Position requires 100% on-site presence.", "onsite"),
    ("On-site 5 days per week is required with occasional weekend work.", "onsite"), ("*It is expected that all Internships are onsite five days a week.", "onsite"),
    ("Available for a full-time, 6-month co-op term onsite in San Francisco.", "onsite"),
    ("The role is based out of our Boston, MA location and requires regular in-person attendance.", "onsite"),
    ("Work a minimum of 3 days per week onsite in our Palo Alto office", "hybrid"), ("This is a hybrid position.", "hybrid"),
    ("This position is primarily based at our Salt Lake City, UT headquarters, with some hybrid flexibility.", "hybrid"),
    ("This is a remote position based in the United States with required periodic travel.", "remote"),
    ("San Diego (on-site)", "onsite"), ("San Diego - onsite", "onsite"), ("Available to work full-time, on-site in South San Francisco, starting January 2027", "onsite"), ("Our office policy has required in-office days 3x per week on Tuesday.", "hybrid"),
    ("Perks including on-site gym, onsite lunch, and commuter support", ""), ("Meals and snacks on-site", ""),
    ("Provide on-site services to one primary account and other customer sites as needed.", ""), ("Coordinate onsite pipette calibrations", ""),
    ("Some teams may require to be onsite 4-5 days per week and this will be discussed as part of the interview process.", ""),
    ("On-site day: live presentation of a technical problem you've worked on.", ""), ("The review process will involve in-person interviews.", ""),
    ("NGS library preparation, and hybrid capture technologies", ""), ("identity and secrets management across hybrid environments", ""),
    ("We will consider remote work for this position.", ""), ("This position is not remote.", ""), ("Provide remote support to sites.", ""),
])
def test_where_the_work_happens_is_read_from_a_line_about_the_job(line, want):
    assert tagging.work_in("Scientist", [(line, "")])[0] == want


def test_the_title_can_say_it_and_two_answers_are_no_answer():
    assert tagging.work_in("Research Associate (Onsite in Quincy, MA)", [])[0] == "onsite"
    assert tagging.work_in("Scientist", [("This role is on-site.", ""), ("This is a remote position.", "")]) == ("", "")
    assert tagging.work_in("Scientist", [("This role is on-site.", ""), ("#LI-Hybrid", "head")])[0] == "hybrid"


def test_facts_in_repeated_lines_and_headings_are_kept_but_not_the_companys_topics():
    visa, about = "We are unable to sponsor visas now or in the future.", "We are a genomics company working in immunology."
    rows = tagging.lines(f"<p>{about}</p><p><strong>Ph.D. in Chemistry required</strong></p><p>{visa}</p><p>The base salary for this position is $95,000.</p>", heads=True)
    read = tagging.read_posting("Scientist", rows, skip={about, visa})
    assert read.limits == [("sponsorship", visa)] and read.degree[:2] == ("phd", "Ph.D. in Chemistry required") and read.pay[0] == 95000
    assert {t.value for t in read.tags if t.facet == "discipline"} == set()


@pytest.mark.parametrize("line,want", [
    ("PhD with 5+ years, MS with 8+ years, or BS with 12+ years of experience", {"phd": 5, "masters": 8, "bachelors": 12}),
    ("Bachelor's degree and 14+ years, Master's degree and 10+ years, or PhD and 4+ years of industry experience", {"bachelors": 14, "masters": 10, "phd": 4}),
    ("5+ years of experience with a PhD, 8+ years with a Master's", {"phd": 5, "masters": 8}),
    ("BS/MS with 5-8 years or PhD with 2+ years of experience", {"bachelors": 5, "masters": 5, "phd": 2}),
    ("PhD, or MS with 6 years of experience", {"masters": 6}),
    ("BS or MS in biology with 5 years of experience", {"bachelors": 5, "masters": 5}),
    ("PhD in biology with 5+ years of experience, including 2+ years managing people", {"phd": 5}),
    ("PhD completed within the past 3 years", {}), ("PhD with up to 2 years of experience", {}), ("PhD with less than 4 years of experience", {}),
    ("Associate degree with 1 year of experience or Bachelor's degree", {"associate": 1}),
])
def test_years_go_with_their_own_degree(line, want):
    assert tagging.years_by_degree(line) == want


def test_the_years_shown_are_the_lowest_degrees_own():
    line = "PhD with 5+ years, MS with 8+ years, or BS with 12+ years of experience"
    read = tagging.read_posting("Scientist", [(line, "required")])
    assert read.degree[0] == "bachelors" and read.years == (12, line) and read.by_degree == {"phd": 5, "masters": 8, "bachelors": 12}


@pytest.mark.parametrize("line", ["PhD completed within the past 3 years of the start date, with research experience", "Dr. Lee has over 10 years of experience in industry",
                                  "Up to 2 years of postdoctoral experience", "No more than 5 years of experience since your PhD"])
def test_years_that_are_not_asked_for_are_left_out(line):
    assert tagging.read_posting("Scientist", [(line, "")]).years is None


def test_every_accepted_field_is_kept_even_when_the_job_is_about_it_too():
    rows = [("PhD in Toxicology, Pharmacology, Molecular Biology or a related field", "required"), ("Lead toxicology studies.", ""), ("Toxicology reports.", "")]
    read = tagging.read_posting("Head of Investigative Toxicology", rows)
    assert {t.value for t in read.tags if t.facet == "studies"} == {"toxicology", "pharmacology", "molecular_biology"}
    assert "toxicology" in {t.value for t in read.tags if t.facet == "discipline"}


@pytest.mark.parametrize("html,skill,want", [
    ("<h3>Education and Experience</h3><ul><li>Experience with Python</li></ul>", "python", "required"),
    ("<h3>Essential</h3><ul><li>Experience with Python</li></ul>", "python", "required"),
    ("<h3>What you should have</h3><ul><li>Experience with Python</li></ul>", "python", "required"),
    ("<h3>Requirements</h3><ul><li>Experience with Python; Docker is a plus</li></ul>", "python", "required"),
    ("<h3>Requirements</h3><ul><li>Experience with Python; Docker is a plus</li></ul>", "docker", "preferred"),
    ("<h3>Requirements</h3><ul><li>Experience with Python, R, and MATLAB is a plus</li></ul>", "python", "preferred"),
    ("<h3>Requirements</h3><ul><li>Bachelor's degree plus 5 years of experience with Python</li></ul>", "python", "required"),
    ("<h3>Pluses</h3><ul><li>Python</li></ul>", "python", "preferred"),
])
def test_required_or_optional_is_judged_part_by_part(html, skill, want):
    read = tagging.read_posting("Scientist", tagging.lines(html))
    assert next(t.strength for t in read.tags if t.value == skill) == want


def test_plus_five_years_does_not_hide_the_degree():
    read = tagging.read_posting("Scientist", [("Bachelor's degree in biology plus 5 years of experience", "required")])
    assert read.degree[0] == "bachelors" and read.years[0] == 5


def board(jobs):
    return lambda url, body=None: {"jobs": jobs}


def gh(i, title="Research Scientist, Genomics", content="<p>Study genomics. Genomics work.</p>", **kw):
    return {"id": i, "title": title, "absolute_url": f"https://boards.greenhouse.io/x/jobs/{i}", "location": {"name": "Boston, MA"}, "content": content, **kw}


def test_the_employers_own_pay_ranges_are_used():
    pay = [{"min_cents": 16000000, "max_cents": 22400000, "currency_type": "USD", "title": "Per Year Salary Range"}]
    seen = []
    rec = sources.read_board(lambda url, body=None: seen.append(url) or {"jobs": [gh(1, pay_input_ranges=pay)]}, "greenhouse", "x", "X", "2026-12-23")[0][0]
    assert "pay_transparency=true" in seen[0] and (rec["pay_min"], rec["pay_max"], rec["pay_period"]) == (160000, 224000, "year")
    two = [*pay, {"min_cents": 10000000, "max_cents": 15000000, "currency_type": "USD", "title": "Boston"}]
    rec = sources.read_board(board([gh(1, pay_input_ranges=two)]), "greenhouse", "x", "X", "2026-12-23")[0][0]
    assert (rec["pay_min"], rec["pay_max"]) == (100000, 224000) and rec["facts"]["pay_spans"] is True
    hourly = [{"min_cents": 2500, "max_cents": 3500, "currency_type": "USD", "title": "Pay"}]
    assert sources.read_board(board([gh(1, pay_input_ranges=hourly)]), "greenhouse", "x", "X", "2026-12-23")[0][0]["pay_period"] == "hour"
    odd = [{"min_cents": None, "max_cents": 0, "currency_type": "USD"}]
    assert sources.read_board(board([gh(1, pay_input_ranges=odd)]), "greenhouse", "x", "X", "2026-12-23")[0][0]["pay_max"] is None


def test_headings_are_not_in_the_text_we_keep_or_the_summary():
    rec = sources.read_board(board([gh(1, content="<h3>A long heading about our Genomics work here today</h3><p>Study genomics with a team of scientists who love it here.</p><p>Genomics.</p>")]), "greenhouse", "x", "X", "2026-12-23")[0][0]
    assert "A long heading" not in rec["body"] and rec["summary"].startswith("Study genomics")


def test_the_match_uses_the_years_for_the_persons_own_degree():
    from gambit.opportunities import match, profile
    line = "PhD with 5+ years, MS with 8+ years, or BS with 12+ years of experience"
    o = {"source": "greenhouse", "type": "research_position", "title": "Scientist", "tags": [], "facts": {"degree": {"least": "bachelors", "quote": line, "firm": True}, "years": {"least": 12, "quote": line}, "years_by_degree": {"phd": 5, "masters": 8, "bachelors": 12}}}
    words = lambda degree: next(c.words for c in match.compare(o, profile.Profile(skills={"python": "x"}, degree=degree)).checks if c.kind == "years")  # noqa: E731
    assert words("phd").startswith("Asks for 5 or more years of experience with a PhD") and words("masters").startswith("Asks for 8") and words("").startswith("Asks for 12")
    assert words("associate").startswith("Asks for 12")
