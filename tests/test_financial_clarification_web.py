"""M3.2B answers, held since M5.2: answering the importer's questions on the check page.

An upload the importer cannot settle on its own (an ambiguous total, an unclear category, a sign convention, a fiscal
period) is held in memory for its owner while they check it. The check page shows the importer's actual questions; the
owner answers them there, in as many rounds as it takes, and the file is never attached again. "Looks right, analyse"
runs only when nothing is left open.

The file lives in memory only, for its owner, for at most 15 minutes: no raw file on disk, in a cookie or in the session.
Every answer is validated server-side against the questions on the page now, so unknown, forged, invalid and excess
answers change nothing. Answers belong to one held upload of one account, so they cannot move to another file or person.

All data is synthetic, databases are temporary, real sockets are blocked and no AI provider is contacted."""

from __future__ import annotations

import csv
import html as htmllib
import io
import json
import re
import sqlite3
from pathlib import Path

import pytest
from test_business_financials_web import BizEnv
from test_financial_import_gate_web import _reports_in_db
from test_financial_upload_web import SAMPLE, FinEnv, finish_upload, text

FIXTURES = Path(__file__).parent / "fixtures" / "books_import"
EXACT = "1"
CANARY = "CANARY-ACCT-7781"


def long_variant(total_row_amount: str = "6,000.00", account: str = "Total Wine purchases") -> bytes:
    """A non-native long layout with a total-looking row among other operating-expense lines: is it the total of
    them, or a separate line? Every other category is stated (zero where none), so the engine can complete."""
    rows = [["Start Date", "End Date", "Account", "Category", "Amount"],
            ["2024-01-01", "2024-12-31", "Sales", "Revenue", "40,000.00"],
            ["2024-01-01", "2024-12-31", "Refunds", "Revenue adjustments", "0.00"],
            ["2024-01-01", "2024-12-31", "Materials", "Cost of goods sold", "15,000.00"],
            ["2024-01-01", "2024-12-31", "Rent", "Operating expenses", "6,000.00"],
            ["2024-01-01", "2024-12-31", account, "Operating expenses", total_row_amount],
            ["2024-01-01", "2024-12-31", "Interest income", "Other income", "0.00"],
            ["2024-01-01", "2024-12-31", "Bank fees", "Other expenses", "0.00"],
            ["2024-01-01", "2024-12-31", "Income tax", "Tax", "0.00"]]
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return buffer.getvalue().encode("utf-8")


AMBIGUOUS_LABELS = (FIXTURES / "ambiguous_labels.csv").read_bytes()  # FY2024 period; Payroll and Sundry categories
COSTS_NEGATIVE = (FIXTURES / "costs_negative.csv").read_bytes()  # costs written as negatives
# The same without its "Net income" row: nothing then proves the missing categories are zero (2026-10-12).
COSTS_NEGATIVE_NO_NET = COSTS_NEGATIVE.replace(b'Net income,"25,000"', b"")


# ---------------------------------------------------------------- the check page, as a browser uses it


def answers_form(page: str) -> str:
    """The check page's answers form (questions, units and line changes)."""
    return page.split('/answers">', 1)[1].split("</form>", 1)[0]


def check_url(page: str) -> str:
    return re.search(r'action="(/financials/check/[A-Za-z0-9_-]{16,32})/answers"', page).group(1)


def question_ids(page: str) -> list[str]:
    """The ids of the questions still OPEN on the page (radio and text names), in page order, without duplicates.
    Answered questions stay on the page so the owner can change them; they are marked and left out here."""
    open_parts = [part for part in answers_form(page).split("<fieldset")[1:] if "is-answered" not in part.split(">", 1)[0]]
    names = [htmllib.unescape(n) for part in open_parts
             for n in re.findall(r'<input type="(?:radio|text)"[^>]*name="((?:ans|txt):[^"]+)"', part)]
    ordered: list[str] = []
    for name in names:
        qid = name.split(":", 1)[1]
        if qid not in ordered:
            ordered.append(qid)
    return ordered


def option_values(page: str, qid: str) -> list[str]:
    return [htmllib.unescape(v) for v in re.findall(
        r'<input type="radio" name="ans:' + re.escape(htmllib.escape(qid)) + r'"[^>]*value="([^"]*)"', answers_form(page))]


def chosen(page: str, qid: str) -> str | None:
    found = re.search(r'<input type="radio" name="ans:' + re.escape(htmllib.escape(qid)) + r'" value="([^"]*)" checked', answers_form(page))
    return htmllib.unescape(found.group(1)) if found else None


def post(env, client, data: bytes, fields: dict[str, str], *, csrf: str | None = None):
    form = {"csrf": csrf or env.csrf(client), **fields, "file": (io.BytesIO(data), "statement.csv")}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def first_upload(env, client, data: bytes, *, units: str = EXACT, extra: dict[str, str] | None = None):
    """Upload, then (M5.2) go straight to "Looks right, analyse": a report redirect, or the check page saying why not."""
    csrf = env.csrf(client)
    response = post(env, client, data, {"unit_scale": units, "business_label": "Sample Co", **(extra or {})}, csrf=csrf)
    return finish_upload(client, response, csrf)


def save_answers(env, client, page: str, fields: dict[str, object]):
    """Post the check page's answers form with these raw fields (the file is never attached again)."""
    return client.post(check_url(page) + "/answers", data={"csrf": env.csrf(client), **fields})


def answer(env, client, page: str, choose: dict[str, str], *, consent: bool = False):
    """Save the owner's choices on the check page, then choose "Looks right, analyse". Returns the analyse response,
    or the refusal when the answers could not be used."""
    saved = save_answers(env, client, page, {f"ans:{k}": v for k, v in choose.items()})
    if saved.status_code != 302:
        return saved
    form = {"csrf": env.csrf(client)}
    if consent:
        form["ai_consent"] = "1"
    return client.post(check_url(page) + "/analyse", data=form)


def stored_metrics(tmp_path, *names: str, report_id: str | None = None) -> dict[str, str]:
    with sqlite3.connect(tmp_path / "books.db") as conn:
        query, args = ("SELECT report_json FROM reports WHERE id = ?", (report_id,)) if report_id else (
            "SELECT report_json FROM reports ORDER BY created_at DESC LIMIT 1", ())
        report = json.loads(conn.execute(query, args).fetchone()[0])
    found: dict[str, str] = {}
    for metric in report["metrics"]:
        name = metric["id"].split(".")[0]
        if name in names and metric.get("value") is not None:
            found[name] = metric["value"]
    return found


def nothing_saved(tmp_path) -> bool:
    workspaces = 0
    if (tmp_path / "books.db").exists():
        with sqlite3.connect(tmp_path / "books.db") as conn:
            workspaces = conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0]
    return _reports_in_db(tmp_path) == 0 and workspaces == 0


@pytest.fixture
def alice(tmp_path):
    env = FinEnv(tmp_path)
    return env, env.signed_in("alice@test.co"), tmp_path


# ---------------------------------------------------------------- the questions are shown, nothing is saved


def test_an_ambiguous_total_shows_the_importers_question_and_saves_nothing(alice):
    env, client, tmp_path = alice
    response = first_upload(env, client, long_variant())
    page = text(response)
    assert response.status_code == 400 and response.headers["Cache-Control"] == "no-store"
    assert "<h1>Check your data</h1>" in page and "Answer the questions marked required." in page
    assert "looks like a total" in page and "Total Wine purchases" in page  # the importer's own wording, with the label as written
    assert "row_role:6" in question_ids(page) and option_values(page, "row_role:6") == ["subtotal", "detail"]
    assert "A total of other lines" in page and "A separate line" in page  # its option labels
    assert not re.search(r'<input type="radio" name="ans:[^"]*"[^>]*checked', page)  # nothing is answered for the owner
    assert 'type="file"' not in page and "attach" not in page.lower()  # M5.2: the file is held, never attached again
    assert nothing_saved(tmp_path) and env.model.calls == []


def test_the_check_page_keeps_the_unit_choice_and_label_and_never_ticks_the_ai_box(alice):
    env, client, _ = alice
    page = text(first_upload(env, client, long_variant(), units="1000000"))
    units = page.split('id="check-units"', 1)[1].split("</fieldset>", 1)[0]
    assert re.findall(r'value="(\d+)"[^>]*checked', units) == ["1000000"]  # the owner's choice, kept
    assert "Sample Co" in page.split('id="check-summary-title"', 1)[1].split("</dl>", 1)[0]  # the label survives
    consent = re.search(r'<input[^>]*name="ai_consent"[^>]*>', page).group(0)
    assert "checked" not in consent  # the owner ticks it at "Looks right, analyse", never silently set


# ---------------------------------------------------------------- the completion criterion


@pytest.mark.parametrize("choice, opex, operating_profit", [("subtotal", "6000.00", "19000.00"), ("detail", "12000.00", "13000.00")])
def test_answer_on_the_check_page_and_get_a_correct_saved_report(alice, choice, opex, operating_profit):
    """Sales 40,000 - materials 15,000 - rent 6,000 = 19,000 if the "Total ..." row only totals the rent line;
    if it is a separate 6,000 line the owner confirmed, expenses are 12,000 and profit 13,000."""
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    final = answer(env, client, page, {"row_role:6": choice})
    report_id = env.report_id(final)  # saved: a redirect to the dashboard
    got = stored_metrics(tmp_path, "net_revenue", "operating_expenses", "operating_profit", "net_profit")
    assert got == {"net_revenue": "40000.00", "operating_expenses": opex, "operating_profit": operating_profit, "net_profit": operating_profit}
    dashboard = text(client.get(final.headers["Location"]))
    assert f"${int(float(operating_profit)):,}.00" in dashboard and report_id in final.headers["Location"]


def test_a_wrong_total_answer_fails_reconciliation_and_saves_no_report(alice):
    """Saying a 300.00 row totals a 6,000.00 line cannot reconcile: the engine blocks it, nothing is saved, the file
    stays held, and the other answer then works without uploading again."""
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant(total_row_amount="300.00")))
    final = answer(env, client, page, {"row_role:6": "subtotal"})
    assert final.status_code == 422 and "Nothing was saved" in text(final)
    assert _reports_in_db(tmp_path) == 0
    correct = answer(env, client, page, {"row_role:6": "detail"})  # the other answer is a legitimate 6,300.00 line
    env.report_id(correct)
    assert stored_metrics(tmp_path, "operating_expenses")["operating_expenses"] == "6300.00"


# ---------------------------------------------------------------- missing and partial answers


def test_analysing_without_answers_asks_again_and_saves_nothing(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    for _ in range(2):
        again = answer(env, client, page, {})
        assert again.status_code == 400 and "row_role:6" in question_ids(text(again))
    assert nothing_saved(tmp_path)


def test_several_rounds_keep_earlier_answers_and_only_ask_what_is_left(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, AMBIGUOUS_LABELS))
    assert question_ids(page)[:3] == ["periods:fiscal_year_end", "category:payroll", "category:sundry"]
    page2 = text(answer(env, client, page, {"periods:fiscal_year_end": "12"}))
    assert [q for q in question_ids(page2) if q.startswith(("period", "category"))] == ["category:payroll", "category:sundry"]
    assert "answered, you can change it" in page2  # the period answer stays visible and changeable
    page3 = text(answer(env, client, page2, {"category:payroll": "cogs"}))
    assert chosen(page3, "category:payroll") == "cogs"
    assert [q for q in question_ids(page3) if q.startswith(("period", "category"))] == ["category:sundry"]
    assert nothing_saved(tmp_path)  # three rounds, still unanswered: nothing saved
    final = answer(env, client, page3, {"category:sundry": "opex"})  # the earlier answers were kept on the server
    env.report_id(final)
    assert stored_metrics(tmp_path, "total_revenue", "cost_of_goods_sold", "operating_expenses") == {
        "total_revenue": "60000.00", "cost_of_goods_sold": "12000.00", "operating_expenses": "500.00"}  # payroll=cogs, sundry=opex


def test_all_answers_at_once_work_too_and_the_choice_changes_the_figures(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, AMBIGUOUS_LABELS))
    both = {"periods:fiscal_year_end": "12", "category:payroll": "opex", "category:sundry": "opex"}
    env.report_id(answer(env, client, page, both))
    assert stored_metrics(tmp_path, "cost_of_goods_sold", "operating_expenses") == {"operating_expenses": "12500.00"}  # no COGS lines at all: not zero


def test_a_fiscal_year_end_can_be_typed_and_a_bad_one_is_refused(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, AMBIGUOUS_LABELS))
    fields = {"txt:periods:fiscal_year_end": "next tuesday", "ans:category:payroll": "opex", "ans:category:sundry": "opex"}
    bad = save_answers(env, client, page, fields)
    assert bad.status_code == 400 and "Nothing was changed." in text(bad) and nothing_saved(tmp_path)
    assert save_answers(env, client, page, {**fields, "txt:periods:fiscal_year_end": "December"}).status_code == 302
    env.report_id(client.post(check_url(page) + "/analyse", data={"csrf": env.csrf(client)}))
    assert stored_metrics(tmp_path, "total_revenue")["total_revenue"] == "60000.00"


# ---------------------------------------------------------------- optional questions never become zero


def test_an_optional_answer_is_applied_and_an_unanswered_one_is_never_assumed_zero(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, COSTS_NEGATIVE_NO_NET))
    assert "signs:costs" in question_ids(page) and "missing:revenue_adjustment" in question_ids(page)
    assert "(optional)" in answers_form(page)  # the optional ones are marked as such
    skipped = answer(env, client, page, {"signs:costs": "yes"})  # the optional questions left alone
    first = env.report_id(skipped)
    got = stored_metrics(tmp_path, "total_revenue", "cost_of_goods_sold", "operating_expenses", "net_revenue", report_id=first)
    assert got == {"total_revenue": "100000.00", "cost_of_goods_sold": "40000.00", "operating_expenses": "30000.00"}  # no net revenue: refunds unknown
    page = text(first_upload(env, client, COSTS_NEGATIVE_NO_NET))  # the first file was deleted when it was saved: upload again
    declared = answer(env, client, page, {"signs:costs": "yes", "missing:revenue_adjustment": "zero"})
    second = env.report_id(declared)
    assert second != first and stored_metrics(tmp_path, "net_revenue", report_id=second)["net_revenue"] == "100000.00"  # only because the owner declared it zero


# ---------------------------------------------------------------- forged, invalid and excess answers change nothing


def held_answers(env) -> list[dict[str, str]]:
    return [dict(r.answers) for r in env.app.extensions["gambit"].held_uploads._records.values()]


@pytest.mark.parametrize("forged", [
    {"ans:category:not-a-question": "opex"},  # an id the importer never asked
    {"ans:unit_scale": "1000"},  # the units are the owner's own choice, never an answer
    {"ans:currency": "EUR"},
    {"ans:accounting_basis:extra": "cash"},
    {"ans:": "x"},
])
def test_an_answer_to_a_question_that_was_not_asked_is_refused(alice, forged):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    response = save_answers(env, client, page, {"ans:row_role:6": "detail", **forged})
    assert response.status_code == 400 and "Nothing was changed." in text(response)  # even with the genuine answer alongside it
    assert held_answers(env) == [{}] and nothing_saved(tmp_path)


@pytest.mark.parametrize("bad", ["subtotal-ish", "DETAIL", "detail ", "yes", "1", "opex", "x" * 65, "detail\nsubtotal"])
def test_an_invalid_value_for_a_real_question_is_refused_and_the_questions_stay(alice, bad):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    response = save_answers(env, client, page, {"ans:row_role:6": bad})
    html = text(response)
    assert response.status_code == 400 and "Nothing was changed." in html and nothing_saved(tmp_path)
    assert "row_role:6" in question_ids(html) and held_answers(env) == [{}]  # still asked, nothing stored


def test_a_blank_answer_is_simply_no_answer(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    assert save_answers(env, client, page, {"ans:row_role:6": ""}).status_code == 302
    assert held_answers(env) == [{}] and "row_role:6" in question_ids(text(client.get(check_url(page))))


def test_conflicting_values_for_one_question_are_refused(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    response = save_answers(env, client, page, {"ans:row_role:6": ["subtotal", "detail"]})
    assert response.status_code == 400 and held_answers(env) == [{}] and nothing_saved(tmp_path)


def test_too_many_answers_are_refused(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    response = save_answers(env, client, page, {f"ans:q{i}": "x" for i in range(500)})
    assert response.status_code == 400 and held_answers(env) == [{}] and nothing_saved(tmp_path)


def test_the_files_own_units_cannot_be_answered_around(alice):
    env, client, tmp_path = alice
    data = long_variant().replace(b"Start Date,End Date,Account,Category,Amount", b"Start Date,End Date,Account,Category,Amount (in thousands)")
    first = first_upload(env, client, data, units=EXACT)
    html = text(first)
    # The file says thousands, the owner said exact: "Looks right, analyse" is refused until the owner picks the
    # file's own units. No answer can change what the file declares.
    assert first.status_code == 400 and "Fix the problems marked Must fix." in html
    assert save_answers(env, client, html, {"ans:unit_scale": "1"}).status_code == 400
    assert nothing_saved(tmp_path)


# ---------------------------------------------------------------- answers belong to one held upload, one account


def test_answers_belong_to_the_held_upload_and_a_new_upload_starts_fresh(alice):
    """M5.2 replaces the signed source token: the server holds the bytes, so an answer can only ever apply to the
    file it was given for. A changed file is a new upload, with its own check page and no answers."""
    env, client, tmp_path = alice
    page_original = text(first_upload(env, client, long_variant(total_row_amount="6,000.00")))
    assert save_answers(env, client, page_original, {"ans:row_role:6": "detail"}).status_code == 302
    page_changed = text(first_upload(env, client, long_variant(total_row_amount="300.00")))  # same question, different file
    assert check_url(page_changed) != check_url(page_original)
    assert client.get(check_url(page_original)).status_code == 404  # the older upload is gone, with its answers
    assert chosen(page_changed, "row_role:6") is None and held_answers(env) == [{}]  # nothing carried over
    assert save_answers(env, client, page_original, {"ans:row_role:6": "detail"}).status_code == 404
    assert nothing_saved(tmp_path)


def test_each_account_gets_only_its_own_check_and_report(tmp_path):
    env = FinEnv(tmp_path)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    a_page = text(first_upload(env, alice, long_variant()))
    assert bob.get(check_url(a_page)).status_code == 404  # Alice's check is not Bob's
    assert bob.post(check_url(a_page) + "/answers", data={"csrf": env.csrf(bob), "ans:row_role:6": "subtotal"}).status_code == 404
    a_report = env.report_id(answer(env, alice, a_page, {"row_role:6": "detail"}))
    b_page = text(first_upload(env, bob, long_variant()))
    assert "row_role:6" in question_ids(b_page) and chosen(b_page, "row_role:6") is None  # Alice's answer did not answer Bob's
    assert bob.get(f"/financials/reports/{a_report}").status_code == 404
    b_report = env.report_id(answer(env, bob, b_page, {"row_role:6": "subtotal"}))
    assert a_report != b_report
    with sqlite3.connect(tmp_path / "books.db") as conn:
        owners = sorted(r[0] for r in conn.execute("SELECT owner_id FROM reports"))
    assert owners == ["id-alice@test.co", "id-bob@test.co"]
    assert alice.get(f"/financials/reports/{b_report}").status_code == 404


# ---------------------------------------------------------------- nothing is kept on disk, and it stays private


def test_no_file_content_is_kept_on_disk_in_the_session_or_in_a_cookie(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant(account=f"Total {CANARY} purchases")))
    assert CANARY in page  # shown back to its own uploader only, on the check page
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert CANARY.encode() not in path.read_bytes(), path  # no temp copy, no database row
    with client.session_transaction() as sess:
        assert CANARY not in json.dumps(dict(sess), default=str)  # not in the session either
    assert all(CANARY not in (c.value or "") for c in client._cookies.values()) if hasattr(client, "_cookies") else True
    assert nothing_saved(tmp_path)


def test_the_check_actions_need_the_csrf_token_and_the_same_origin_and_a_signed_in_owner(alice):
    env, client, tmp_path = alice
    page = text(first_upload(env, client, long_variant()))
    url = check_url(page)
    forged = client.post(url + "/answers", data={"csrf": "wrong", "ans:row_role:6": "detail"})
    cross = client.post(url + "/answers", data={"csrf": env.csrf(client), "ans:row_role:6": "detail"},
                        headers={"Origin": "https://evil.example"})
    assert forged.status_code == 403 and cross.status_code == 403 and held_answers(env) == [{}]
    visitor = env.app.test_client().post(url + "/answers", data={"ans:row_role:6": "detail"})
    assert visitor.status_code == 302 and "/login" in visitor.headers["Location"] and held_answers(env) == [{}]
    assert nothing_saved(tmp_path)


# ---------------------------------------------------------------- the business context and the limits


def test_a_business_upload_keeps_its_business_and_creates_no_workspace_until_it_is_saved(tmp_path):
    env = BizEnv(tmp_path).seed()
    client = env.signed_in("alice@test.co")
    biz = env.ids["Harbor Yoga Studio"]
    page = text(env.upload_for(client, biz, long_variant(), label="Harbor books"))
    summary = page.split('id="check-summary-title"', 1)[1].split("</dl>", 1)[0]
    assert "Linked business" in summary and "Harbor Yoga Studio" in summary
    assert env.workspaces() == []  # asking questions creates nothing
    page2 = text(answer(env, client, page, {}))  # an unanswered round: still nothing
    assert env.workspaces() == [] and "row_role:6" in question_ids(page2)
    env.report_id(answer(env, client, page2, {"row_role:6": "detail"}))
    assert env.workspaces() == [("id-alice@test.co", biz, "Harbor Yoga Studio")]  # linked only when the report was saved
    assert "Harbor books" in text(env.page(client, biz))


def test_the_business_is_fixed_at_upload_and_cannot_be_changed_by_the_answers_form(tmp_path):
    env = BizEnv(tmp_path).seed()
    client = env.signed_in("alice@test.co")
    biz = env.ids["Harbor Yoga Studio"]
    page = text(env.upload_for(client, biz, long_variant()))
    saved = save_answers(env, client, page, {"business_id": "biz_" + "0" * 32, "ans:row_role:6": "detail"})
    assert saved.status_code == 302  # the extra field is ignored: the held record keeps the business it was uploaded for
    env.report_id(client.post(check_url(page) + "/analyse", data={"csrf": env.csrf(client)}))
    assert env.workspaces() == [("id-alice@test.co", biz, "Harbor Yoga Studio")]


def test_the_report_limit_and_upload_checks_still_apply_before_any_question(alice, monkeypatch):
    env, client, tmp_path = alice
    from gambit.web import financials

    monkeypatch.setattr(financials, "MAX_REPORTS_PER_USER", 0)
    response = first_upload(env, client, long_variant())
    assert response.status_code == 400 and "limit" in text(response).lower() and "row_role" not in text(response)
    assert env.upload(client, b"x" * 10, name="notes.txt").status_code == 400  # file-type check unchanged


def test_valid_files_with_nothing_to_ask_go_straight_through(alice):
    env, client, tmp_path = alice
    env.report_id(env.upload(client, SAMPLE, units=EXACT))  # check page, then "Looks right, analyse": the report
    junk = env.upload(client, b"hello\nnot a statement\n", units=EXACT)
    assert junk.status_code == 422 and "could not be analyzed" in text(junk) and "Check your data" not in text(junk)  # rejected, not held
