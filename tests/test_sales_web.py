"""M6 Tasks 9-11: a sales file through the real routes. Upload from the dashboard -> the sales check page (how each column
was read, questions, matching by hand or with an AI suggestion) -> analyse -> the sales overview -> delete names or the
upload. Owner-only, CSRF and same-site on every action; the file is held in memory as in M5.2. Synthetic files, fake
sign-in and a fake AI provider; no network."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text
from test_upload_check_web import Clock

from gambit.web import financials
from gambit.web.held_uploads import HeldUploads

FIX = Path(__file__).parent / "fixtures" / "sales"
SQUARE = (FIX / "square_item_sales.csv").read_bytes()  # net sales 9.00 + 3.25 - 4.50 = 7.75
GENERIC = (FIX / "generic_detail.csv").read_bytes()  # an unknown layout with an email column
PL = (Path(__file__).parent / "fixtures" / "books_import" / "accounting_export_single.csv").read_bytes()
REPLY = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False,
                    "columns": [{"index": 0, "field": "sale_date"}, {"index": 1, "field": "item"},
                                {"index": 4, "field": "amount"}, {"index": 5, "field": "customer_name"}]})


class FakeAI:
    instances: list["FakeAI"] = []

    def __init__(self, key):
        self.prompts, self.usage = [], None
        FakeAI.instances.append(self)

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        self.prompts.append(prompt)
        self.usage = {"prompt_tokens": 900, "completion_tokens": 100}
        return REPLY


def ai_calls() -> int:
    return sum(len(i.prompts) for i in FakeAI.instances)


@pytest.fixture
def env(tmp_path, monkeypatch):
    FakeAI.instances = []
    env = FinEnv(tmp_path)
    env.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    env.app.extensions["gambit"].client_factory = FakeAI
    return env


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def upload(env, client, data, name="sales.csv", **headers):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "Corner Cafe",
            "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data", headers=headers)


def check_of(response) -> str:
    assert response.status_code == 302, text(response)[:500]
    location = response.headers["Location"]
    assert re.fullmatch(r"/financials/check/[A-Za-z0-9_-]{16,32}", location), location
    return location


def post(env, client, path, data=None, **kw):
    return client.post(path, data={"csrf": env.csrf(client), **(data or {})}, **kw)


def sales_store(env):
    return env.app.extensions["gambit"].sales_store()


def overview_id(response) -> str:
    assert response.status_code == 302, text(response)[:800]
    return re.fullmatch(r"/sales/([A-Za-z0-9_-]{16,32})(\?.*)?", response.headers["Location"]).group(1)


def analyse_square(env, client, data=SQUARE):
    url = check_of(upload(env, client, data))
    return url, post(env, client, url + "/analyse")


# ---------------------------------------------------------------- Task 9: upload and the sales check page


def test_a_known_sales_export_is_recognised_and_named(env, alice):
    page = text(alice.get(check_of(upload(env, alice, SQUARE))))
    assert "This looks like a Square item sales export." in page and "<h1>Check your data</h1>" in page
    pan = page.split(">PAN Suffix<", 1)[1].split("</tr>", 1)[0]
    assert "Dropped: contact details are never stored" in pan and "<select" not in pan
    assert "Customer names stay in your account only" in page  # the privacy note


def test_a_pl_still_goes_to_the_pl_check_page(env, alice):
    page = text(alice.get(check_of(upload(env, alice, PL, name="pl.csv"))))
    assert "How are the amounts written?" in page and "Square" not in page


def test_an_unknown_sales_layout_is_held_and_offers_both_ways_to_match(env, alice):
    page = text(alice.get(check_of(upload(env, alice, GENERIC))))
    assert "Solwise did not recognise this file's layout." in page
    assert "Match the columns myself" in page and "Ask AI to suggest" in page
    assert re.search(r'<button[^>]*disabled[^>]*>\s*<span class="btn-label">Looks right, analyse', page)


def test_a_file_that_is_neither_is_still_refused_and_nothing_is_held(env, alice):
    response = upload(env, alice, b"hello\nnot a statement\n", name="notes.csv")
    assert response.status_code == 422 and len(env.app.extensions["gambit"].held_uploads) == 0


def test_a_twelve_megabyte_sales_file_is_accepted(env, alice):
    row = SQUARE.splitlines()[1] + b"\n"
    assert upload(env, alice, SQUARE + row * (12 * 1024 * 1024 // len(row))).status_code == 302


def test_over_twenty_megabytes_is_refused_and_a_big_pl_still_has_its_five_megabyte_limit(env, alice):
    assert upload(env, alice, SQUARE + b"x" * (20 * 1024 * 1024)).status_code in (400, 413)
    big_pl = upload(env, alice, PL + b"\n" * (6 * 1024 * 1024), name="pl.csv")
    assert big_pl.status_code == 400 and "larger than 5 MB" in text(big_pl)
    assert len(env.app.extensions["gambit"].held_uploads) == 0


def test_matching_the_columns_by_hand_makes_the_file_ready(env, alice):
    url = check_of(upload(env, alice, GENERIC))
    assert post(env, alice, url + "/answers", {"ans:kind": "detail"}).status_code == 302
    form = {"header_row": "1", "col_0": "sale_date", "col_1": "item", "col_2": "quantity", "col_3": "unit_price",
            "col_4": "amount", "col_5": "customer_name", "col_6": "customer_name"}  # col 6 is the email column
    assert post(env, alice, url + "/columns", form).status_code == 302
    page = text(alice.get(url))
    assert "Buyer Email" in page and "Dropped: contact details are never stored" in page.split(">Buyer Email<", 1)[1].split("</tr>", 1)[0]
    answers = {"ans:placeholders": "yes", "ans:negatives": "yes"}
    assert post(env, alice, url + "/answers", answers).status_code == 302
    page = text(alice.get(url))
    assert not re.search(r'<button[^>]*disabled[^>]*>\s*<span class="btn-label">Looks right, analyse', page), page[-2500:]


@pytest.mark.parametrize("field, value", [("ans:not_a_question", "yes"), ("ans:kind", "monthly"), ("ans:negatives", "maybe")])
def test_an_answer_not_on_the_page_or_not_an_option_is_refused(env, alice, field, value):
    url = check_of(upload(env, alice, GENERIC))
    if field != "ans:kind":
        post(env, alice, url + "/answers", {"ans:kind": "detail"})
    refused = post(env, alice, url + "/answers", {field: value})
    assert refused.status_code == 400 and "Nothing was changed." in text(refused)


def test_a_column_matching_with_an_unknown_field_is_refused(env, alice):
    url = check_of(upload(env, alice, GENERIC))
    assert post(env, alice, url + "/columns", {"header_row": "1", "col_0": "password"}).status_code == 400


def test_the_file_kind_can_be_changed(env, alice):
    url = check_of(upload(env, alice, GENERIC))
    assert post(env, alice, url + "/kind", {"kind": "pl"}).status_code == 302
    assert "How are the amounts written?" in text(alice.get(url))
    assert post(env, alice, url + "/kind", {"kind": "sales"}).status_code == 302
    assert "Match the columns myself" in text(alice.get(url))


def test_held_bytes_cap_refuses_and_holds_nothing(env, alice, monkeypatch):
    monkeypatch.setattr("gambit.web.held_uploads.MAX_HELD_BYTES", len(GENERIC) + 10)
    check_of(upload(env, alice, GENERIC))
    bob = env.signed_in("bob@test.co")
    response = upload(env, bob, GENERIC)
    assert response.status_code == 503 and "Try again in a few minutes" in text(response)
    assert len(env.app.extensions["gambit"].held_uploads) == 1


@pytest.mark.parametrize("suffix", ["/kind", "/columns", "/ai-suggest", "/answers", "/analyse"])
def test_every_sales_check_action_is_owner_only_and_needs_csrf_and_the_same_site(env, alice, suffix):
    url = check_of(upload(env, alice, GENERIC))
    bob = env.signed_in("bob@test.co")
    assert post(env, bob, url + suffix, {"kind": "sales"}).status_code == 404
    assert alice.post(url + suffix, data={"csrf": "x"}).status_code == 403
    assert post(env, alice, url + suffix, {"kind": "sales"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert ai_calls() == 0


# ---------------------------------------------------------------- Task 10: the AI suggestion


def test_viewing_the_check_page_never_calls_ai_and_shows_exactly_what_would_be_sent(env, alice):
    url = check_of(upload(env, alice, GENERIC))
    alice.get(url), alice.get(url)
    assert ai_calls() == 0
    sent = text(alice.get(url)).split("See exactly what will be sent", 1)[1].split("</details>", 1)[0]
    assert '&#34;headings&#34;' in sent or '"headings"' in sent
    for private in ("Jane Doe", "Ann Lee", "jane@example.test", "Latte"):
        assert private not in sent


def test_one_click_is_one_call_and_the_suggestion_is_prefilled_not_applied(env, alice):
    url = check_of(upload(env, alice, GENERIC))
    post(env, alice, url + "/answers", {"ans:kind": "detail"})
    assert post(env, alice, url + "/ai-suggest").status_code == 302 and ai_calls() == 1
    prompt = FakeAI.instances[0].prompts[0]
    assert "Jane Doe" not in prompt and "jane@example.test" not in prompt and "Latte" not in prompt
    page = text(alice.get(url))
    assert "AI suggested how to read this file" in page and "Suggested by AI" in page
    assert re.search(r'<button[^>]*disabled[^>]*>\s*<span class="btn-label">Looks right, analyse', page)  # not applied
    assert post(env, alice, url + "/analyse").status_code == 400  # the server agrees
    assert ai_calls() == 1  # nothing called again on view or refused analyse


def test_without_a_key_the_ai_button_is_replaced_by_a_plain_note(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GROQ_API_KEY": ""})
    env.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    alice = env.signed_in("alice@test.co")
    page = text(alice.get(check_of(upload(env, alice, GENERIC))))
    assert "AI suggestions are not available" in page and "Ask AI to suggest" not in page


# ---------------------------------------------------------------- Task 11: analyse, overview, overlap, deletes


def test_analyse_saves_discards_the_held_file_and_shows_the_overview(env, alice):
    url, done = analyse_square(env, alice)
    sales_id = overview_id(done)
    assert alice.get(url).status_code == 404 and len(env.app.extensions["gambit"].held_uploads) == 0
    page = alice.get(f"/sales/{sales_id}")
    assert page.headers["Cache-Control"].startswith("no-store")
    body = text(page)
    for words in ("Net sales", "$7.75", "Square item sales", "How calculated", "Delete customer names for this business",
                  "Jane Doe", "Refunds"):
        assert words in body, words


def test_the_dashboard_lists_sales_uploads(env, alice):
    sales_id = overview_id(analyse_square(env, alice)[1])
    assert f'href="/sales/{sales_id}"' in text(alice.get("/workspace"))


def test_the_same_file_again_shows_the_saved_overview(env, alice):
    assert overview_id(analyse_square(env, alice)[1]) == overview_id(analyse_square(env, alice)[1])
    assert len(sales_store(env).list_uploads("id-alice@test.co")) == 1


def test_an_overlapping_upload_is_asked_replace_or_keep_both(env, alice):
    overview_id(analyse_square(env, alice)[1])
    changed = SQUARE.replace(b"$9.00,$0.00,$9.00", b"$8.00,$0.00,$8.00")
    url = check_of(upload(env, alice, changed))
    blocked = post(env, alice, url + "/analyse")
    assert blocked.status_code == 409 and "overlap" in text(blocked).lower()
    assert post(env, alice, url + "/answers", {"ans:overlap": "replace"}).status_code == 302
    new_id = overview_id(post(env, alice, url + "/analyse"))
    assert [u.upload_id for u in sales_store(env).list_uploads("id-alice@test.co")] == [new_id]


def test_contact_details_never_reach_sales_db(env, alice):
    overview_id(analyse_square(env, alice)[1])
    raw = Path(sales_store(env).path).read_bytes()
    for secret in (b"4242", b"1111", b"tok1", b"Mastercard"):
        assert secret not in raw, secret


def test_delete_names_keeps_the_figures_and_shows_codes(env, alice):
    sales_id = overview_id(analyse_square(env, alice)[1])
    assert post(env, alice, f"/sales/{sales_id}/delete-names").status_code == 302
    body = text(alice.get(f"/sales/{sales_id}"))
    assert "Jane Doe" not in body and "Customer 0001" in body and "$7.75" in body
    assert b"Jane Doe" not in Path(sales_store(env).path).read_bytes()


def test_delete_the_upload(env, alice):
    sales_id = overview_id(analyse_square(env, alice)[1])
    assert post(env, alice, f"/sales/{sales_id}/delete").status_code == 302
    assert alice.get(f"/sales/{sales_id}").status_code == 404


def test_another_owner_gets_not_found_everywhere(env, alice):
    sales_id = overview_id(analyse_square(env, alice)[1])
    bob = env.signed_in("bob@test.co")
    assert bob.get(f"/sales/{sales_id}").status_code == 404
    for suffix in ("/delete", "/delete-names"):
        assert post(env, bob, f"/sales/{sales_id}{suffix}").status_code == 404
    assert "Jane Doe" in text(alice.get(f"/sales/{sales_id}"))


def test_signed_out_visitors_are_sent_to_sign_in(env, alice):
    sales_id = overview_id(analyse_square(env, alice)[1])
    visitor = env.app.test_client()
    assert visitor.get(f"/sales/{sales_id}").status_code == 302
    assert visitor.post(f"/sales/{sales_id}/delete").status_code == 302
    assert sales_store(env).get_upload("id-alice@test.co", sales_id) is not None


def test_the_request_limit_allows_a_sales_file(env):
    assert financials.REQUEST_LIMIT >= 20 * 1024 * 1024


def test_an_unknown_layout_shows_its_real_headings_and_marks_contact_columns_before_matching(env, alice):
    page = text(alice.get(check_of(upload(env, alice, GENERIC))))
    table = page.split('id="columns-title"', 1)[1].split("</table>", 1)[0]
    assert ">Sold On<" in table and ">Buyer Email<" in table and "Column A" not in table
    assert "Dropped: contact details are never stored" in table.split(">Buyer Email<", 1)[1].split("</tr>", 1)[0]
    preview = page.split('id="sales-preview-title"', 1)[1].split("</table>", 1)[0]
    assert "jane@example.test" not in preview and "(dropped)" in preview
    # step 3: "Total" is the one amount-like heading, so it is pre-filled as a labelled suggestion; "Sold On" is not on the
    # date list, and the page says so. The checks shown are those of the suggestion, which is not applied yet.
    assert "Suggested from the headings" in page
    assert "no heading names it" in page


# ---------------------------------------------------------------- what a generic amount column (Price) means (2026-10-17)

ORDER_HISTORY = (Path(__file__).parent / "fixtures" / "sales" / "order_history_price_tax_shipping.csv").read_bytes()


def _overview_text(env, client, answers=None):
    url = check_of(upload(env, client, ORDER_HISTORY, name="orders.csv"))
    page = text(client.get(url))
    if answers:
        assert post(env, client, url + "/answers", answers).status_code == 302
    sales_id = overview_id(post(env, client, url + "/analyse"))
    return page, text(client.get(f"/sales/{sales_id}"))


def test_an_order_history_asks_what_price_includes_but_still_opens_the_report(env, alice):
    check_page, page = _overview_text(env, alice)
    assert "include tax and shipping" in check_page and "optional" in check_page      # one question, not required
    assert "Recorded order total" in page and "$6,343.46" in page and "Not provided" in page
    assert "$388.88" in page and "$1,524.08" in page
    assert "<strong>Net sales</strong>" not in page and "has not called it net sales" in page


def test_saying_price_includes_tax_and_shipping_restates_every_figure(env, alice):
    _check, page = _overview_text(env, alice, {"ans:amount_basis": "order_total"})
    assert "Merchandise sales" in page and "$4,430.50" in page
    assert "Recorded order total (tax and shipping included)" in page and "$6,343.46" in page
    assert "$388.88" in page and "$1,524.08" in page and "Not provided" in page
    assert "minus tax minus shipping" in page
