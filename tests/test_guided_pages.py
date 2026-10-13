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
    assert "<h1>My files and reports</h1>" in page and "What this page is" in page
    assert "Cash flow" in page and "Balance sheet" in page and "Harbor cash" in page
    assert 'action="/financials/upload"' not in page
    assert 'href="/workspace#upload"' in page and "Upload a file" in page


def test_my_files_and_reports_says_what_to_do_when_there_is_nothing_yet(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    page = text(client.get("/financials"))
    assert "Nothing here yet." in page and 'href="/workspace#upload"' in page


def test_a_file_that_waits_to_be_checked_is_on_that_list_with_a_way_back_to_it(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    check = upload(env, client, "Solwise_03_Cash_Flow_With_Errors.csv")
    page = text(client.get("/financials"))
    assert "Needs your attention" in page and check in page and "Finish checking" in page


def test_the_six_areas_page_explains_itself_and_points_home(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    page = text(client.get("/areas"))
    assert "What this page is" in page and "&larr; Home" in page and "Dashboard" not in page


def test_the_about_page_no_longer_says_it_is_not_deployed(tmp_path):
    env = FinEnv(tmp_path)
    page = text(env.app.test_client().get("/about"))
    assert "not deployed publicly" not in page and "runs on your own computer" not in page


def test_signed_in_visitors_get_the_sidebar_and_a_way_home_on_the_info_pages(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    for path in ("/files", "/about", "/privacy"):
        page = text(client.get(path))
        assert 'id="sidebar"' in page and 'href="/workspace"' in page and "&larr; Home" in page, path


def test_signed_out_visitors_keep_the_public_layout_on_those_pages(tmp_path):
    env = FinEnv(tmp_path)
    for path in ("/files", "/about", "/privacy"):
        page = text(env.app.test_client().get(path))
        assert 'id="sidebar"' not in page and 'class="pub-nav"' in page, path
        assert "&larr; Home" not in page, path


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
    assert 'id="sidebar"' not in page and "&larr; Home" not in page      # signed out: the public layout


def test_signed_in_the_help_page_sits_inside_the_app_with_a_way_home(tmp_path):
    env = FinEnv(tmp_path)
    page = text(env.signed_in("alice@test.co").get("/help"))
    assert 'id="sidebar"' in page and "&larr; Home" in page and "Help &amp; FAQ" in page


def test_sol_is_on_the_six_areas_page_and_the_long_word_list_is_folded_away(tmp_path):
    from insights_support import DECLINING
    env = FinEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    assert 'id="sol"' in text(alice.get("/areas"))
    env.report_id(env.upload(alice, DECLINING))
    page = text(alice.get("/areas"))
    assert 'id="sol"' in page and 'class="card signals word-fold"' in page and "full word guide on the Help page" in page


def test_sols_free_search_answers_from_the_guide_for_anyone_and_calls_no_model(tmp_path):
    env = FinEnv(tmp_path)
    response = env.app.test_client().get("/help/search?q=what is gross margin")
    data = _json.loads(response.get_data(as_text=True))
    assert response.status_code == 200 and data["matches"][0]["id"] == "word-gross-margin" and data["ai"] is False
    assert _json.loads(env.app.test_client().get("/help/search?q=zxqv blorp").get_data(as_text=True))["matches"] == []
    assert env.model.calls == []


def test_the_ai_question_needs_an_account_a_token_and_costs_one_credit(tmp_path):
    from test_review_web import Reviewer
    class Bot(Reviewer):
        def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
            self.calls.append(prompt)
            return _json.dumps({"answer": "Profit is smaller because costs come off your sales."})
    bot = Bot()
    env = FinEnv(tmp_path, model=bot)
    assert env.app.test_client().post("/help/ask", data={"question": "why"}).status_code in (302, 401, 403)   # signed out: sent to sign-in
    client = env.signed_in("alice@test.co")
    assert client.post("/help/ask", data={"question": "why is profit smaller"}).status_code == 403            # no token
    assert bot.calls == []
    answer = client.post("/help/ask", data={"csrf": env.csrf(client), "question": "why is my profit smaller than my sales"})
    data = _json.loads(answer.get_data(as_text=True))
    assert answer.status_code == 200 and data["state"] == "answered" and "costs" in data["text"] and len(bot.calls) == 1
    assert env.ledger_rows()[-1][-1] == 1
