"""Step 2 of the Home redesign: every main page says what it is and what to do next, My files and reports is one list, and the old wording is gone."""
import io
from pathlib import Path

from test_financial_upload_web import FinEnv, text

HARBOR = Path(__file__).parent / "fixtures" / "harbor"


def upload(env, client, name, label="Harbor"):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": label, "unit_scale": "1", "file": (io.BytesIO((HARBOR / name).read_bytes()), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def save_all(env, client):
    cash = upload(env, client, "Solwise_03_Cash_Flow_With_Errors.csv", "Harbor cash")
    client.post(cash + "/analyse", data={"csrf": env.csrf(client)})
    bs = upload(env, client, "Solwise_02_Messy_Balance_Sheet.csv", "Harbor bs")
    client.post(bs + "/answers", data={"csrf": env.csrf(client), "ans:units": "1"})
    client.post(bs + "/analyse", data={"csrf": env.csrf(client)})


def test_my_files_and_reports_is_one_list_of_every_kind_and_has_no_second_upload_form(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    save_all(env, client)
    page = text(client.get("/financials"))
    assert "<h1>Reports</h1>" in page   # 2026-10-20 redesign
    assert "Cash flow" in page and "Balance sheet" in page and "Harbor cash" in page
    assert page.count('action="/financials/upload"') == 1   # only the shared Add reports panel, never a second form
    assert 'id="add-reports"' in page.split('action="/financials/upload"', 1)[0][-2000:]
    assert 'data-dialog-open="add-reports"' in page and "Add reports" in page


def test_my_files_and_reports_says_what_to_do_when_there_is_nothing_yet(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    page = text(client.get("/financials"))
    assert "Nothing here yet." in page and 'href="/workspace#add-reports"' in page


def test_a_file_that_waits_to_be_checked_is_on_that_list_with_a_way_back_to_it(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    check = upload(env, client, "Solwise_03_Cash_Flow_With_Errors.csv")
    page = text(client.get("/financials"))
    assert "Needs your attention" in page and check in page and "Answer and save" in page   # 2026-10-20 wording


def test_the_six_areas_page_explains_itself_and_points_home(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    page = text(client.get("/dashboard"))
    assert "You&#39;re looking at" in page or "You're looking at" in page   # the tab callout replaces the "What this page is" box (2026-10-16)
    # breadcrumb home (2026-10-15); 2026-12-20: signed in, it is the frame's one breadcrumb, not the page's own
    assert HOME_CRUMB in page and page.count('aria-label="Breadcrumb"') == 1 and 'class="crumbs"' not in page


def test_the_about_page_no_longer_says_it_is_not_deployed(tmp_path):
    env = FinEnv(tmp_path)
    page = text(env.app.test_client().get("/your-data"))
    assert "not deployed publicly" not in page and "runs on your own computer" not in page


HOME_CRUMB = '<a href="/workspace" aria-label="Back to Home"><span>Home</span></a>'


def test_signed_in_visitors_get_the_sidebar_and_a_way_home_on_the_info_pages(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    for path in ("/files", "/your-data", "/privacy"):
        page = text(client.get(path))
        assert 'class="ui-side ui-frame"' in page and 'href="/workspace"' in page, path
        # 2026-12-20: the way home is the frame's breadcrumb (one control), not a page link
        assert page.count('aria-label="Breadcrumb"') == 1 and HOME_CRUMB in page and "&larr; Overview" not in page, path


def test_signed_out_visitors_keep_the_public_layout_on_those_pages(tmp_path):
    env = FinEnv(tmp_path)
    for path in ("/files", "/your-data", "/privacy"):
        page = text(env.app.test_client().get(path))
        assert 'class="ui-side ui-frame"' not in page and 'data-fx-nav' in page, path   # 2026-12-09: the flagship nav
        assert "&larr; Overview" not in page and 'aria-label="Breadcrumb"' not in page, path


def test_stylesheet_links_change_when_the_file_changes_so_browsers_never_show_old_styles(tmp_path):
    import re
    env = FinEnv(tmp_path)
    page = text(env.app.test_client().get("/files"))
    links = re.findall(r'href="(/static/[^"]+\.css)\?v=(\d+)"', page)
    assert links and all(int(version) > 0 for _, version in links)
    assert ("/static/files.css", ) in [(path,) for path, _ in links]
    css = env.app.test_client().get(links[0][0] + "?v=" + links[0][1])
    assert css.status_code == 200


# ---------------------------------------------------------------- Help & FAQ and Sol, the helper character
import json as _json


def test_the_help_page_has_the_faq_the_word_guide_and_sol_for_everyone(tmp_path):
    env = FinEnv(tmp_path)
    page = text(env.app.test_client().get("/help"))
    assert "Questions people ask" in page and "The word guide" in page and "Net revenue" in page and 'id="sol"' in page
    assert 'class="ui-side ui-frame"' not in page and "&larr; Overview" not in page      # signed out: the public layout
    assert 'aria-label="Breadcrumb"' not in page


def test_signed_in_the_help_page_sits_inside_the_app_with_a_way_home(tmp_path):
    env = FinEnv(tmp_path)
    page = text(env.signed_in("alice@test.co").get("/help"))
    assert 'class="ui-side ui-frame"' in page and HOME_CRUMB in page and "Help &amp; FAQ" in page
    assert page.count('aria-label="Breadcrumb"') == 1 and "&larr; Overview" not in page


def test_sol_is_on_the_six_areas_page_and_the_long_word_list_is_folded_away(tmp_path):
    from insights_support import DECLINING
    env = FinEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    assert 'id="sol"' in text(alice.get("/dashboard"))
    env.report_id(env.upload(alice, DECLINING))
    page = text(alice.get("/dashboard"))
    assert 'id="sol"' in page and 'class="card signals word-fold"' in page and "full word guide on the Help page" in page


def test_sols_free_search_answers_from_the_guide_for_anyone_and_calls_no_model(tmp_path):
    env = FinEnv(tmp_path)
    response = env.app.test_client().get("/help/search?q=what is gross margin")
    data = _json.loads(response.get_data(as_text=True))
    assert response.status_code == 200 and data["matches"][0]["id"] == "word-gross-margin" and data["ai"] is False
    assert _json.loads(env.app.test_client().get("/help/search?q=zxqv blorp").get_data(as_text=True))["matches"] == []
    assert env.model.calls == []
