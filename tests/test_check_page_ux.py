"""Beta tester feedback (2026-10-15): "35 quick questions" with no reason given, "Answer the other 34 now" that did not look
openable, no way back to the upload screen, and Sol's suggestions covering the chat while typing (the JS half is in
tests/js/sol.test.cjs). Fixture: Square transactions, a sales export, switched to be read as a profit and loss, which is how
a sales file turns every column into a "which category?" question."""

from __future__ import annotations

import re
from types import SimpleNamespace
from pathlib import Path

from test_sales_web import alice, check_of, env, post, text, upload  # noqa: F401  (fixtures)

from gambit.web.check_view import GROUP_TITLES, why

SQUARE = (Path(__file__).parent / "fixtures" / "sales" / "square_transactions.csv").read_bytes()


def as_pl(env, client) -> tuple[str, str]:
    url = check_of(upload(env, client, SQUARE))
    assert post(env, client, url + "/kind", {"kind": "pl"}).status_code == 302
    return url, text(client.get(url))


# ---------------------------------------------------------------- questions: why, how many, where the rest are


def test_a_sales_file_read_as_a_pl_offers_the_switch_first(env, alice):
    url, page = as_pl(env, alice)
    card = page.split('id="check-kind-title"', 1)[1].split("</section>", 1)[0]
    assert "This looks like a sales file, not a profit and loss" in card and "Read it as a sales file" in card
    assert post(env, alice, url + "/kind", {"kind": "sales"}).status_code == 302
    assert "This looks like a Square" in text(alice.get(url))


def test_answering_moves_the_progress_on(env, alice):
    url, page = as_pl(env, alice)
    n = int(re.search(r"(\d+) questions before Solwise saves this report", page).group(1))   # 2026-10-20 redesign heading
    assert post(env, alice, url + "/answers", {"unit_scale": "1"}).status_code == 302
    page = text(alice.get(url))
    assert f"1 of {n} required answers done" in page


def test_progress_counts_required_answers_and_names_the_remaining_questions(env, alice):
    _url, page = as_pl(env, alice)
    m = re.search(r"(\d+) questions before Solwise saves this report", page)
    assert m and "quick question" not in page and "Answer the other" not in page
    n = int(m.group(1))
    assert f"0 of {n} required answers done" in page   # 2026-10-20: said once, for screen readers; no progress bar
    remaining = page.split('id="check-remaining"', 1)[1].split('class="qx-submit"', 1)[0]
    assert "Review remaining required questions" in remaining and f'<span class="count">{n - 1}</span>' in remaining
    assert "Which line is which" in remaining                              # grouped by subject
    assert remaining.count("Why we ask:") == n - 1                         # every required question says why


def test_every_question_kind_has_a_plain_reason_and_a_group():
    for qid in ("category:rent", "periods:calendar", "period:FY24", "currency", "values:x", "signs", "duplicate:4",
                "row_role:3", "missing:x", "dates"):
        group, reason = why(qid)
        assert group in GROUP_TITLES and reason.endswith(".") and len(reason) < 140
    assert why("something_new:1")[0] == "other"


def test_optional_questions_are_labelled_as_not_needed():
    page = (Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates" / "check.html").read_text(encoding="utf-8")
    assert "Optional questions: not needed for your analysis" in page


# ---------------------------------------------------------------- navigation: back, replace, no duplicates


def test_the_check_page_links_back_to_upload_and_keeps_the_file(env, alice):
    url = check_of(upload(env, alice, SQUARE))
    page = text(alice.get(url))
    # 2026-10-20: one way back, no step counter; 2026-12-20: that way back is the frame's breadcrumb to Home
    assert '<a href="/workspace" aria-label="Back to Home"><span>Home</span></a>' in page and "&larr; Overview" not in page
    assert page.count('aria-label="Breadcrumb"') == 1
    assert "Step 2 of 3" not in page
    home = text(alice.get("/workspace"))
    assert url in home                                                     # the held file is still listed on Home


def test_replacing_a_file_warns_first_then_deletes_it_and_returns_to_upload(env, alice):
    url = check_of(upload(env, alice, SQUARE))
    page = text(alice.get(url))
    replace = page.split("Wrong file? Upload a different one", 1)[1].split("</details>", 1)[0]
    assert "This deletes the file you uploaded" in replace and 'name="next" value="upload"' in replace
    done = post(env, alice, url + "/cancel", {"next": "upload"})
    assert done.status_code == 302 and done.headers["Location"].endswith("/workspace#upload")
    assert len(env.app.extensions["gambit"].held_uploads) == 0
    assert alice.get(url).status_code == 404
    assert "Choose the right file below." in text(alice.get("/workspace"))


def test_the_same_file_uploaded_twice_opens_the_held_copy_instead_of_a_second_one(env, alice):
    first = check_of(upload(env, alice, SQUARE))
    second = check_of(upload(env, alice, SQUARE))
    assert first == second and len(env.app.extensions["gambit"].held_uploads) == 1
    assert "You had already uploaded this file" in text(alice.get(second))


# ---------------------------------------------------------------- report chat: suggestions fold once it has started


def _chat_panel(env, exchanges):

    chat = SimpleNamespace(available=True, reason="", starters=["Why did profit fall?"], exchanges=exchanges, max_chars=300, draft="", sales=None,
                           use_sales=False, consent_needed=False, error=None, notice=None, latest=None)
    with env.app.test_request_context():
        return env.app.jinja_env.get_template("_chat_panel.html").render(
            chat=chat, report_id="r" * 22, ai_available=True, csrf_token="x", credits_used=0, credits_limit=20)


def test_report_chat_suggestions_are_open_before_and_folded_after_the_first_question(env):
    before = _chat_panel(env, [])
    assert "Or ask one of these" in before and "More questions you could ask" not in before
    answer = SimpleNamespace(status="answered", lead="Profit fell.", sentences=[], figures=[], uncertain=[], dropped=0,
                             next_step=None, kind="", text="")
    after = _chat_panel(env, [SimpleNamespace(question="Why?", answer=answer)])
    assert "More questions you could ask" in after and "Or ask one of these" not in after
    assert re.search(r'<details class="check-more fin-chat-more">.*Why did profit fall\?.*</details>', after, re.S)
