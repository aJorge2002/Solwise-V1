"""The opportunity catalogue: what each source becomes, and what happens when a source changes, fails or goes quiet."""

from __future__ import annotations

import pytest
from opportunity_fixtures import SCIENTIST, FakeHttp, build, gh_job, grant, smart_job

from gambit.opportunities import sync
from gambit.opportunities.catalog import Catalog, CatalogMissing, status_on


@pytest.fixture
def made(tmp_path):
    return build(tmp_path / "opportunities.db")


def by_title(cat, title):
    return next(o for o in cat.all() if o["title"].startswith(title))


def tagset(o, facet):
    return {t["value"] for t in o["tags"] if t["facet"] == facet}


def test_every_source_lands_with_its_official_link(made):
    cat, report, _ = made
    rows = cat.all()
    assert len(rows) == 8 and all(r.ok for r in report)
    assert all(o["url"].startswith("https://") and o["source"] and o["org"] for o in rows)
    assert not any(o["title"] in ("Accountant", "Scientist") for o in rows)   # not science; not listed by the employer


def test_the_office_jobs_left_out_are_counted(made):
    _, report, _ = made
    assert next(r for r in report if r.unit == "greenhouse:westbridge").skipped == 1


def test_a_general_software_job_is_kept_only_when_its_own_words_are_science(tmp_path):
    http = FakeHttp()
    http.greenhouse["jobs"] += [gh_job(4, "Software Engineer", "<p>Run our payroll and badge systems.</p>", dept="Engineering"),
                                gh_job(5, "Software Engineer, Pipelines", "<p>Build genomics pipelines.</p><p>You will own genomics data tools.</p>", dept="Engineering")]
    cat, report, _ = build(tmp_path / "o.db", http)
    names = [o["title"] for o in cat.all()]
    assert "Software Engineer, Pipelines" in names and "Software Engineer" not in names
    assert next(r for r in report if r.unit == "greenhouse:westbridge").skipped == 2


def test_the_same_job_posted_for_two_places_is_one_record(tmp_path):
    http = FakeHttp()
    http.greenhouse["jobs"].append(gh_job(7, "Senior Scientist, Genomics", SCIENTIST, "Boston, MA"))
    cat, _, _ = build(tmp_path / "o.db", http)
    rows = [o for o in cat.all() if o["title"] == "Senior Scientist, Genomics"]
    assert len(rows) == 1 and rows[0]["states"] == ["CA", "MA"] and rows[0]["place"] == "San Diego, CA; Boston, MA"
    assert [x["url"] for x in rows[0]["facts"]["also"]] == ["https://job-boards.greenhouse.io/westbridge/jobs/7"]
    http.greenhouse["jobs"][1]["content"] = "changed"   # the two no longer say the same thing: two records, nothing lost
    build(cat.path, http, today="2026-12-24")
    assert len([o for o in cat.all() if o["title"] == "Senior Scientist, Genomics" and not o["gone_at"]]) == 2


def test_nearly_the_same_job_is_merged_and_pay_that_differs_is_said(tmp_path):
    http = FakeHttp()
    long = SCIENTIST + "".join(f"<p>You will run experiment number {i} with the genomics team.</p>" for i in range(12))
    http.greenhouse["jobs"] = [gh_job(1, "Scientist, Genomics", long + "<p>The salary range is $100,000 - $120,000.</p>", "San Diego, CA"),
                               gh_job(2, "Scientist, Genomics", long + "<p>The salary range is $140,000 - $160,000.</p>", "Remote"),
                               gh_job(3, "Scientist, Genomics", "<h3>Role</h3><p>A quite different genomics job.</p><p>Genomics of plants.</p>", "Boston, MA")]
    cat, _, _ = build(tmp_path / "o.db", http)
    rows = [o for o in cat.all() if o["title"] == "Scientist, Genomics"]
    assert len(rows) == 2
    first = next(o for o in rows if "San Diego" in o["place"])
    assert first["facts"]["works"] == ["remote"] and ("work", "remote") in set(cat.facets_of(first["id"]))   # offered remotely too, so a remote search finds it
    assert first["pay_max"] == 120000 and first["facts"]["pay_varies"] is True and first["facts"]["also"][0]["pay"] == [140000, 160000, "USD", "year"]


def test_a_job_keeps_place_pay_and_level(made):
    o = by_title(made[0], "Computational Biology Intern")
    assert (o["type"], o["work"], o["states"]) == ("internship", "remote", ["CA"])
    assert (o["pay_min"], o["pay_max"], o["pay_period"]) == (30, 42, "hour")
    assert tagset(o, "career") == {"undergraduate", "graduate"} and tagset(o, "applicant") == {"individual"}
    assert o["deadline"] == "" and o["facts"]["degree"]["least"] == "none"


def test_structured_fields_win_over_reading_the_text(made):
    o = by_title(made[0], "Machine Learning Engineer")
    assert (o["work"], o["pay_min"], o["pay_max"], o["pay_period"]) == ("hybrid", 150000, 190000, "year")
    assert by_title(made[0], "Research Associate")["pay_max"] == 85000


def test_a_grant_never_reads_as_pay_and_says_who_applies(made):
    o = by_title(made[0], "Computational Genomics Research")
    assert o["type"] == "grant" and o["pay_max"] is None and o["award_max"] == 250000
    assert tagset(o, "applicant") == {"university"} and o["facts"]["through_institution"] is True
    prize = by_title(made[0], "Open Science Prize")
    assert prize["type"] == "challenge" and prize["facts"]["through_institution"] is False
    assert by_title(made[0], "Predoctoral")["type"] == "fellowship" and tagset(by_title(made[0], "Predoctoral"), "career") == {"graduate"}


def test_a_staff_member_is_never_shown_as_the_organization(made):
    assert {o["org"] for o in made[0].all() if o["source"] == "grants_gov"} == {"National Institutes of Health"}


def test_clinical_trial_not_allowed_is_not_clinical_research(tmp_path):
    http = FakeHttp()
    http.grants = [grant(1, "Gene Tools (R01 Clinical Trial Not Allowed)", "<p>Clinical Trial Not Allowed.</p><p>Genetics tools.</p>"),
                   grant(2, "Heart Study (U01 Clinical Trial Required)", "<p>One trial of a new device.</p>")]
    cat, _, _ = build(tmp_path / "o.db", http, sources="grants_gov")
    assert "clinical_research" not in tagset(by_title(cat, "Gene Tools"), "discipline")
    assert "clinical_research" in tagset(by_title(cat, "Heart Study"), "discipline")
    assert by_title(cat, "Gene Tools")["title"].endswith("(R01 Clinical Trial Not Allowed)")   # shown as published


def test_unrestricted_never_becomes_a_person_can_apply(tmp_path):
    http = FakeHttp()
    http.grants = [grant(1, "Economics Program", "<p>Research.</p>", who=("99",), applicantEligibilityDesc=""),
                   grant(2, "Duck Grants", "<p>Research.</p>", who=("99",), applicantEligibilityDesc="<p>No restrictions. Any entity or individual may apply for an award.</p>"),
                   grant(3, "Undergraduate Research Sites (REU)", "<p>Sites host students.</p>")]
    cat, _, _ = build(tmp_path / "o.db", http, sources="grants_gov")
    open_to_any = by_title(cat, "Economics")
    assert "individual" not in tagset(open_to_any, "applicant") and open_to_any["facts"]["through_institution"] is False
    assert "individual" in tagset(by_title(cat, "Duck Grants"), "applicant")
    # the level says who the sites take; that a university has to apply is said beside it, and first
    sites = by_title(cat, "Undergraduate Research Sites")
    assert tagset(sites, "career") == {"undergraduate"} and sites["facts"]["award"]["submits"] == "university" and "individual" not in tagset(sites, "applicant")


@pytest.mark.parametrize("words,person", [
    # UX audit 1, finding 1: real notices where the first rule wrongly said a person can apply
    ("Individuals are eligible to serve as the PD/PI if they have never been an independent PD/PI.", False),
    ("For REU Site proposals, a single individual may be designated as the Principal Investigator.", False),
    ("However, an individual may serve as senior personnel on any number of FEC proposals or awards.", False),
    ("Any individual with the skills, knowledge, and resources is invited to work with his/her organization to develop an application.", False),
    ("Individuals are not eligible to apply.", False), ("Eligible applicants are individuals as legal entities (such as sole proprietorships).", False),
    ("Eligible applicants may be institutions of higher education, commercial organizations, individuals, and state governments.", True),
    ("Any entity or individual may apply for an award under this announcement.", True), ("Individuals may apply.", True),
])
def test_only_words_that_name_individuals_as_applicants_count(tmp_path, words, person):
    http = FakeHttp()
    http.grants = [grant(1, "A Program", "<p>Research.</p>", who=("23",), applicantEligibilityDesc=f"<p>{words}</p>")]
    cat, _, _ = build(tmp_path / "o.db", http, sources="grants_gov")
    assert ("individual" in tagset(by_title(cat, "A Program"), "applicant")) is person


def test_the_company_description_does_not_tag_every_job(tmp_path):
    http = FakeHttp()
    http.greenhouse["jobs"][2] |= {"title": "Laboratory Technician", "departments": [{"name": "Operations"}]}
    cat, _, _ = build(tmp_path / "o.db", http)
    assert "genomics" not in tagset(by_title(cat, "Laboratory Technician"), "discipline")


def test_a_second_run_changes_nothing_and_reads_no_grant_again(made):
    cat, _, http = made
    http.calls.clear()
    before = cat.all()
    sync.run(cat, http, today="2026-12-23", boards=(("greenhouse", "westbridge", "Westbridge Test Bio"),))
    assert [o["id"] for o in cat.all()] == [o["id"] for o in before]
    assert not any("fetchOpportunity" in c for c in http.calls) and cat.revisions(before[0]["id"]) == []


def test_a_removed_posting_closes_and_a_moved_deadline_is_recorded(made):
    cat, _, http = made
    gone = by_title(cat, "Senior Scientist")["id"]
    moved = by_title(cat, "Computational Genomics Research")["id"]
    http.greenhouse["jobs"].pop(1)
    http.grants[0][0]["closeDate"] = "04/01/2099"
    build(cat.path, http, today="2026-12-24")
    assert status_on(cat.get(gone), "2026-12-24") == "closed"
    assert cat.get(moved)["deadline"] == "2099-04-01"
    assert [(r["field"], r["old"], r["new"]) for r in cat.revisions(moved)] == [("deadline", "2099-03-05", "2099-04-01")]


def test_one_source_down_closes_nothing_and_stops_nobody(made):
    cat, _, http = made
    http.down = {"greenhouse"}
    _, report, _ = build(cat.path, http, today="2026-12-24")
    assert [r.unit for r in report if not r.ok] == ["greenhouse:westbridge"] and "503" in next(r for r in report if not r.ok).message
    o = by_title(cat, "Senior Scientist")
    assert status_on(o, "2026-12-24") == "open" and status_on(o, "2027-01-15") == "unconfirmed"


def test_a_board_that_suddenly_answers_empty_closes_nothing(made):
    cat, _, http = made
    http.greenhouse["jobs"] = []
    _, report, _ = build(cat.path, http, today="2026-12-24")
    assert not next(r for r in report if r.unit == "greenhouse:westbridge").ok
    assert status_on(by_title(cat, "Senior Scientist"), "2026-12-24") == "open"


def test_a_bad_record_is_skipped_not_fatal(tmp_path):
    http = FakeHttp()
    http.greenhouse["jobs"].insert(0, {"id": 9, "title": None})
    cat, report, _ = build(tmp_path / "o.db", http)
    assert next(r for r in report if r.unit == "greenhouse:westbridge").bad == 1 and len(cat.all()) == 8


def test_statuses(made):
    cat = made[0]
    grant = by_title(cat, "Computational Genomics Research")
    assert status_on(grant, "2026-12-23") == "open" and status_on(grant, "2099-03-06") == "closed"
    assert status_on(by_title(cat, "Future Brain"), "2026-12-23") == "forecast"


def test_a_link_that_is_not_the_sources_own_is_refused(tmp_path):
    http = FakeHttp()
    http.greenhouse["jobs"][0]["absolute_url"] = "javascript:alert(1)"
    cat, report, _ = build(tmp_path / "o.db", http)
    assert next(r for r in report if r.unit == "greenhouse:westbridge").bad == 1


def test_reading_a_missing_catalogue_never_creates_one(tmp_path):
    with pytest.raises(CatalogMissing):
        Catalog.reader(tmp_path / "none.db")
    assert not (tmp_path / "none.db").exists()


# ---- SmartRecruiters: a list, then one request for each science posting

SMART_BOARD = (("smartrecruiters", "TestLab", "Test Particle Lab"),)


def smart(path, http, today="2026-12-23"):
    from gambit.opportunities import sync as s
    cat = Catalog(path)
    return cat, s.run(cat, http, today=today, boards=SMART_BOARD, only="boards")


def test_a_smartrecruiters_posting_keeps_its_structured_level_pay_and_closing_date(tmp_path):
    cat, report = smart(tmp_path / "o.db", FakeHttp())
    o = by_title(cat, "Technical Student")
    assert (o["type"], o["org"], o["states"], o["deadline"]) == ("internship", "Test Particle Lab", ["intl"], "2027-01-24")
    assert (o["pay_min"], o["pay_max"], o["pay_currency"], o["pay_period"]) == (3000, 3400, "CHF", "month")
    assert tagset(o, "career") >= {"undergraduate"} and "physics" in tagset(o, "discipline") and "genomics" not in tagset(o, "discipline")
    lab = by_title(cat, "Lab Analyst")
    assert tagset(lab, "career") == {"entry"} and lab["states"] == ["CA"]
    assert (report[0].listed, report[0].kept, report[0].skipped) == (3, 2, 1)


def test_the_employers_own_blurb_is_remembered_between_runs(tmp_path):
    http = FakeHttp()
    blurb = "<p>Test Particle Lab serves genomics and genomics customers.</p><p>Genomics is what our customers do.</p>"
    http.smart = [smart_job(600 + i, f"Lab Analyst {i}", "entry_level", ("San Diego", "CA", "us"), blurb + f"<p>Chemistry task {i}.</p><p>More chemistry {i}.</p>", "<p>Care.</p>", "") for i in range(6)]
    cat, _ = smart(tmp_path / "o.db", http)
    assert all("genomics" not in tagset(o, "discipline") and "chemistry" in tagset(o, "discipline") for o in cat.all())
    http.smart.append(smart_job(700, "Lab Analyst Night", "entry_level", ("San Diego", "CA", "us"), blurb + "<p>Chemistry at night.</p><p>Chemistry.</p>", "", ""))
    smart(cat.path, http, "2026-12-24")   # one new posting alone cannot show what is shared
    assert "genomics" not in tagset(by_title(cat, "Lab Analyst Night"), "discipline")


def test_what_was_left_out_is_not_fetched_every_day(tmp_path):
    http = FakeHttp()
    http.smart = [smart_job(800, "Software Engineer", "associate", text="<p>Run the payroll system.</p>", needs="", more="")]
    cat, report = smart(tmp_path / "o.db", http)
    assert (report[0].kept, report[0].skipped) == (0, 1)
    http.calls.clear()
    smart(cat.path, http, "2026-12-24")
    assert [c for c in http.calls if "/postings/" in c] == []


def test_a_place_is_said_once(tmp_path):
    http = FakeHttp()
    http.smart = [smart_job(900, "Lab Analyst", "entry_level", ("Geneva", "GENEVA", "ch")), smart_job(901, "Lab Analyst West", "entry_level", ("San Diego", "CA", "us"))]
    cat, _ = smart(tmp_path / "o.db", http)
    assert {o["place"] for o in cat.all()} == {"Geneva, Switzerland", "San Diego, CA"}


def test_only_new_or_changed_postings_are_read_again(tmp_path):
    http = FakeHttp()
    cat, _ = smart(tmp_path / "o.db", http)
    http.calls.clear()
    smart(cat.path, http, "2026-12-24")
    assert [c for c in http.calls if "/postings/" in c] == []
    http.smart[0][0]["releasedDate"] = "2026-12-24T09:00:00Z"
    http.smart.pop(2)
    smart(cat.path, http, "2026-12-25")
    assert len([c for c in http.calls if "/postings/" in c]) == 1
    assert status_on(by_title(cat, "Lab Analyst"), "2026-12-25") == "closed" and status_on(by_title(cat, "Technical Student"), "2026-12-25") == "open"


def test_a_list_cut_short_closes_nothing(tmp_path):
    http = FakeHttp()
    cat, _ = smart(tmp_path / "o.db", http)

    def cut(url, body=None):
        if "/postings?" in url and "offset=0" not in url:
            return {"totalFound": 3, "content": []}
        return http(url, body)
    _, report = smart(cat.path, cut, "2026-12-24")
    assert not report[0].ok and status_on(by_title(cat, "Lab Analyst"), "2026-12-24") == "open"


# ---- science audit 1: who may apply, and by when

def one(tmp_path, title, desc="<p>Research.</p>", *, agency="HHS-NIH11", name="National Institutes of Health", number="PAR-26-040", close="05/07/2028", status="posted", **kw):
    http = FakeHttp()
    row, whole = grant(1, title, desc, close=close, status=status, **kw)
    row |= {"agencyCode": agency, "number": number}
    http.grants = [(row, whole)]
    cat, _, _ = build(tmp_path / "o.db", http, sources="grants_gov")
    return cat.all()[0]


def test_an_nsf_postdoctoral_fellowship_is_the_persons_own_application(tmp_path):
    o = one(tmp_path, "Postdoctoral Research Fellowships in Biology (PRFB)", "<p>Proposals must be submitted by the individual, not the host institution.</p>", agency="NSF", number="24-593", who=("99",))
    assert o["type"] == "fellowship" and "individual" in tagset(o, "applicant") and tagset(o, "career") == {"postdoctoral"}
    assert o["facts"]["award"]["submits"] == "person" and "permanent resident" in o["facts"]["award"]["citizen"]


def test_a_university_award_is_not_shown_as_a_students_fellowship(tmp_path):
    o = one(tmp_path, "EPSCoR Graduate Fellowship Program (EGFP)", agency="NSF", number="25-1", who=("99",))
    assert o["type"] == "training" and tagset(o, "career") == set() and o["facts"]["award"]["submits"] == "university"


def test_f99_is_for_phd_students_and_k_awards_are_for_faculty(tmp_path):
    assert tagset(one(tmp_path, "Predoctoral to Postdoctoral Transition Award (Parent F99/K00)"), "career") == {"graduate"}
    k = one(tmp_path / "k", "Mentored Research Scientist Development Award (Parent K01)")
    assert k["type"] == "career_award" and tagset(k, "career") == {"postdoctoral", "faculty"}


def test_a_notice_with_several_due_dates_says_when_it_ends_not_when_it_closes(tmp_path):
    from gambit.web import discover_view as view
    o = one(tmp_path, "Individual Predoctoral Fellowship (Parent F31)")
    assert view.closes(o, "2026-12-23") == ("Notice ends May 7, 2028, several due dates a year", False) and o["facts"]["usual_dates"].startswith("April 8")
    once = one(tmp_path / "r", "Brain Tools (R01)", number="RFA-NS-27-001")
    assert view.closes(once, "2026-12-23")[0] == "Notice ends May 7, 2028, with earlier due dates possible"   # two years long: not one due date (science audit 2, N9)
    short = one(tmp_path / "q", "Brain Tools (R01)", number="RFA-NS-27-001", close="03/05/2027")
    assert view.closes(short, "2026-12-23")[0] == "Closes Mar 5, 2027"
    step = one(tmp_path / "w", "Space Tools", "<p>Mandatory preliminary proposals are due on or before December 9, 2026, and the deadline for full proposals is March 5, 2027.</p>", number="N-1", close="03/05/2027")
    assert view.closes(step, "2026-12-23")[0] == "A required first step was due Dec 9, 2026" and view.closes(step, "2026-12-01")[0] == "First step due Dec 9, 2026, then closes Mar 5, 2027"


def test_a_forecast_shows_its_estimate_and_says_when_that_has_passed(tmp_path):
    from gambit.web import discover_view as view
    from gambit.opportunities import prepare, profile
    today = "2026-12-23"
    plan = lambda name, opens, due: one(tmp_path / name, "A Forecast (R01)", close="", status="forecasted", estSynopsisPostingDate=opens, estApplicationResponseDate=due)  # noqa: E731
    # NIH's own P50 forecast: planned to open Nov 9 and due Jan 11. The page used to say "expected around Jan 11" (science audit 2, N1)
    soon = plan("s", "Feb 09, 2027 12:00:00 AM EST", "Jun 03, 2027 12:00:00 AM EDT")
    assert (soon["facts"]["opens"], soon["facts"]["due"]) == ("2027-02-09", "2027-06-03")
    assert view.forecast_words(soon, today) == "Announced, not open yet. Planned to open about Feb 9, 2027 and to close about Jun 3, 2027. Both days can change"
    late = view.forecast_words(plan("a", "Nov 09, 2026 12:00:00 AM EST", "Jan 11, 2027 12:00:00 AM EST"), today)
    assert "planned to open about Nov 9, 2026, which has passed" in late and "due about Jan 11, 2027" in late
    assert "has passed without it opening" in view.forecast_words(plan("b", "Jan 03, 2023 12:00:00 AM EST", "Apr 03, 2023 12:00:00 AM EDT"), today)
    assert view.forecast_words(plan("c", "Feb 09, 2027 12:00:00 AM EST", ""), today) == "Announced, not open yet. Planned to open about Feb 9, 2027. The day can change" and view.forecast_words(plan("d", "", ""), today) == "Announced, not open yet"
    said = " ".join(s["words"] for s in prepare.checklist(soon, profile.Profile()))
    assert "not open yet" in said and "no closing date" not in said.lower()


def test_one_applicant_notices_are_marked_and_odd_amounts_are_not_shown(tmp_path):
    from gambit.web import discover_view as view
    o = one(tmp_path, "Single Source: Continued Development of a Data Resource", awardCeiling="1000000000")
    assert o["facts"]["closed_to"]["kind"] == "one" and view.pay(o) == ""
    assert view.pay(one(tmp_path / "b", "Small Thing", awardCeiling="6")) == ""


def test_a_citizenship_rule_in_the_text_is_kept(tmp_path):
    o = one(tmp_path, "A Program", "<p>Applicants must be U.S. citizens, nationals or permanent residents.</p>")
    assert o["facts"]["limits"] == [{"kind": "citizen", "quote": "Applicants must be U.S. citizens, nationals or permanent residents."}]


@pytest.mark.parametrize("title,desc,kept", [
    ("Partnership Agreement", "<p>AFRL is conducting a sources sought/market survey to gauge the interest in research topics.</p>", False), ("STARBASE", "<p>This is a Request for Information (RFI) only.</p>", False),
    ("Outreach and Invitation for Response", "<p>Issued solely for information and planning purposes and does not constitute a solicitation.</p>", False), ("Ethics of Genomics", "<p>This forecast is not a solicitation for applications. It gives potential applicants time.</p>", True)])
def test_a_request_for_information_is_not_an_opportunity(tmp_path, title, desc, kept):   # science audit 2, N16
    http = FakeHttp()
    http.grants = [grant(1, title, desc), grant(2, "Brain Tools (R01)", "<p>Neuroscience.</p>")]
    assert (title in {o["title"] for o in build(tmp_path / "o.db", http, sources="grants_gov")[0].all()}) is kept


def test_an_nih_row_names_the_institute_when_the_title_does(tmp_path):
    from gambit.web import discover_view as view
    o = one(tmp_path, "NIAID Career Transition Award (K22)")
    assert o["facts"]["institute"] == "NIAID" and view.row({**o, "status": "open"}, "2026-12-23", (), "")["org"] == "National Institutes of Health (NIAID)"
