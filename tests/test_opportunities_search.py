"""Finding opportunities: what a sentence becomes, what filters mean, what a résumé adds, and what is never claimed."""

from __future__ import annotations

from dataclasses import replace

import pytest
from opportunity_fixtures import build

from gambit.opportunities import match, profile, query, search
from gambit.opportunities.search import Ask

TODAY = "2026-12-23"
RESUME = ("ALEX TEST\nEducation\nB.S. in Business Administration, Fresno Test University, expected May 2028\n"
          "Experience\n- Built machine learning models in Python and PyTorch for a class project.\n- Coursework in linear algebra.\n")


@pytest.fixture(scope="module")
def cat(tmp_path_factory):
    return build(tmp_path_factory.mktemp("cat") / "opportunities.db")[0]


def ask(**kw):
    filters = {k: tuple(v) for k, v in kw.pop("filters", {}).items()}
    return Ask(filters=filters, about=tuple(kw.pop("about", ())), **kw)


def titles(found):
    return [o["title"] for o in found.rows]


# ---- reading a sentence

def test_a_sentence_becomes_parts_the_user_can_remove(cat):
    got = query.read("Find paid computational biology internships in California that accept undergraduates with Python experience, preferably remote",
                     places=search.index(cat).places)
    assert got.about == ("computational_biology", "python")
    assert got.filters == {"type": ("internship",), "career": ("undergraduate",), "state": ("CA",)}
    assert got.paid is True and got.prefer == ("remote",) and "work" not in got.filters and got.words == ""


@pytest.mark.parametrize("text,filters", [
    ("remote genomics jobs", {"work": ("remote",), "type": ("internship", "postdoc", "research_position")}),
    ("neuroscience fellowships for graduate students", {"type": ("fellowship",), "career": ("graduate",)}),
    ("funding for computational drug discovery", {"type": ("career_award", "challenge", "contract", "fellowship", "grant", "training")}),
    ("genomics grants in California", {"type": ("grant", "training"), "state": ("CA",)}),
    # a job title means jobs; its words order results and never empty the list (2026-12-23 benchmark)
    ("CRISPR scientist", {"type": ("internship", "postdoc", "research_position")}),
    ("research associate cell culture", {"type": ("internship", "postdoc", "research_position")}),
])
def test_plain_words_map_to_filters(text, filters):
    assert query.read(text).filters == filters


def test_a_region_is_its_cities_not_the_whole_state(cat):
    got = query.read("genomics in Southern California")
    assert got.place == "Southern California" and "state" not in got.filters
    rows = search.run(cat, ask(place="Southern California"), TODAY).rows
    assert rows and all("San Diego" in o["place"] for o in rows)   # Fresno and Boston are not
    assert "San Diego" in query.region_note("Southern California") and query.region_note("Fresno") == ""


@pytest.mark.parametrize("text,words", [("funding for computational drug discovery", ""), ("research associate cell culture", ""), ("CRISPR scientist", ""), ("zebrafish engineer", "zebrafish")])
def test_loose_words_order_results_but_are_not_demanded(text, words):
    assert query.read(text).words == words


def test_the_words_typed_put_the_closest_title_first(cat):
    base = ask(about=["genomics"])
    from dataclasses import replace
    assert titles(search.run(cat, replace(base, text="senior scientist genomics"), TODAY))[0] == "Senior Scientist, Genomics"
    assert titles(search.run(cat, replace(base, text="genomics research R01"), TODAY))[0].startswith("Computational Genomics Research")
    assert search.run(cat, replace(base, text="senior scientist genomics"), TODAY).total == search.run(cat, base, TODAY).total


def test_a_city_with_no_posting_is_still_a_place_and_a_word_nobody_knows_is_not(cat):
    """Changed on 2026-12-23: a known town was read as a loose word, so "jobs in oakland ca" listed 163 jobs elsewhere (re-test 5)."""
    places = search.index(cat).places
    assert query.read("genomics in San Diego", places=places).place == "San Diego"
    unknown = query.read("genomics in Springfield", places=places)
    assert unknown.place == "Springfield" and unknown.words == ""
    made_up = query.read("genomics in Zorbville", places=places)
    assert made_up.place == "" and made_up.words == "zorbville"


def test_words_it_does_not_know_stay_as_words():
    assert query.read("zebrafish neuroscience").words == "zebrafish"
    assert query.read("Find research opportunities").words == ""


@pytest.mark.parametrize("text", ["grants I can apply for", "grants for individuals", "grant for a person", "funding open to individuals"])
def test_asking_for_funding_a_person_can_get_means_who_can_apply(text):
    assert query.read(text).filters["applicant"] == ("individual",)


def test_leaving_something_out_is_said_not_turned_round(cat):
    got = query.read("genomics internships not in California", places=search.index(cat).places)
    assert "state" not in got.filters and got.words == "" and got.not_state == ("CA",) and got.notes == ()
    assert query.read("genomics roles that do not require a PhD").no_phd is True


def test_everyday_verbs_are_not_search_words():
    got = query.read("paid internships that take undergraduates and are hiring now")
    assert got.words == "" and got.filters == {"type": ("internship",), "career": ("undergraduate",)} and got.paid


def test_what_no_source_covers_is_said():
    assert "research requests" in query.read("research requests involving genomics").not_covered


def test_does_not_need_a_phd():
    got = query.read("genomics roles that do not require a PhD")
    assert got.no_phd is True and got.words == ""


# ---- searching

def test_every_topic_typed_must_be_there(cat):
    assert titles(search.run(cat, ask(about=["computational_biology", "python"]), TODAY)) == ["Computational Biology Intern"]
    none = search.run(cat, ask(about=["pcr", "docker"]), TODAY)
    assert none.total == 0 and none.any_topic == 2   # offered, never swapped in silently


def test_a_search_that_is_too_tight_always_has_a_way_out(cat):
    # no single change helps here: two parts are each impossible together with the rest
    tight = ask(about=["genomics"], words="zebrafish", filters={"type": ["internship"], "work": ["onsite"]}, paid=True)
    assert search.run(cat, tight, TODAY).total == 0
    ways = search.wider(cat, tight, TODAY)
    assert ways and all(search.run(cat, w.ask, TODAY).total == w.count > 0 for w in ways)
    assert ways[-1].words == "Only Genomics"
    subject = search.wider(cat, ask(about=["pcr"], filters={"type": ["fellowship"]}), TODAY)
    assert "Any subject" in [w.words for w in subject]


def test_words_no_posting_has_are_named(cat):
    assert search.unknown_words(cat, "zebrafish crispr") == ["zebrafish"]
    assert search.unknown_words(cat, "") == []


def test_one_filter_is_either_two_filters_are_both(cat):
    either = search.run(cat, ask(filters={"type": ["internship", "fellowship"]}), TODAY)
    assert either.total == 2
    both = search.run(cat, ask(filters={"type": ["internship", "fellowship"], "work": ["remote"]}), TODAY)
    assert titles(both) == ["Computational Biology Intern"]


def test_counts_beside_a_filter_are_what_pressing_it_gives(cat):
    base = ask(filters={"type": ["internship"]})
    found = search.run(cat, base, TODAY)
    for facet, options in found.facets.items():
        for option in options:
            chosen = {**base.filters, facet: tuple({*base.filters.get(facet, ()), option.value})} if facet != "type" else {"type": (option.value,)}
            assert search.run(cat, Ask(filters=chosen), TODAY).total >= option.count > 0
            if facet != "type":
                assert search.run(cat, Ask(filters=chosen), TODAY).total == option.count


def test_not_stated_is_counted_and_shown_only_when_asked(cat):
    found = search.run(cat, ask(filters={"work": ["onsite"]}), TODAY)
    assert titles(found) == ["Research Associate"] and found.unstated > 0
    wider = search.run(cat, ask(filters={"work": ["onsite"]}, unstated=True), TODAY)
    assert wider.total == found.total + found.unstated and wider.rows[0]["title"] == "Research Associate"
    assert "Computational Biology Intern" not in titles(wider)   # it says remote, which is not on site


def test_paid_means_the_posting_states_it(cat):
    found = search.run(cat, ask(paid=True, filters={"type": ["research_position"]}), TODAY)
    assert "Senior Scientist, Genomics" not in titles(found) and found.unstated == 1


def test_no_phd_leaves_out_only_postings_that_ask_for_one(cat):
    kept = titles(search.run(cat, ask(no_phd=True), TODAY))
    assert "Senior Scientist, Genomics" not in kept and "Computational Biology Intern" in kept


def test_words_are_all_needed_and_punctuation_is_safe(cat):
    assert titles(search.run(cat, ask(words="crispr genomics"), TODAY)) == ["Senior Scientist, Genomics"]
    for hostile in ('"', "a OR b", "NEAR(", "title:x*", "'; DROP TABLE words; --", "ünïcode"):
        search.run(cat, ask(words=hostile), TODAY)
    assert search.run(cat, ask(words="zebrafish"), TODAY).total == 0


def test_what_does_not_state_it_always_comes_after_what_does(cat, me):
    for sort in ("relevance", "newest", "deadline", "fit"):
        found = search.run(cat, ask(paid=True, unstated=True, sort=sort), TODAY, me)
        marks = [o["unstated"] for o in found.rows]
        assert marks == sorted(marks) and any(marks)


def test_one_organization_at_a_time(cat):
    found = search.run(cat, ask(org="Westbridge Test Bio"), TODAY)
    assert found.total == 2 and {o["org"] for o in found.rows} == {"Westbridge Test Bio"}


def test_closed_is_never_a_result_and_forecast_is_labelled(cat):
    later = search.run(cat, Ask(), "2099-03-06")
    assert "Computational Genomics Research (R01 Clinical Trial Optional)" not in titles(later)
    assert {o["status"] for o in search.run(cat, Ask(), TODAY).rows} == {"open", "forecast"}


def test_deadline_order_puts_unknown_last(cat):
    rows = search.run(cat, ask(sort="deadline"), TODAY).rows
    stated = [bool(o["deadline"]) for o in rows]
    assert stated == sorted(stated, reverse=True)


# ---- the person

@pytest.fixture
def me():
    return profile.from_resume(RESUME, today=TODAY)


def test_a_resume_gives_skills_with_its_own_words_and_the_right_level(me):
    assert {"python", "pytorch", "linear_algebra", "ml_methods"} <= set(me.skills)
    assert me.skills["python"] in RESUME
    assert (me.degree, me.student) == ("none", "undergraduate")   # a degree expected in 2028 is not a finished one


def test_a_finished_degree_is_read_as_finished():
    done = profile.from_resume("M.S. in Statistics, Test University, 2021", today=TODAY)
    assert (done.degree, done.student) == ("masters", "")
    assert profile.from_resume("Python and SQL", today=TODAY).degree == ""   # not stated is not none


def test_the_users_edits_win(me):
    mine = me.edited(removed=["pytorch"], added=["crispr"], goals=["neuroscience"], degree="bachelors", student="graduate")
    assert "pytorch" not in mine.skills and mine.skills["crispr"] == profile.ADDED
    assert mine.goals == ("neuroscience",) and (mine.degree, mine.student) == ("bachelors", "graduate")


def by_title(cat, title):
    return next(o for o in cat.all() if o["title"].startswith(title))


def test_a_match_counts_named_skills_and_gives_no_odds(cat, me):
    me = me.edited(study="Computer Science")   # a subject the internship names (science audit 1, H9)
    fit = match.compare(by_title(cat, "Computational Biology Intern"), me)
    assert {h.key for h in fit.have} >= {"python", "linear_algebra"} and fit.named >= len(fit.have)
    assert [g.key for g in fit.missing] == ["single_cell"]
    assert all(c.state == "ok" for c in fit.checks if c.kind == "level")
    assert fit.label in ("strong", "transferable") and "%" not in " ".join([fit.words, *(c.words for c in fit.checks)])


def test_a_firm_degree_is_a_conflict_and_is_never_hidden(cat, me):
    fit = match.compare(by_title(cat, "Senior Scientist"), me)
    degree = next(c for c in fit.checks if c.kind == "degree")
    assert (degree.state, fit.label) == ("conflict", "conflict") and degree.quote == "PhD in molecular biology required."


def test_or_equivalent_experience_is_a_gap_not_a_conflict(cat, me):
    fit = match.compare(by_title(cat, "Machine Learning Engineer"), me)
    assert next(c for c in fit.checks if c.kind == "degree").state == "gap" and fit.label == "stretch"   # never called a strong match


def test_a_student_sees_student_roles_before_roles_that_ask_for_more(cat, me):
    order = titles(search.run(cat, Ask(), TODAY, me))
    assert order[0] == "Computational Biology Intern" and order.index("Senior Scientist, Genomics") > order.index("Research Associate")
    senior = match.compare(by_title(cat, "Senior Scientist"), me)
    level = next(c for c in senior.checks if c.kind == "seniority")
    assert level.state == "gap" and level.quote == "Senior Scientist, Genomics"
    assert not [c for c in match.compare(by_title(cat, "Senior Scientist"), me.edited(degree="phd", student="no")).checks if c.kind == "seniority"]


def test_a_grant_an_organization_applies_for_says_so(cat, me):
    fit = match.compare(by_title(cat, "Computational Genomics Research"), me)
    assert fit.label == "institution" and next(c for c in fit.checks if c.kind == "applicant").state == "institution"
    prize = match.compare(by_title(cat, "Open Science Prize"), me)
    assert next(c for c in prize.checks if c.kind == "applicant").state == "ok"


def test_a_fellowship_an_organization_submits_is_still_the_persons(cat, me):
    grad = me.edited(degree="bachelors", student="graduate")
    fit = match.compare(by_title(cat, "Predoctoral Fellowship"), grad)
    check = next(c for c in fit.checks if c.kind == "applicant")
    assert check.state == "sponsor" and "you" in check.words.lower() and fit.label != "institution"


def test_a_student_is_not_told_a_job_that_says_nothing_about_level_is_a_strong_match(cat):
    student = profile.Profile(skills={"docker": "x", "python": "x"}, fields={"machine_learning": "x"}, degree="none", student="undergraduate")
    silent = dict(by_title(cat, "Machine Learning Engineer"))
    silent["facts"] = {**silent["facts"], "degree": None}
    fit = match.compare(silent, student)
    assert fit.label == "transferable" and next(c for c in fit.checks if c.kind == "level").state == "unknown"
    worker = match.compare(silent, student.edited(degree="masters", student="no"))
    assert worker.label == "strong"


def test_a_row_gives_reasons_that_agree_with_the_numbers(cat, me):
    me = me.edited(study="Computer Science")   # a subject the internship names (science audit 1, H9)
    line = lambda title, who=me: match.line(match.compare(by_title(cat, title), who))  # noqa: E731
    assert line("Computational Biology Intern") == ("plain", "Takes undergraduates, 3 of 4 skills")
    assert line("Senior Scientist, Genomics")[0] == "warn" and line("Senior Scientist, Genomics")[1].startswith("Asks for a PhD")
    assert line("Machine Learning Engineer")[0] == "plain" and "or equivalent experience" in line("Machine Learning Engineer")[1]
    fit = match.compare(by_title(cat, "Computational Biology Intern"), me)
    assert fit.named == len(fit.have) + len(fit.missing)   # preferred skills are counted apart
    assert [s.key for s in fit.extra] == ["pytorch"]
    assert match.line(match.compare(by_title(cat, "Computational Biology Intern"), profile.Profile())) == ("plain", "")


def test_a_grown_up_lead_role_is_not_green_for_someone_whose_level_is_not_known(cat):
    just_skills = profile.Profile().edited(added=["crispr", "cell_culture", "genomics"])
    fit = match.compare(by_title(cat, "Senior Scientist"), just_skills)
    assert match.line(fit)[0] == "plain"


def test_one_skill_out_of_one_does_not_beat_four_out_of_five(cat, me):
    intern = by_title(cat, "Computational Biology Intern")
    thin = {**intern, "tags": [t for t in intern["tags"] if t["facet"] != "skill" or t["value"] == "python"]}
    assert match.compare(intern, me).now > match.compare(thin, me).now


def test_funding_that_does_not_settle_who_applies_is_never_a_strong_match(cat, me):
    grant = by_title(cat, "Open Science Prize")
    unsettled = {**grant, "tags": [t for t in grant["tags"] if t["facet"] != "applicant"] + [{"facet": "applicant", "value": "other", "strength": "stated", "quote": "Unrestricted"}]}
    keen = me.edited(added=["bioinformatics", "r"])
    fit = match.compare(unsettled, keen)
    assert fit.label == "unknown" and next(c for c in fit.checks if c.kind == "applicant").state == "unknown"
    assert fit.now < match.compare(grant, keen).now


def test_a_postdoctoral_award_is_not_an_undergraduates_stretch(cat, me):
    award = by_title(cat, "Predoctoral Fellowship")
    later = {**award, "tags": [t for t in award["tags"] if t["facet"] != "career"] + [{"facet": "career", "value": "postdoctoral", "strength": "stated", "quote": "Postdoctoral Award (F32)"}]}
    level = lambda who: next(c for c in match.compare(later, who).checks if c.kind == "level")  # noqa: E731
    assert (level(me).state, level(me).quote) == ("conflict", "Postdoctoral Award (F32)")
    assert level(me.edited(degree="bachelors", student="graduate")).state == "gap" and level(me.edited(degree="phd", student="no")).state == "ok"


def test_an_internship_is_not_a_working_engineers_first_match(cat, me):
    working = me.edited(degree="masters", student="no")
    fit = match.compare(by_title(cat, "Computational Biology Intern"), working)
    assert next(c for c in fit.checks if c.kind == "level").state == "conflict"   # it says: currently pursuing a degree
    quiet = {**by_title(cat, "Computational Biology Intern"), "tags": [t for t in by_title(cat, "Computational Biology Intern")["tags"] if t["facet"] != "career"]}
    assert next(c for c in match.compare(quiet, working).checks if c.kind == "level").state == "gap"


def test_words_that_became_filters_do_not_order_results(cat):
    from dataclasses import replace
    base = ask(filters={"type": ["grant", "challenge", "fellowship"]})
    first = titles(search.run(cat, replace(base, text="research funding involving bioinformatics tools"), TODAY))[0]
    assert first == "Open Science Prize for Individuals"


def test_unknown_stays_unknown(cat):
    nobody = profile.Profile()
    fit = match.compare(by_title(cat, "Senior Scientist"), nobody)
    assert next(c for c in fit.checks if c.kind == "degree").state == "unknown" and fit.label == "unknown"


def test_goals_bring_up_a_new_direction_and_off_means_off(cat, me):
    going = me.edited(goals=["neuroscience"])
    toward = search.run(cat, ask(sort="goals"), TODAY, going)
    assert "neuroscience" in {t["value"] for t in toward.rows[0]["tags"]}
    plain = [o["id"] for o in search.run(cat, Ask(), TODAY, None).rows]
    assert [o["id"] for o in search.run(cat, ask(sort="goals"), TODAY, None).rows] == plain


def test_a_resume_never_removes_a_result(cat, me):
    assert search.run(cat, Ask(), TODAY, me).total == search.run(cat, Ask(), TODAY, None).total


# ---- science audit 1

PROFESSOR = {"award": {"key": "K01", "submits": "sponsor", "words": "It is for new faculty.", "short": "With a sponsor", "citizen": "", "needs": "phd", "link": "", "whom": "new faculty"}}


def test_an_award_that_needs_a_doctorate_says_so(cat, me):
    o = by_title(cat, "Predoctoral Fellowship")
    for needs, who, state in (("phd", me, "conflict"), ("phd", me.edited(degree="bachelors", student="graduate"), "gap"), ("phd", me.edited(degree="md", student="no"), "ok"),
                              ("senior", me.edited(degree="phd", student="no"), "unknown"), ("dual", me, "conflict"), ("dual", me.edited(degree="bachelors", student="graduate"), "unknown")):
        kept = {**o, "tags": [t for t in o["tags"] if t["facet"] != "career"], "facts": {**o["facts"], "award": {**PROFESSOR["award"], "needs": needs}}}
        assert next(c for c in match.compare(kept, who).checks if c.kind == "level").state == state, needs


@pytest.mark.parametrize("line,degree,least", [("MD or MD/PhD, board certified, is required.", "phd", "md"), ("MD required.", "phd", "md"), ("MD or PhD in immunology is required.", "phd", "phd"), ("PhD, MD or PharmD required.", "phd", "phd")])
def test_a_physicians_job_does_not_tick_a_phd(line, degree, least):
    from gambit.opportunities import tagging
    found = tagging.read_posting("Medical Director", tagging.lines(f"<h3>Requirements</h3><ul><li>{line}</li></ul>"))
    assert found.degree[0] == least
    o = {"source": "greenhouse", "type": "research_position", "title": "Medical Director", "tags": [], "facts": {"degree": {"least": least, "quote": line, "firm": True, "md": found.takes_md}}}
    state = next(c for c in match.compare(o, profile.Profile(skills={"python": "x"}, degree=degree)).checks if c.kind == "degree").state
    assert state == ("conflict" if least == "md" else "ok")
    assert next(c for c in match.compare(o, profile.Profile(skills={"python": "x"}, degree="md")).checks if c.kind == "degree").state == "ok"


def test_an_unsure_degree_is_left_for_the_person():
    p = profile.from_resume("B.S. Biology, Test University\n- Python", today=TODAY)
    assert (p.degree, p.student, p.level_sure, p.level_quote) == ("", "", False, "B.S. Biology, Test University")


def test_an_internship_that_names_other_subjects_is_a_stretch(cat, me):
    fit = match.compare(by_title(cat, "Computational Biology Intern"), me)
    assert me.subject == "Business Administration" and fit.label == "stretch" and match.line(fit)[1].startswith("Wants ") and "takes undergraduates" in match.line(fit)[1]
