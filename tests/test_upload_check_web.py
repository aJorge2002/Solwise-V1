"""M5.2: upload once, check how the file was read, answer on the same page, then analyse.

The file is held in memory for its owner (``gambit.web.held_uploads``) between the upload and "Looks right, analyse",
so it is never attached twice. Real Flask routes; fake Supabase and Groq; synthetic files; no network."""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from test_financial_upload_web import SAMPLE, FinEnv, text

from gambit.web.held_uploads import HOLD_SECONDS, HeldUploads

FIXTURES = Path(__file__).parent / "fixtures" / "books_import"
EXPORT = (FIXTURES / "accounting_export_single.csv").read_bytes()  # a QuickBooks-style export, one period
REJECTED = (FIXTURES / "conflicting_subtotal.csv").read_bytes()  # the importer refuses it
AMBIGUOUS = (FIXTURES / "ambiguous_labels.csv").read_bytes()  # asks about a period and two labels


class Clock:
    def __init__(self) -> None:
        self.now = 50_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def env(tmp_path):
    env = FinEnv(tmp_path)
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    return env


def held_store(env) -> HeldUploads:
    return env.app.extensions["gambit"].held_uploads


def upload(env, client, data=EXPORT, *, name="pl.csv", label="Sample Bakery", units=None, csrf=True):
    form = {"csrf": env.csrf(client) if csrf else "", "business_label": label, "file": (io.BytesIO(data), name)}
    if units is not None:
        form["unit_scale"] = units
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def check_path(response) -> str:
    assert response.status_code == 302, text(response)[:400]
    path = response.headers["Location"].split("?")[0]
    assert re.fullmatch(r"/financials/check/[A-Za-z0-9_-]{16,32}", path), path
    return path


def post(env, client, path, data=None, *, csrf=True, **kwargs):
    form = dict(data or {})
    if csrf:
        form["csrf"] = env.csrf(client)
    return client.post(path, data=form, **kwargs)


def saved_reports(env, client) -> list[str]:
    return re.findall(r'href="/financials/reports/([A-Za-z0-9_-]+)"', text(client.get("/financials")))


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


# ---------------------------------------------------------------- upload holds the file


def test_an_upload_is_held_and_goes_to_the_check_page_with_nothing_saved(env, alice):
    path = check_path(upload(env, alice))
    assert len(held_store(env)) == 1
    assert saved_reports(env, alice) == []
    page = alice.get(path)
    assert page.status_code == 200 and "no-store" in page.headers.get("Cache-Control", "")
    assert "<h1>Check your data</h1>" in text(page)


def test_a_file_the_importer_cannot_read_is_explained_and_nothing_is_held(env, alice):
    response = upload(env, alice, REJECTED)
    assert response.status_code == 422 and "could not be analyzed" in text(response)
    assert len(held_store(env)) == 0


@pytest.mark.parametrize("data, name, words", [
    (b"", "empty.csv", "empty"), (b"PK\x03\x04rest", "book.xlsx", "Excel"), (b"%PDF-1.7", "p.pdf", "PDF"),
    (b"a,b\n1,2\n", "notes.txt", ".csv"),
])
def test_unacceptable_files_are_refused_before_anything_is_held(env, alice, data, name, words):
    response = upload(env, alice, data, name=name)
    assert response.status_code == 400 and words in text(response)
    assert len(held_store(env)) == 0


def test_a_new_upload_replaces_the_older_check(env, alice):
    first = check_path(upload(env, alice))
    second = check_path(upload(env, alice, SAMPLE))
    assert alice.get(first).status_code == 404
    assert alice.get(second).status_code == 200


# ---------------------------------------------------------------- the check page


def test_the_check_page_shows_the_summary_preview_lines_and_questions(env, alice):
    page = text(alice.get(check_path(upload(env, alice))))
    assert "pl.csv" in page and "accounts in rows, periods in columns" in page
    assert "Held until" in page and "Cancel and delete file" in page
    preview = page.split('id="check-preview"', 1)[1].split("</section>", 1)[0]
    assert "Sample Bakery LLC (synthetic)" in preview and "<th scope=\"col\">B</th>" in preview
    lines = page.split('id="check-lines"', 1)[1].split("</section>", 1)[0]
    assert "4000 Sales" in lines and "matched by its name" in lines and "under its section heading" in lines
    assert "Total Payroll Expenses" in lines  # left out, with its reason
    assert "How are the amounts written?" in page


def test_the_units_question_uses_a_real_cell_from_the_file(env, alice):
    page = text(alice.get(check_path(upload(env, alice))))
    units = page.split('id="check-units"', 1)[1].split("</fieldset>", 1)[0]
    assert "Cell B7 says 80,000.00." in units
    assert "$80,000.00" in units and "$80,000,000.00" in units and "$80,000,000,000.00" in units


def test_analyse_is_refused_until_the_units_are_chosen(env, alice):
    path = check_path(upload(env, alice))
    page = text(alice.get(path))
    assert re.search(r'<button[^>]*disabled[^>]*>\s*<span class="btn-label">Answer the questions above first', page)
    refused = post(env, alice, path + "/analyse")
    assert refused.status_code == 400 and "Choose how the amounts are written." in text(refused)
    assert saved_reports(env, alice) == [] and len(held_store(env)) == 1


def test_answering_units_then_analysing_saves_the_report_and_deletes_the_held_file(env, alice):
    path = check_path(upload(env, alice))
    answered = post(env, alice, path + "/answers", {"unit_scale": "1"})
    assert answered.status_code == 302 and answered.headers["Location"].endswith(path)
    done = post(env, alice, path + "/analyse")
    assert done.status_code == 302 and "/financials/reports/" in done.headers["Location"]
    assert len(held_store(env)) == 0
    assert alice.get(path).status_code == 404
    report = text(alice.get(done.headers["Location"]))
    assert "Upload a newer statement" in report


def test_units_given_with_the_upload_are_kept(env, alice):
    path = check_path(upload(env, alice, units="1000"))
    units = text(alice.get(path)).split('id="check-units"', 1)[1].split("</fieldset>", 1)[0]
    assert re.search(r'value="1000"[^>]*checked', units)


def test_a_category_change_takes_effect_and_says_you_chose(env, alice):
    path = check_path(upload(env, alice, units="1"))
    page = text(alice.get(path))
    key = re.search(r'name="cat:([^"]+)"[^>]*>(?:(?!</select>).)*6300 Advertising|6300 Advertising.*?name="cat:([^"]+)"', page, re.S)
    cat_name = next(g for g in key.groups() if g)
    changed = post(env, alice, path + "/answers", {f"cat:{cat_name}": "other_expense"})
    assert changed.status_code == 302
    lines = text(alice.get(path)).split('id="check-lines"', 1)[1].split("</section>", 1)[0]
    advertising = lines.split("6300 Advertising", 1)[1].split("</li>", 1)[0]
    assert "you chose" in advertising and re.search(r'value="other_expense"[^>]*selected', advertising)


def test_questions_are_answered_on_the_page_without_attaching_the_file_again(env, alice):
    path = check_path(upload(env, alice, AMBIGUOUS, units="1"))
    page = text(alice.get(path))
    assert "attach" not in page.lower()
    ids = re.findall(r'name="ans:([^"]+)" value="([^"]+)"', page)
    assert ids
    first_id, first_value = ids[0]
    answered = post(env, alice, path + "/answers", {f"ans:{first_id}": first_value})
    assert answered.status_code == 302
    assert dict(held_store(env).get(*owner_and_id(env, path)).answers).get(first_id) == first_value


def owner_and_id(env, path):
    upload_id = path.rsplit("/", 1)[1]
    record = next(r for r in held_store(env)._records.values() if r.upload_id == upload_id)
    return record.owner_id, upload_id


# ---------------------------------------------------------------- refused answers change nothing


@pytest.mark.parametrize("field, value", [
    ("ans:category_overrides:not on the page", "opex"),
    ("ans:" + "x" * 400, "opex"),
    ("unit_scale", "7"),
    ("cat:not-a-line", "opex"),
    ("cat:sales", "salary"),
])
def test_a_forged_or_invalid_answer_is_refused_and_changes_nothing(env, alice, field, value):
    path = check_path(upload(env, alice))
    before = held_store(env).get(*owner_and_id(env, path))
    refused = post(env, alice, path + "/answers", {field: value})
    assert refused.status_code == 400 and "Nothing was changed." in text(refused)
    after = held_store(env).get(*owner_and_id(env, path))
    assert (after.unit_scale, dict(after.answers), dict(after.category_changes)) == \
           (before.unit_scale, dict(before.answers), dict(before.category_changes))


# ---------------------------------------------------------------- only the owner, only for 15 minutes


def test_another_account_gets_not_found_everywhere_and_the_check_is_untouched(env, alice):
    path = check_path(upload(env, alice, units="1"))
    bob = env.signed_in("bob@test.co")
    assert bob.get(path).status_code == 404
    for action in ("/answers", "/analyse", "/cancel"):
        assert post(env, bob, path + action, {"unit_scale": "1000"}).status_code == 404, action
    assert alice.get(path).status_code == 200 and len(held_store(env)) == 1


def test_a_check_expires_after_fifteen_minutes(env, alice):
    path = check_path(upload(env, alice, units="1"))
    env.clock.now += HOLD_SECONDS
    gone = alice.get(path)
    assert gone.status_code == 404 and "This check isn&#39;t available" in text(gone) or "This check isn't available" in text(gone)
    assert post(env, alice, path + "/analyse").status_code == 404
    assert saved_reports(env, alice) == []


@pytest.mark.parametrize("upload_id", ["short", "x" * 33, "has.dot.in.it.abcdef", "%2e%2e"])
def test_malformed_check_ids_are_not_found(env, alice, upload_id):
    assert alice.get(f"/financials/check/{upload_id}").status_code == 404


def test_cancel_deletes_the_file_and_says_so_on_the_dashboard(env, alice):
    path = check_path(upload(env, alice))
    cancelled = post(env, alice, path + "/cancel")
    assert cancelled.status_code == 302 and cancelled.headers["Location"].endswith("/workspace")
    assert len(held_store(env)) == 0
    assert "Your file was deleted. Nothing was saved." in text(alice.get("/workspace"))


@pytest.mark.parametrize("action", ["/answers", "/analyse", "/cancel"])
def test_every_check_action_needs_the_csrf_token_and_the_same_site(env, alice, action):
    path = check_path(upload(env, alice, units="1"))
    assert post(env, alice, path + action, csrf=False).status_code == 403
    assert post(env, alice, path + action, headers={"Origin": "https://evil.example"}).status_code == 403
    assert len(held_store(env)) == 1


def test_a_signed_out_visitor_is_sent_to_sign_in(env, alice):
    path = check_path(upload(env, alice))
    visitor = env.app.test_client()
    response = visitor.get(path)
    assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_the_held_store_being_full_is_explained_and_nothing_is_held(env, alice):
    store = held_store(env)
    for n in range(store._max_held):
        store.hold(owner_id=f"other{n}", business_id=None, business_label="", filename="x.csv", data=b"a\n")
    response = upload(env, alice)
    assert response.status_code == 503
    assert "Too many files are being checked right now." in text(response)


# ---------------------------------------------------------------- analysing


def test_analysing_the_same_file_twice_shows_the_saved_report(env, alice):
    first = post(env, alice, check_path(upload(env, alice, units="1")) + "/analyse")
    second = post(env, alice, check_path(upload(env, alice, units="1")) + "/analyse")
    assert first.headers["Location"] == second.headers["Location"]
    assert "already analyzed this exact file" in text(alice.get(second.headers["Location"]))
    assert len(held_store(env)) == 0


def test_the_ai_explanation_runs_only_when_ticked_at_analyse(env, alice):
    post(env, alice, check_path(upload(env, alice, SAMPLE, units="1")) + "/analyse")
    assert env.ledger_rows() == []
    post(env, alice, check_path(upload(env, alice, SAMPLE, label="Again", units="1")) + "/analyse", {"ai_consent": "1"})
    assert env.ledger_rows()  # a cost row: the explanation was requested (or reused) through the ledger


def test_a_cell_with_markup_is_shown_as_text(env, alice):
    data = b',FY2024\n<script>alert(1)</script>,"1,000.00"\nIncome tax,0.00\n'
    response = upload(env, alice, data, units="1")
    if response.status_code == 302:
        page = text(alice.get(check_path(response)))
    else:
        page = text(response)
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page
