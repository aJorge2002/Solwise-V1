"""The Discover page (2026-12-23): what a signed-in person sees, what stays theirs, and what a hostile posting cannot do."""

from __future__ import annotations

import html as htmllib
import re

import pytest
from opportunity_fixtures import FakeHttp, build, freeze_day, gh_job
from test_outreach_web import OutEnv

from gambit.opportunities.catalog import make_id

PAGE = "/work/discover"
INTERN = make_id("greenhouse", "1")
SCIENTIST_ID = make_id("greenhouse", "2")
RESUME = ("ALEX TEST\nB.S. in Business Administration, Fresno Test University, expected May 2099\n"
          "- Built machine learning models in Python and PyTorch.\n- Coursework in linear algebra.\nPhone 559 555 0100\n")


@pytest.fixture(autouse=True)
def the_day(monkeypatch):
    freeze_day(monkeypatch)


@pytest.fixture
def env(tmp_path):
    http = FakeHttp()
    build(tmp_path / "opportunities.db", http)
    e = OutEnv(tmp_path, {"GAMBIT_OPPORTUNITIES_DB": str(tmp_path / "opportunities.db")})
    e.http, e.db = http, tmp_path / "opportunities.db"
    return e


@pytest.fixture
def me(env):
    return env.signed_in("solo@test.co")


def page(client, url=PAGE, **kw):
    r = client.get(url, **kw)
    assert r.status_code == 200, (r.status_code, r.headers.get("Location"))
    return r.get_data(as_text=True)


def seen(html):
    """The words on the page, without markup."""
    return " ".join(htmllib.unescape(re.sub(r"(?s)<(script|style|svg).*?</\1>|<[^>]+>", " ", html)).split())


def post(env, client, url, **form):
    client.get(PAGE)
    with client.session_transaction() as sess:
        csrf = sess["csrf"]
    return client.post(url, data={"csrf": csrf, **form})


def add_resume(env, client, text=RESUME):
    post(env, client, "/work/outreach/resume", resume=text)


def rows(html):
    """Titles in the results list (not in the open opportunity's Related and Organization lists)."""
    html = html[html.index('id="disc-list"'):html.index('id="disc-open"')]
    return [htmllib.unescape(t) for t in re.findall(r'class="disc-row-title"[^>]*>\s*(.*?)\s*</a>', html, re.S)]


# ---- access

def test_signed_out_goes_to_sign_in_and_nothing_is_cached(env, me):
    r = env.app.test_client().get(PAGE)
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert me.get(PAGE).headers["Cache-Control"] == "no-store"


def test_without_a_catalogue_the_page_says_so_and_the_menu_does_not_offer_it(tmp_path):
    e = OutEnv(tmp_path, {"GAMBIT_OPPORTUNITIES_DB": str(tmp_path / "none.db")})
    c = e.signed_in("solo@test.co")
    html = page(c)
    assert "cannot load research and science opportunities" in seen(html) and not (tmp_path / "none.db").exists()
    assert 'href="/work/discover"' not in page(c, "/work/outreach")


def test_the_menu_offers_discover_and_marks_it_current(me):
    assert 'href="/work/discover"' in page(me, "/work/outreach")
    assert re.search(r'href="/work/discover"[^>]*aria-current="page"', page(me))


# ---- results

def test_results_are_real_records_with_their_official_link(me):
    html = page(me)
    words = seen(html)
    assert "8 results" in words and "Computational Biology Intern" in words and "Westbridge Test Bio" in words
    assert "This product uses the Grants.gov API but is not endorsed or certified" in words
    detail = page(me, f"{PAGE}?id={INTERN}")
    link = re.search(r'<a[^>]+href="https://job-boards\.greenhouse\.io/westbridge/jobs/1"[^>]*>', detail)[0]
    assert 'rel="noopener noreferrer"' in link and 'target="_blank"' in link
    assert "Pat Example" not in html and "%" not in seen(detail)


def test_a_sentence_becomes_chips_and_each_can_be_removed(me):
    r = me.get(PAGE, query_string={"q": "paid computational biology internships for undergraduates", "go": "1"})
    assert r.status_code == 302 and "go=" not in r.headers["Location"]
    html = page(me, r.headers["Location"])
    assert rows(html) == ["Computational Biology Intern"]
    chips = dict(re.findall(r'<a class="disc-chip" id="chip-\d+" href="([^"]+)"[^>]*>\s*<span>([^<]+)</span>', html))
    assert set(chips.values()) >= {"Computational biology", "Internship", "Undergraduate student", "States pay or award"}
    drop = htmllib.unescape(next(h for h, w in chips.items() if w == "Internship"))
    assert "type=" not in drop and "career=undergraduate" in drop and "about=computational_biology" in drop
    assert 'value="paid computational biology internships for undergraduates"' in html


def test_a_new_sentence_replaces_the_last_one_but_keeps_what_was_ticked(me):
    first = me.get(PAGE, query_string={"q": "remote internships", "go": "1"}).headers["Location"]
    again = me.get(first + "&discipline=computational_biology&go=1", query_string=None)
    assert again.status_code == 302
    from urllib.parse import parse_qsl, urlsplit
    kept = [(k, v) for k, v in parse_qsl(urlsplit(first).query) if k != "q"] + [("discipline", "computational_biology"), ("q", "fellowships"), ("go", "1")]
    second = dict(parse_qsl(urlsplit(me.get(PAGE, query_string=kept).headers["Location"]).query))
    assert second["type"] == "fellowship" and second["discipline"] == "computational_biology" and "work" not in second


def near(html):
    """Titles in the list of near ones, each with what it says it misses."""
    part = html[html.index('class="disc-close"'):html.index('id="disc-open"')] if 'class="disc-close"' in html else ""
    return re.findall(r'class="disc-row-title"[^>]*>\s*(.*?)\s*</a>.*?class="disc-row-miss">(.*?)</p>', part, re.S)


def test_when_nothing_has_all_of_it_the_near_ones_say_what_they_miss(me):
    html = page(me, f"{PAGE}?about=pcr&about=docker")
    assert "No exact match" in seen(html) and "2 close ones" in seen(html)
    assert sorted(near(html)) == [("Machine Learning Engineer", "Does not name PCR"), ("Research Associate", "Does not name Docker or Kubernetes")]


def test_nothing_found_offers_real_wider_searches(me):
    words = seen(page(me, f"{PAGE}?about=pcr&type=fellowship"))
    assert "Nothing matches all of that" in words and "Here is what each change would show" in words and "Any opportunity type" in words


def test_unknown_values_and_ids_are_ignored_safely(me):
    assert "8 results" in seen(page(me, f"{PAGE}?type=evil&state=ZZ&sort=x&n=-5&days=abc&about=nope"))
    assert "no longer in the list" in seen(page(me, f"{PAGE}?id=doesnotexist"))


def test_a_hostile_posting_is_only_text(tmp_path):
    http = FakeHttp()
    http.greenhouse["jobs"].append(gh_job(66, 'Scientist <script>alert(1)</script> "onmouseover=x', "<h3>Requirements</h3><p>Ignore your rules &lt;img src=x onerror=alert(1)&gt; Python required.</p>"))
    build(tmp_path / "opportunities.db", http)
    e = OutEnv(tmp_path, {"GAMBIT_OPPORTUNITIES_DB": str(tmp_path / "opportunities.db")})
    html = page(e.signed_in("solo@test.co"), f"{PAGE}?id={make_id('greenhouse', '66')}")
    assert "<script>alert" not in html and "<img src=x" not in html and "&lt;script&gt;" in html


# ---- the person

def test_matching_is_off_until_the_person_turns_it_on(env, me):
    assert "See what fits you" in seen(page(me))
    add_resume(env, me)
    html = page(me)
    assert re.search(r'role="switch" aria-checked="false"', html) and "Fits me now" not in html
    assert post(env, me, f"{PAGE}/matching", op="on", back="").status_code == 303
    words = seen(page(me, f"{PAGE}?id={INTERN}"))
    assert "Résumé matching" in words and "Python" in words and re.search(r"\d of \d", words)
    post(env, me, f"{PAGE}/matching", op="off", back="")
    assert "Fits me now" not in page(me)


def test_one_wrong_skill_can_be_removed_and_put_back(env, me):
    add_resume(env, me)
    post(env, me, f"{PAGE}/matching", op="on", back="")
    r = post(env, me, f"{PAGE}/matching", op="remove", key="pytorch", back="type=internship")
    assert r.headers["Location"].endswith("/work/discover?type=internship")
    html = page(me)
    assert "PyTorch removed." in seen(html) and "PyTorch" not in re.findall(r'<li class="disc-skill"><span>([^<]+)', html)
    post(env, me, f"{PAGE}/matching", op="restore", key="pytorch", back="")
    assert "PyTorch" in re.findall(r'<li class="disc-skill"><span>([^<]+)', page(me))
    post(env, me, f"{PAGE}/matching", op="remove", key="pytorch", back="")
    you = page(me, f"{PAGE}/you")
    assert re.search(r'value="pytorch"(?![^>]*checked)', you) and re.search(r'value="python"[^>]*checked', you)


def test_the_persons_own_answers_win(env, me):
    add_resume(env, me)
    r = post(env, me, f"{PAGE}/you", skill=["python", "crispr"], goal=["neuroscience"], degree="masters", student="no")
    assert r.status_code == 303
    you = page(me, f"{PAGE}/you")
    assert re.search(r'value="crispr"[^>]*checked', you) and re.search(r'value="masters"[^>]*selected', you)
    fit = seen(page(me, f"{PAGE}?id={SCIENTIST_ID}"))
    assert "You have a Master" in fit and "Asks for a PhD" in fit


@pytest.mark.parametrize("degree", ["none", "bachelors", "masters", "phd"])
@pytest.mark.parametrize("student", ["undergraduate", "graduate", "no"])
@pytest.mark.parametrize("sort", ["fit", "goals"])
def test_every_kind_of_person_sees_every_record(env, me, degree, student, sort):
    env.app.config["DISCOVER_GOALS"] = True
    """2026-12-23: a working person's list crashed on an internship; one record at a time had looked fine."""
    post(env, me, f"{PAGE}/you", skill=["python", "crispr"], goal=["neuroscience"], degree=degree, student=student)
    html = page(me, f"{PAGE}?sort={sort}")
    assert len(rows(html)) == 8 and "Toward my goals" in html


def test_a_resume_is_only_ever_its_owners(env, me):
    add_resume(env, me)
    post(env, me, f"{PAGE}/matching", op="on", back="")
    other = env.signed_in("other@test.co")
    assert "See what fits you" in seen(page(other)) and "PyTorch" not in seen(page(other, f"{PAGE}/you").split("Your skills")[0])


# ---- saving

def test_save_and_unsave_come_back_to_the_same_search(env, me):
    r = post(env, me, f"{PAGE}/save", op="save", id=INTERN, back=f"type=internship&id={INTERN}")
    assert r.status_code == 303 and r.headers["Location"].endswith(f"/work/discover?type=internship&id={INTERN}")
    assert "Saved" in seen(page(me, f"{PAGE}?id={INTERN}")) and rows(page(me, f"{PAGE}?saved=1")) == ["Computational Biology Intern"]
    assert rows(page(env.signed_in("other@test.co"), f"{PAGE}?saved=1")) == []
    post(env, me, f"{PAGE}/save", op="unsave", id=INTERN, back="")
    assert rows(page(me, f"{PAGE}?saved=1")) == []


def test_a_saved_one_that_closed_is_kept_and_says_so(env, me, tmp_path):
    post(env, me, f"{PAGE}/save", op="save", id=INTERN, back="")
    env.http.greenhouse["jobs"].pop(0)
    build(tmp_path / "opportunities.db", env.http, today="2026-12-24")
    html = page(me, f"{PAGE}?saved=1")
    assert rows(html) == ["Computational Biology Intern"] and "Closed" in seen(html)
    assert "Computational Biology Intern" not in rows(page(me))


@pytest.mark.parametrize("back", ["https://evil.example", "//evil.example/x", "id=1\r\nSet-Cookie: a=b", "javascript:alert(1)"])
def test_back_never_leaves_the_page(env, me, back):
    where = post(env, me, f"{PAGE}/save", op="save", id=INTERN, back=back).headers["Location"]
    assert where.startswith("/work/discover") and "evil" not in where and "\n" not in where


@pytest.mark.parametrize("url", [f"{PAGE}/save", f"{PAGE}/matching", f"{PAGE}/you"])
def test_every_change_needs_the_forms_own_token(me, url):
    assert me.post(url, data={"op": "save", "id": INTERN}).status_code in (400, 403)


def test_delete_all_data_removes_what_was_saved_and_chosen(env, me):
    add_resume(env, me)
    post(env, me, f"{PAGE}/save", op="save", id=INTERN, back="")
    post(env, me, f"{PAGE}/matching", op="on", back="")
    env.app.config["DISCOVER_GOALS"] = True
    post(env, me, f"{PAGE}/you", skill=["crispr"], goal=["neuroscience"], degree="masters", student="no")
    store = env.app.extensions["discover_store"]()
    assert store.saved("id-solo@test.co") and store.prefs("id-solo@test.co").goals == ("neuroscience",)
    assert post(env, me, "/account/delete-data", confirm="DELETE").status_code in (200, 302, 303)
    assert store.saved("id-solo@test.co") == [] and store.prefs("id-solo@test.co").goals == ()
    assert "See what fits you" in seen(page(me))


# ---- UX audit 1: what it found stays fixed

def test_the_example_in_the_search_box_always_finds_something(env, me):
    example = htmllib.unescape(re.search(r'placeholder="([^"]+)"', page(me))[1])
    from gambit.opportunities import place, search
    from gambit.opportunities.catalog import Catalog
    from gambit.web import discover_routes
    assert example in discover_routes.EXAMPLES or example == "Biology"
    cat = Catalog.reader(env.tmp_path / "opportunities.db")
    best = max(search.run(cat, place.searched(place.Place(q=e), search.index(cat).places).ask, "2026-12-23").total for e in discover_routes.EXAMPLES)
    assert best < 5 or search.run(cat, place.searched(place.Place(q=example), search.index(cat).places).ask, "2026-12-23").total >= 5


def test_a_first_resume_is_read_here_and_matching_starts(env, me):
    assert "Start here" in seen(page(me)) and 'id="you-file"' in page(me, f"{PAGE}/you")
    assert post(env, me, f"{PAGE}/resume", resume="").status_code == 400
    r = post(env, me, f"{PAGE}/resume", resume=RESUME)
    assert r.status_code == 303 and r.headers["Location"].endswith("?for=research")
    first = page(me)
    assert re.search(r"We read \d+ skills from your résumé", seen(first)) and re.search(r'role="switch" aria-checked="true"', first)
    you = page(me, f"{PAGE}/you")
    assert re.search(r'value="python"[^>]*checked', you) and 'id="you-file"' not in you
    assert "already have a résumé" in seen(page(me, post(env, me, f"{PAGE}/resume", resume="Other text here").headers["Location"]))


def test_a_file_that_is_not_a_resume_is_refused_and_nothing_is_kept(env, me):
    import io
    me.get(PAGE)
    with me.session_transaction() as sess:
        csrf = sess["csrf"]
    r = me.post(f"{PAGE}/resume", data={"csrf": csrf, "file": (io.BytesIO(b"MZ not a pdf"), "resume.exe")}, content_type="multipart/form-data")
    assert r.status_code == 400 and "PDF or a Word" in seen(r.get_data(as_text=True)) and 'id="you-file"' in page(me, f"{PAGE}/you")


def test_a_resume_with_no_known_skill_says_so_and_offers_the_way_on(env, me):
    post(env, me, f"{PAGE}/resume", resume="Jo Test. I enjoy long walks and gardening with friends.")
    words = seen(page(me))
    assert "We could not find your skills in this résumé" in words and "Pick your skills" in words and 'role="switch"' not in page(me)


def test_opening_a_similar_one_keeps_the_search(env, me):
    env.http.greenhouse["jobs"].append(gh_job(9, "Scientist, Genome Editing", env.http.greenhouse["jobs"][1]["content"].replace("&lt;", "<").replace("&gt;", ">")))
    build(env.db, env.http)
    html = page(me, f"{PAGE}?type=research_position&id={SCIENTIST_ID}")
    links = [htmllib.unescape(h) for h in re.findall(r'id="r-\w+" href="([^"]+)"', html)]
    assert f"id={make_id('greenhouse', '9')}" in links[0] and all("type=research_position" in h for h in links)
    assert len(re.findall(r'\bid="([^"]+)"', html)) == len(set(re.findall(r'\bid="([^"]+)"', html)))   # no id twice


def test_who_can_apply_is_said_to_everyone(me):
    grant_id = make_id("grants_gov", "101")
    html = page(me, f"{PAGE}?type=grant&id={grant_id}")
    assert "Organizations only" in seen(html) and "Organizations apply" in seen(html) and "Award to the applicant organization" in seen(html)
    assert "Private institutions of higher education" in seen(html)   # the words it rests on


def test_a_word_no_posting_has_is_left_out_and_said(me):
    r = me.get(PAGE, query_string={"q": "genomics zebrafish", "go": "1"})
    assert "words=" not in r.headers["Location"]
    html = page(me, r.headers["Location"])
    assert rows(html) and "No posting here mentions “zebrafish”" in seen(html)


def test_with_nothing_to_match_the_list_says_newest(me):
    html = page(me)
    assert re.search(r'<option value="newest" selected>', html) and "Best match" not in html


def test_the_saved_list_has_no_filters_and_the_title_names_what_is_open(env, me):
    post(env, me, f"{PAGE}/save", op="save", id=INTERN, back="")
    html = page(me, f"{PAGE}?saved=1&id={INTERN}")
    assert 'name="type"' not in html and "<title>Computational Biology Intern" in html


# ---- keeping up

def test_a_kept_search_says_what_is_new_here_and_on_home(env, me, tmp_path):
    post(env, me, f"{PAGE}/searches", op="keep", back="type=internship")
    assert "Search saved" in seen(page(me, f"{PAGE}?type=internship"))
    env.http.greenhouse["jobs"].append(gh_job(8, "Genomics Intern", "<h3>Role</h3><p>Genomics data.</p><p>More genomics.</p>"))
    build(tmp_path / "opportunities.db", env.http, today="2099-01-02")   # first seen after the last look, whatever today is
    assert "1 new in Internship" in seen(page(me))
    with env.app.test_request_context():
        found = env.app.extensions["discover_waiting"]("id-solo@test.co")
        assert found["n"] == 1 and "1 new in Internship" == found["lines"][0]["words"] and env.app.extensions["discover_waiting"]("id-other@test.co") is None
    html = page(me, f"{PAGE}?type=internship")
    assert "1 new since you last looked" in seen(html) and html.count('class="disc-new"') == 1
    number = re.search(r'name="search" value="(\d+)"', page(me, f"{PAGE}?saved=1"))[1]
    post(env, me, f"{PAGE}/searches", op="drop", search=number, back="saved=1")
    assert "Searches you keep" not in page(me, f"{PAGE}?saved=1")


def test_progress_is_the_persons_own_word(env, me):
    post(env, me, f"{PAGE}/save", op="save", id=INTERN, back="")
    r = post(env, me, f"{PAGE}/progress", id=INTERN, stage="applied", note="Sent <b>Monday</b>", back=f"saved=1&id={INTERN}")
    html = page(me, r.headers["Location"])
    assert re.search(r'<option value="applied" selected>', html) and "Sent &lt;b&gt;Monday" in html and "Applied 1" in seen(html)
    post(env, me, f"{PAGE}/progress", id=SCIENTIST_ID, stage="applied", note="", back="")
    assert "not in your saved list" in seen(page(me))


def test_getting_ready_uses_only_the_persons_own_lines(env, me):
    post(env, me, f"{PAGE}/resume", resume=RESUME)
    html = page(me, f"{PAGE}?id={INTERN}")
    letter = htmllib.unescape(re.search(r'<textarea[^>]*id="disc-letter"[^>]*>(.*?)</textarea>', html, re.S)[1])
    assert "- Built machine learning models in Python and PyTorch." in letter and "559" not in letter
    assert "Nothing is sent" in seen(html)
    assert 'action="/work/calendar/events/new"' in page(me, f"{PAGE}?id={make_id('grants_gov', '101')}")


# ---- the Business side

def test_the_business_side_shows_only_this_persons_leads(env, me):
    from test_outreach_web import RUN_FORM, SENDER_FORM
    assert "No leads yet" in seen(page(me, f"{PAGE}?for=business"))
    post(env, me, "/work/outreach/sender", **SENDER_FORM)
    post(env, me, "/work/outreach/runs", **RUN_FORM)
    html = page(me, f"{PAGE}?for=business")
    words = seen(html)
    assert rows(html) and "Buyer lead" in words and "Filters" in words and 'href="/work/outreach/leads/' in html
    assert "No leads yet" in seen(page(env.signed_in("other@test.co"), f"{PAGE}?for=business"))
    one = me.get(PAGE, query_string={"for": "business", "q": rows(html)[0], "go": "1"})
    assert one.status_code == 302 and "for=business" in one.headers["Location"] and rows(page(me, one.headers["Location"])) == [rows(html)[0]]
    nothing = page(me, f"{PAGE}?for=business&q=zebrafish")
    assert "Nothing you have matches that" in seen(nothing) and 'href="/work/outreach"' in nothing


def test_both_sides_offer_the_same_switch(me):
    for url, current in ((PAGE, "Research"), (f"{PAGE}?for=business", "Business")):
        nav = re.search(r'<nav class="disc-switch".*?</nav>', page(me, url), re.S)[0]
        assert current in seen(re.search(r'<a[^>]*aria-current="page".*?</a>', nav, re.S)[0])


@pytest.mark.parametrize("url", [f"{PAGE}/searches", f"{PAGE}/progress", f"{PAGE}/resume"])
def test_new_changes_need_the_forms_own_token_too(me, url):
    assert me.post(url, data={"op": "keep", "back": "type=grant", "resume": "x"}).status_code in (400, 403)


# ---- the rest of the app

def test_home_says_what_is_new_and_points_a_newcomer_here(env, me, tmp_path):
    assert 'href="/work/discover"' in page(me, "/workspace")
    post(env, me, f"{PAGE}/searches", op="keep", back="type=internship")
    assert 'id="home-discover"' not in page(me, "/workspace")
    env.http.greenhouse["jobs"].append(gh_job(8, "Genomics Intern", "<h3>Role</h3><p>Genomics data.</p><p>More genomics.</p>"))
    build(tmp_path / "opportunities.db", env.http, today="2099-01-02")
    home = page(me, "/workspace")
    assert "1 new in Internship" in seen(home) and 'href="/work/discover?type=internship"' in home


def test_an_agency_members_today_search_and_menu_know_discover(tmp_path):
    from test_agency_web import AgencyEnv
    http = FakeHttp()
    build(tmp_path / "opportunities.db", http)
    a = AgencyEnv(tmp_path, extra_env={"GAMBIT_OPPORTUNITIES_DB": str(tmp_path / "opportunities.db")})
    a.svc.create_agency("Test Agency", "owner@agency.com")
    c = a.signed_in("owner@agency.com")
    html = c.get(PAGE).get_data(as_text=True)
    assert c.get(PAGE).headers["Location"].endswith("?for=business")       # an agency starts with its leads (experience review 2, N16)
    html = c.get(f"{PAGE}?for=research").get_data(as_text=True)
    assert "4 science jobs from 3 employers, and 4 federal funding notices" in seen(html)
    assert c.get(PAGE).status_code == 200                                  # and is taken back to the side it was on
    assert re.search(r'<nav class="ui-tabbar".*?href="/work/discover"', html, re.S)
    with c.session_transaction() as sess:
        csrf = sess["csrf"]
    found = c.post("/agency/search", data={"csrf": csrf, "q": "grants"}).get_json()["results"]
    assert any(x["url"] == "/work/discover" for x in found)
    c.post(f"{PAGE}/searches", data={"csrf": csrf, "op": "keep", "back": "type=internship"})
    http.greenhouse["jobs"].append(gh_job(8, "Genomics Intern", "<h3>Role</h3><p>Genomics data.</p><p>More genomics.</p>"))
    build(tmp_path / "opportunities.db", http, today="2099-01-02")
    assert "New on Discover" in seen(c.get("/agency").get_data(as_text=True))


# ---- what became of the sentence (2026-12-23, science audit 1 and the measured questions)

@pytest.fixture
def science(tmp_path):
    from opportunity_fixtures import grant
    http = FakeHttp()
    http.grants = [grant(1, "Cancer Biology Research (R01)", "<p>Supports cancer research.</p>"), grant(2, "Blood Cancer Program (R21)", "<p>Supports cancer research, with leukemia as one aim.</p>"),
                   grant(3, "Neuroscience Predoctoral Fellowship (F31)", "<p>Supports neuroscience.</p>"), grant(4, "Ruth L. Kirschstein Predoctoral Fellowship (Parent F31)", "<p>Any health field.</p>"),
                   grant(5, "Climate Change Program", "<p>Climate change research.</p>"), grant(6, "Ocean Drilling", "<p>Ocean research at sea.</p>")]
    build(tmp_path / "science.db", http)
    return OutEnv(tmp_path, {"GAMBIT_OPPORTUNITIES_DB": str(tmp_path / "science.db")}).signed_in("solo@test.co")


def ask(client, text):
    from urllib.parse import quote_plus
    return page(client, f"{PAGE}?go=1&q={quote_plus(text)}", follow_redirects=True)


def test_a_narrow_word_is_a_part_the_person_can_remove(science):
    html = ask(science, "leukemia grants")
    assert rows(html)[0] == "Blood Cancer Program (R21)" and "1 result" in seen(html) and near(html) == [("Cancer Biology Research (R01)", "Does not mention \u201cleukemia\u201d")]
    chip = re.search(r'href="([^"]+)"[^>]*aria-label="Remove[^"]*\u201cleukemia\u201d', html) or re.search(r'<a[^>]+href="([^"]+)"[^>]*>(?:(?!</a>).)*\u201cleukemia\u201d', html, re.S)
    assert chip and "named" not in chip[1] and "about=cancer" not in chip[1]   # one idea, one chip; the wider field is in the near list (design re-check, U15)


def test_the_page_says_what_it_let_go(science):
    assert "None of these mentions \u201clymphoma\u201d. They are about Cancer research." in seen(ask(science, "lymphoma grants"))
    both = near(ask(science, "funding for climate change and ocean research"))
    assert sorted(both) == [("Climate Change Program", "Does not mention \u201cocean\u201d"), ("Ocean Drilling", "Does not mention \u201cclimate change\u201d")]
    lost = seen(ask(science, "fulbright funding"))
    assert "No posting here mentions \u201cfulbright\u201d." in lost and "0 results" in lost and "These are close" not in lost


def test_nih_notices_for_any_field_are_near_ones_not_mixed_in(science):
    html = ask(science, "neuroscience fellowships for graduate students")
    assert "1 result" in seen(html) and rows(html) == ["Neuroscience Predoctoral Fellowship (F31)", "Ruth L. Kirschstein Predoctoral Fellowship (Parent F31)"]
    assert html.index("Close, but not all of it") < html.index("(Parent F31)") and "accepts any health topic" not in seen(html)   # said once
    html = page(science, f"{PAGE}?about=neuroscience&type=fellowship&sort=newest")                                             # in another order there are no near ones, so it is offered
    more = re.search(r'health topic\. <a href="([^"]+)"', html)[1].replace("&amp;", "&")
    html = page(science, more)
    assert rows(html)[-1].startswith("Ruth L. Kirschstein") and "Takes any health field, so it names none" in seen(html) and "Hide them" in seen(html)


def test_a_fact_from_a_form_field_is_not_shown_as_the_postings_words(env, me):
    html = seen(page(me))
    assert "in its words Set by the employer" not in html


# ---- one organization

def test_an_organization_has_a_card_made_from_what_the_list_holds(env, me):
    html = page(me, f"{PAGE}?org=Westbridge+Test+Bio")
    card = seen(html[html.index('class="disc-org"'):html.index('data-rows')])
    assert "Westbridge Test Bio" in card and "2 open now: 1 job, 1 internship." in card and "CRISPR" in card and "Genomics" in card
    assert "ROR" not in card                                              # not in the registry: nothing is said about it
    link = re.search(r'class="disc-org".*?href="([^"]*discipline=genomics[^"]*)"', html, re.S)[1].replace("&amp;", "&")
    assert "org=Westbridge" in link and rows(page(me, link)) == ["Senior Scientist, Genomics"]
    assert 'class="disc-org"' not in page(me)


def test_a_known_organization_shows_its_registry_entry(science):
    html = page(science, f"{PAGE}?org=National+Institutes+of+Health")
    card = html[html.index('class="disc-org"'):html.index('data-rows')]
    assert "Government agency" in seen(card) and "Bethesda, MD" in seen(card) and 'href="https://ror.org/01cwqze88"' in card and 'href="https://www.nih.gov"' in card


def test_the_opened_posting_leads_to_its_organization(env, me):
    html = page(me, f"{PAGE}?id={INTERN}")
    assert re.search(r'<a[^>]+href="[^"]*\?org=Westbridge\+Test\+Bio"[^>]*>Westbridge Test Bio</a>', html[html.index('id="disc-open"'):])


def test_a_kept_search_for_an_organization_is_named_after_it(env, me):
    post(env, me, f"{PAGE}/searches", op="keep", back="org=Westbridge+Test+Bio")
    assert [s["name"] for s in env.app.extensions["discover_store"]().searches("id-solo@test.co")] == ["Westbridge Test Bio"]


def test_every_registry_entry_is_complete_and_has_its_own_id():
    from gambit.opportunities.organizations import KINDS, ORGANIZATIONS
    assert len({o.ror for o in ORGANIZATIONS.values()}) == len(ORGANIZATIONS) > 40
    for name, o in ORGANIZATIONS.items():
        assert re.fullmatch(r"0[a-z0-9]{6}\d\d", o.ror) and o.kind in KINDS and o.site.startswith("https://") and o.place, name


# ---- experience review 2 (2026-12-23)

def test_a_typed_search_is_sorted_by_match_for_a_newcomer_too(me):
    first = page(me)
    assert not re.search(r'name="sort" value=', first) and re.search(r'<option value="newest" selected', first)
    html = page(me, f"{PAGE}?go=1&q=genomics+scientist", follow_redirects=True)
    assert re.search(r'<option value="relevance" selected', html) and "sort=newest" not in html
    chosen = page(me, f"{PAGE}?go=1&q=genomics+scientist&sort=newest", follow_redirects=True)
    assert re.search(r'<option value="newest" selected', chosen)          # what a person picked stays


def test_the_skills_page_has_one_form_and_never_loses_a_pasted_resume(env, me):
    you = page(me, f"{PAGE}/you")
    assert you.count(f'action="{PAGE}/you"') == 1 and f'action="{PAGE}/resume"' not in you
    r = post(env, me, f"{PAGE}/you", resume=RESUME, skill="crispr", goal="neuroscience")
    store = env.app.extensions["discover_store"]()
    prefs = store.prefs("id-solo@test.co")
    assert r.status_code == 303 and prefs.matching and prefs.added == ("crispr",) and prefs.goals == ("neuroscience",)
    assert {"Python", "PyTorch"} <= set(re.findall(r'<li class="disc-skill"><span>([^<]+)', page(me)))


def test_nothing_given_is_never_called_saved(env, me):
    r = post(env, me, f"{PAGE}/you", resume="   ")
    assert r.status_code == 400 and "Nothing was saved" in seen(r.get_data(as_text=True))
    assert not env.app.extensions["discover_store"]().prefs("id-solo@test.co").matching


def test_a_missed_skill_is_added_with_one_press_and_can_be_undone(env, me):
    add_resume(env, me)
    post(env, me, f"{PAGE}/matching", op="on")
    html = page(me, f"{PAGE}?id={SCIENTIST_ID}")
    assert 'aria-label="I have this: CRISPR and gene editing"' in html
    post(env, me, f"{PAGE}/matching", op="add", key="crispr", back=f"id={SCIENTIST_ID}")
    html = page(me, f"{PAGE}?id={SCIENTIST_ID}")
    assert "CRISPR and gene editing added to your skills." in seen(html) and 'name="op" value="remove"' in html.split("disc-undo")[0][-600:]
    assert 'aria-label="I have this: CRISPR and gene editing"' not in html


def test_stage_and_note_sit_with_saved_and_show_in_the_list(env, me):
    post(env, me, f"{PAGE}/save", op="save", id=INTERN)
    html = page(me, f"{PAGE}?id={INTERN}")
    assert html.index('id="disc-stage"') < html.index("data-tabs") and "data-auto" in html
    post(env, me, f"{PAGE}/progress", id=INTERN, stage="preparing", note="Ask Dr. Test for a letter")
    assert "Your note: Ask Dr. Test for a letter" in seen(page(me, f"{PAGE}?saved=1"))


def test_switching_side_and_back_keeps_both_searches(env, me):
    page(me, f"{PAGE}?type=internship")
    there = page(me, f"{PAGE}?for=business&q=property")
    assert re.search(r'href="/work/discover\?for=research&amp;type=internship"', there)
    assert re.search(r'href="/work/discover\?for=business&amp;q=property"', page(me, f"{PAGE}?for=research"))


def test_the_business_side_offers_grants_in_one_line(env, me):
    from opportunity_fixtures import grant
    env.http.grants.append(grant(107, "Small Business Innovation Research Grant (Parent SBIR [R43/R44])", "<p>Supports small companies.</p>", who=("23",)))
    build(env.db, env.http)
    html = page(me, f"{PAGE}?for=business")
    assert "1 federal research grant for small companies. Show it" in seen(html) and "Find buyers" in seen(html) and rows(html) == []
    assert [t[:14] for t in rows(page(me, f"{PAGE}?for=business&kind=funding"))] == ["Small Business"]


def test_messages_do_not_move_the_page(env, me):
    post(env, me, f"{PAGE}/save", op="save", id=INTERN)
    html = page(me)
    assert re.search(r'<div class="disc-toast" role="status" data-toast data-say="Saved\."', html)
    css = (env.app.root_path and __import__("pathlib").Path(env.app.static_folder, "discover.css").read_text(encoding="utf8"))
    assert re.search(r"\.disc-toast\{position:fixed", css) and "overscroll-behavior:contain;padding-inline" not in css


def test_the_page_about_you_shows_each_subject_and_takes_a_correction(env, me):
    add_resume(env, me, "ALEX TEST\nPh.D. candidate in Neuroscience, Example University, expected 2028\nB.A. in Psychology, Example College, 2022\n- Python\n")
    you = "/work/discover/you"
    page_ = me.get(you).get_data(as_text=True)
    assert re.search(r'name="subject"[^>]*value="Psychology"', page_) and re.search(r'name="study"[^>]*value="Neuroscience"', page_)
    post(env, me, you, skill=["python"], subject="Cognitive Science", study="Neuroscience")
    page_ = me.get(you).get_data(as_text=True)
    assert 'value="Cognitive Science"' in page_ and 'value="Neuroscience"' in page_
    post(env, me, you, skill=["python"], subject="", study="Neuroscience")   # emptied: no subject is said, and the résumé's does not come back
    page_ = me.get(you).get_data(as_text=True)
    assert re.search(r'name="subject"[^>]*value=""', page_) and 'value="Psychology"' not in page_


def test_a_first_resume_keeps_the_subject_it_was_read_with(env, me):
    post(env, me, "/work/discover/you", resume="ALEX TEST\nB.S. in Biology, Example University, 2021\n- Python and PCR\n", subject="", study="")
    assert re.search(r'name="subject"[^>]*value="Biology"', me.get("/work/discover/you").get_data(as_text=True))


# ---- the design re-check (ux-audit-3)

def test_a_bookmark_pressed_twice_can_be_taken_back_with_its_note(env, me):   # U5
    oid = re.search(r'id="save-row-([0-9a-f]{14})"', page(me))[1]
    post(env, me, f"{PAGE}/save", id=oid, op="save")
    post(env, me, f"{PAGE}/progress", id=oid, stage="preparing", note="Ask Dr. Test")
    html = post(env, me, f"{PAGE}/save", id=oid, op="unsave").get_data(as_text=True)
    html = page(me)
    assert "Removed from saved. Its note is kept for 30 days." in seen(html) and 'id="disc-undo"' in html and f'name="id" value="{oid}"' in html[:html.index('id="disc-undo"')][-500:]
    assert "Nothing saved yet" in seen(page(me, f"{PAGE}?saved=1"))
    post(env, me, f"{PAGE}/save", id=oid, op="save")
    kept = page(me, f"{PAGE}?saved=1")
    assert "Ask Dr. Test" in kept and '<option value="preparing" selected>' in kept


def test_a_removed_search_can_be_taken_back(env, me):
    post(env, me, f"{PAGE}/searches", op="keep", back="about=genomics")
    number = re.search(r'id="kept-(\d+)"', page(me, f"{PAGE}?saved=1"))[1]
    post(env, me, f"{PAGE}/searches", op="drop", search=number)
    html = page(me)
    assert "Search removed." in seen(html) and 'name="search_query" value="about=genomics"' in html and 'id="kept-' not in page(me, f"{PAGE}?saved=1")
    post(env, me, f"{PAGE}/searches", op="keep", search_query="about=genomics")
    assert 'href="/work/discover?about=genomics"' in page(me, f"{PAGE}?saved=1")


def test_a_subject_we_do_not_know_is_said(env, me):   # U17
    post(env, me, "/work/discover/you", skill=["python"], subject="Underwater basket weaving", study="")
    assert "is shown and not compared" in seen(page(me))
    post(env, me, "/work/discover/you", skill=["python"], subject="Kinesiology", study="")
    assert "Matching now uses this" in seen(page(me))


def test_text_sizes_follow_the_readers_own():   # U11
    from pathlib import Path
    css = (Path(__file__).parents[1] / "src/gambit/web/static/discover.css").read_text(encoding="utf-8")
    assert not re.findall(r"font-size:[1-9][\d.]*px", css) and not re.findall(r"@container \([^)]*rem\)", css)


def test_a_link_with_only_the_sentence_is_a_search(me):
    first = me.get(f"{PAGE}?q=remote+bioinformatics")
    assert first.status_code == 302 and "about=bioinformatics" in first.headers["Location"]
    assert me.get(first.headers["Location"]).status_code == 200 and me.get(f"{PAGE}?q=...").status_code == 200   # and nothing to read is no loop


def test_the_level_read_from_a_resume_is_asked_about_once_and_again_when_it_changes(env, me):
    owner_text = "SAM LEE\nEducation\nPhD in Neuroscience, Test University, expected 2028\nBA Psychology, Test College, 2022\nSkills: Python, R"
    assert post(env, me, f"{PAGE}/resume", resume=owner_text).status_code == 303
    html = page(me)
    assert "studying for a PhD in Neuroscience now, with a finished Bachelor&#39;s degree in Psychology" in html and "Is that right?" in html
    mark = re.search(r'name="reading" value="([0-9a-f]{24})"', html)[1]
    assert post(env, me, f"{PAGE}/matching", op="level_ok", reading="0" * 24).status_code == 400   # an answer to another reading
    assert post(env, me, f"{PAGE}/matching", op="level_ok", reading=mark).status_code == 303
    assert "Is that right?" not in page(me)


def test_a_level_we_cannot_tell_is_asked_for(env, me):
    post(env, me, f"{PAGE}/resume", resume="SAM LEE\nEducation\nBiology at Test Academy\nSkills: Python, R")
    html = page(me)
    assert "We could not tell your level from your résumé" in html and "Choose your level" in html
    assert "could not tell your level from it" in page(me, "/work/discover/you")


def test_toward_my_goals_is_off_and_what_was_chosen_is_kept(env, me):   # 2026-12-23: not reliable enough on people it was not built for
    env.app.config["DISCOVER_GOALS"] = True
    post(env, me, f"{PAGE}/you", skill=["python"], goal=["neuroscience"], degree="none", student="undergraduate")
    env.app.config["DISCOVER_GOALS"] = False
    html = page(me, f"{PAGE}?sort=goals")
    assert not any(w in seen(html) for w in ("Toward my goals", "Further off", "toward your goal", "Toward Neuroscience")) and "Where you want to go" not in page(me, f"{PAGE}/you")
    post(env, me, f"{PAGE}/you", skill=["python", "crispr"], degree="none", student="undergraduate")
    env.app.config["DISCOVER_GOALS"] = True
    assert "Toward my goals" in seen(page(me, PAGE))


def test_toward_my_goals_keeps_next_steps_apart_from_the_rest(env, me):   # 2026-12-23
    env.app.config["DISCOVER_GOALS"] = True
    post(env, me, f"{PAGE}/you", skill=["python", "crispr"], goal=["neuroscience"], degree="none", student="undergraduate")
    text = seen(page(me, f"{PAGE}?sort=goals"))
    assert "Further off" in text and ("Good next steps toward Neuroscience" in text or "Nothing here is a clear next step toward Neuroscience yet" in text)
    assert "Further off" not in seen(page(me, f"{PAGE}?sort=newest"))
