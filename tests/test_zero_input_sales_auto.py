"""Zero-input Task 6: the held sales file is matched, proved and defaulted with no owner input."""
import io
import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest
from test_financial_upload_web import FinEnv

from gambit.web.auto_save import AutoSave
from gambit.web.held_uploads import HeldUploads
from test_upload_check_web import Clock

FIX = Path(__file__).parent / "fixtures" / "zero_input"
OWNER = "id-alice@test.co"


class FakeAI:
    calls = 0
    reply = None

    def __init__(self, key):
        pass

    def generate_json(self, system, prompt, *, schema, schema_name, max_completion_tokens):
        FakeAI.calls += 1
        if FakeAI.reply is None:
            raise TimeoutError("fake timeout")
        self.usage = {"prompt_tokens": 900, "completion_tokens": 100}
        return FakeAI.reply


@pytest.fixture
def env(tmp_path):
    FakeAI.calls, FakeAI.reply = 0, None
    e = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    e.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    e.app.extensions["gambit"].client_factory = FakeAI
    return e


def post(env, client, data, name, *, auto=False):
    """Upload. ``auto``: the whole automatic path (Task 8 auto-save included); otherwise the file stays held, so the reader
    can be called on it directly."""
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "unit_scale": "",
            "file": (io.BytesIO(data), name)}
    if auto:
        return client.post("/financials/upload", data=form, content_type="multipart/form-data")
    with patch.object(AutoSave, "run", return_value=None):
        return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def hold(env, client, name, *, auto=False):
    return post(env, client, (FIX / name).read_bytes(), name, auto=auto)


def auto_read(env, record=None):
    state = env.app.extensions["gambit"]
    with env.app.test_request_context():
        from flask import g
        record = record or state.held_uploads.pending(OWNER)[0]
        g.user = type("U", (), {"id": record.owner_id})()
        return state.sales_flow.auto_read(record)


def held(env):
    return env.app.extensions["gambit"].held_uploads.pending(OWNER)[0]


ODD_AI = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False, "columns": [
    {"index": 0, "field": "sale_date"}, {"index": 1, "field": "item"}, {"index": 2, "field": "quantity"},
    {"index": 3, "field": "unit_price"}, {"index": 4, "field": "amount"}]})
ODD = b"When,What,Tickets,Each,Tender\r\n" + b"".join(f"2026-01-0{d},Tote,2,10.00,20.00\r\n".encode() for d in range(1, 6))


PLAIN = b"Date,Item,Quantity,Unit Price,Amount\r\n" + b"".join(f"2026-01-0{d},Tote,2,10.00,20.00\r\n".encode() for d in range(1, 6))


def test_the_snake_case_export_needs_no_ai_and_is_ready(env):
    c = env.signed_in("alice@test.co")
    r = hold(env, c, "live_test_sales.csv", auto=True)
    assert r.status_code == 302 and r.headers["Location"].startswith("/sales/") and FakeAI.calls == 0


def test_ai_is_called_on_its_own_when_headings_cannot_decide_and_its_answer_is_proved(env):
    FakeAI.reply = ODD_AI
    c = env.signed_in("alice@test.co")
    r = post(env, c, ODD, "odd.csv", auto=True)
    assert FakeAI.calls == 1 and r.status_code == 302 and r.headers["Location"].startswith("/sales/")


def test_ai_failure_falls_back_to_the_check_page(env):
    data = b"When,What,Tickets,Tender\r\n" + b"".join(f"2026-01-0{d},Tote,2,20.00\r\n".encode() for d in range(1, 6))
    c = env.signed_in("alice@test.co")
    r = post(env, c, data, "odd.csv", auto=True)
    assert r.status_code == 302 and "/financials/check/" in r.headers["Location"]
    assert c.get(r.headers["Location"]).status_code == 200


def test_an_ai_answer_that_fails_the_proof_is_not_used(env):
    data = b"When,What,Tickets,Each,Tender,Other\r\n" + b"".join(f"2026-01-0{d},Tote,2,10.00,20.00,{d}.00\r\n".encode() for d in range(1, 6))
    FakeAI.reply = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False, "columns": [
        {"index": 0, "field": "sale_date"}, {"index": 1, "field": "item"}, {"index": 2, "field": "quantity"},
        {"index": 3, "field": "unit_price"}, {"index": 5, "field": "amount"}]})
    c = env.signed_in("alice@test.co")
    r = post(env, c, data, "odd.csv", auto=True)
    assert "/financials/check/" in r.headers["Location"]


def test_auto_read_proves_the_snake_case_export(env):
    c = env.signed_in("alice@test.co")
    hold(env, c, "live_test_sales.csv")
    out = auto_read(env)
    assert out.ready and out.record.matching_source in ("layout", "auto_proved")
    by_id = {a.id: a for a in out.record.assumptions}
    assert by_id["date_order"].value == "MDY" and by_id["date_order"].confirm is False
    assert by_id["exact_copies"].value == "once"
    assert "columns" in by_id and "layout" in by_id["columns"].evidence
    assert FakeAI.calls == 0 and out.doubt == ()


def test_auto_read_fictitious_export_is_ready(env):
    c = env.signed_in("alice@test.co")
    hold(env, c, "fictitious_sales_export.csv")
    assert auto_read(env).ready and FakeAI.calls == 0


def test_auto_read_sales_transactions_net_sales(env):
    c = env.signed_in("alice@test.co")
    hold(env, c, "sales_transactions_2026.csv")
    out = auto_read(env)
    assert out.ready
    state = env.app.extensions["gambit"]
    with env.app.test_request_context():
        flow = state.sales_flow
        result = flow.result(out.record, flow.options(out.record))
    assert result.counts.net_sales == Decimal("81557.95")


def test_auto_read_uses_the_ai_only_when_headings_cannot_decide_and_proves_it(env):
    FakeAI.reply = ODD_AI
    c = env.signed_in("alice@test.co")
    post(env, c, ODD, "odd.csv")
    out = auto_read(env)
    assert FakeAI.calls == 1 and out.ready
    assert out.record.matching_source == "ai_proved"
    assert any(a.id == "columns" and a.value == "ai" for a in out.record.assumptions)


def test_auto_read_ai_failure_is_not_ready_and_never_raises(env):
    c = env.signed_in("alice@test.co")
    post(env, c, ODD, "odd.csv")
    out = auto_read(env)
    assert FakeAI.calls == 1 and not out.ready and out.record.matching_source != "ai_proved"


def test_auto_read_ai_answer_failing_the_proof_is_not_used(env):
    data = b"When,What,Tickets,Each,Tender,Other\r\n" + b"".join(f"2026-01-0{d},Tote,2,10.00,20.00,{d}.00\r\n".encode() for d in range(1, 6))
    FakeAI.reply = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False, "columns": [
        {"index": 0, "field": "sale_date"}, {"index": 1, "field": "item"}, {"index": 2, "field": "quantity"},
        {"index": 3, "field": "unit_price"}, {"index": 5, "field": "amount"}]})
    c = env.signed_in("alice@test.co")
    post(env, c, data, "odd.csv")
    assert not auto_read(env).ready


def _save_after_ai_read(env, source=None):
    FakeAI.reply = ODD_AI
    c = env.signed_in("alice@test.co")
    post(env, c, ODD, "odd.csv")
    state = env.app.extensions["gambit"]
    out = auto_read(env)
    assert out.ready and out.record.matching_source == "ai_proved"
    if source:
        state.held_uploads.update_fields(OWNER, out.record.upload_id, matching_source=source)
    with env.app.test_request_context():
        from flask import g
        record = state.held_uploads.pending(OWNER)[0]
        g.user = type("U", (), {"id": OWNER})()
        assert state.sales_flow.analyse(record).status_code == 302
        return state.sales_store().list_uploads(OWNER)


def test_saving_a_record_marked_auto_proved_stores_owner(env):
    saved = _save_after_ai_read(env, "auto_proved")
    assert len(saved) == 1 and saved[0].matching_source == "owner"


def test_saving_an_ai_proved_record_stores_ai_confirmed(env):
    saved = _save_after_ai_read(env)
    assert len(saved) == 1 and saved[0].matching_source == "ai_confirmed"


def test_an_ai_mapping_with_nothing_to_check_it_is_used_and_flagged_for_the_owner_to_check(env):
    # 2026-10-17 (owner: the user should not type columns): read cleanly but unproved, the AI's columns are used like
    # a heading match: saved, with "Keep this reading" on the report rather than a check page full of steps.
    data = b"When,What,Tickets,Tender\r\n" + b"".join(f"2026-01-0{d},Tote,2,20.00\r\n".encode() for d in range(1, 6))
    FakeAI.reply = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False, "columns": [
        {"index": 0, "field": "sale_date"}, {"index": 1, "field": "item"}, {"index": 2, "field": "amount"}]})
    c = env.signed_in("alice@test.co")
    post(env, c, data, "odd.csv")
    out = auto_read(env)
    assert FakeAI.calls == 1 and out.ready
    columns = next(a for a in held(env).assumptions if a.id == "columns")
    assert columns.confirm and columns.value == "ai" and "not proved" in columns.evidence


def test_auto_read_twice_adds_no_duplicates_and_no_second_ai_call(env):
    FakeAI.reply = ODD_AI
    c = env.signed_in("alice@test.co")
    post(env, c, ODD, "odd.csv")
    first = auto_read(env)
    assert first.ready and FakeAI.calls == 1
    second = auto_read(env, held(env))
    ids = [a.id for a in second.record.assumptions]
    assert second.ready and len(ids) == len(set(ids)) and FakeAI.calls == 1


def test_a_second_pass_replaces_assumptions_by_id_and_keeps_the_others(env):
    c = env.signed_in("alice@test.co")
    hold(env, c, "live_test_sales.csv")
    state = env.app.extensions["gambit"]
    from gambit.assumptions import Assumption
    rec = held(env)
    state.held_uploads.update_fields(OWNER, rec.upload_id, assumptions=(
        Assumption("units", "Amounts are in", "1", "kept", ()), Assumption("columns", "Columns read", "old", "old", ())))
    out = auto_read(env)
    by_id = {a.id: a for a in out.record.assumptions}
    assert by_id["units"].evidence == "kept" and by_id["columns"].value == "layout"
    assert len(by_id) == len(out.record.assumptions)


def test_switching_sheet_clears_the_assumptions(env):
    c = env.signed_in("alice@test.co")
    hold(env, c, "live_test_sales.csv")
    state = env.app.extensions["gambit"]
    out = auto_read(env)
    assert out.record.assumptions
    after = state.held_uploads.switch_sheet(OWNER, out.record.upload_id, data=out.record.data, sheet_index=0, kind="sales")
    assert after.assumptions == () and after.sales_options is None


def test_a_layout_whose_net_does_not_reconcile_is_not_read_automatically(env):
    rows = "".join(f"2026-01-{i:02d},Tote,{20 + i}.00,2.00,{18 + i + (5 if i == 4 else 0)}.00\r\n" for i in range(1, 9))
    c = env.signed_in("alice@test.co")
    post(env, c, ("Date,Item,Gross Amount,Discount,Net Sales\r\n" + rows).encode(), "gdn.csv")
    assert not auto_read(env).ready


def test_an_ambiguous_date_order_keeps_its_confirm_flag(env):
    data = b"Date,Item,Quantity,Unit Price,Amount\r\n" + b"".join(
        f"{a:02d}/{a + 1:02d}/2026,Tote,2,10.00,20.00\r\n".encode() for a in (1, 3, 5, 7, 9))
    c = env.signed_in("alice@test.co")
    post(env, c, data, "amb.csv")
    out = auto_read(env)
    assert out.ready
    by_id = {a.id: a for a in held(env).assumptions}
    assert by_id["date_order"].confirm is True


def test_a_doubt_is_reported_and_still_ready(env, monkeypatch):
    from gambit.sales_import.proof import Candidate, ProofOutcome, prove as real_prove
    from gambit.web import sales_flow
    c = env.signed_in("alice@test.co")
    hold(env, c, "live_test_sales.csv")

    def fake(data, options, candidates, prepare=None):
        out = real_prove(data, options, candidates, prepare)
        a, b = candidates[0], Candidate("ai", candidates[0].suggestion)
        return ProofOutcome("doubt", a, out.result, ((a, Decimal("100.00")), (b, Decimal("90.00"))))

    monkeypatch.setattr(sales_flow, "prove", fake)
    out = auto_read(env)
    assert out.ready and out.doubt == (("layout", Decimal("100.00")), ("ai", Decimal("90.00")))


def test_the_owners_hand_matching_is_never_reproved(env):
    from types import MappingProxyType
    from gambit.sales_import import Field, SalesOptions
    data = b"Date,Item,Quantity,Unit Price,Amount,Other\r\n" + b"".join(
        f"2026-01-0{d},Tote,2,10.00,20.00,{d}.00\r\n".encode() for d in range(1, 6))
    c = env.signed_in("alice@test.co")
    post(env, c, data, "own.csv")
    state = env.app.extensions["gambit"]
    mine = SalesOptions(columns=MappingProxyType({0: Field.SALE_DATE, 1: Field.ITEM, 5: Field.AMOUNT}), header_row=1)
    rec = state.held_uploads.update_fields(OWNER, held(env).upload_id, sales_options=mine, matching_source="owner")
    out = auto_read(env, rec)
    after = held(env)
    assert after.matching_source == "owner" and after.sales_options.columns[5] is Field.AMOUNT
    assert after.sales_options.columns == mine.columns and out.record is rec and out.record.assumptions == ()


def test_a_candidate_proved_only_by_net_reconciling_names_it_and_needs_no_confirmation(env):
    rows = "".join(f"2026-01-{i:02d},Tote,{20 + i}.00,2.00,{18 + i}.00\r\n" for i in range(1, 9))
    c = env.signed_in("alice@test.co")
    post(env, c, ("Date,Item,Gross Amount,Discount,Net Sales\r\n" + rows).encode(), "gdn.csv")
    out = auto_read(env)
    cols = [a for a in out.record.assumptions if a.id == "columns"][0]
    assert out.ready and "net_reconciles" in cols.evidence and cols.confirm is False


def test_headings_assumed_is_ready_but_asks_for_confirmation(env, monkeypatch):
    from gambit.sales_import.proof import ProofOutcome, prove as real_prove
    from gambit.web import sales_flow
    c = env.signed_in("alice@test.co")
    post(env, c, PLAIN, "plain.csv")

    def fake(data, options, candidates, prepare=None):
        out = real_prove(data, options, candidates, prepare)
        cand = candidates[0]
        return ProofOutcome("assumed", type(cand)("headings", cand.suggestion), out.result)

    monkeypatch.setattr(sales_flow, "prove", fake)
    cols = [a for a in auto_read(env).record.assumptions if a.id == "columns"][0]
    assert cols.confirm is True and cols.evidence == "not proved: no sum in the file checks these columns"


# 2026-10-17: a sales file whose headings name nothing we know was sent to the P&L reader and refused, so the AI never saw
# it. One row per dated sale with a money column is a sales file to try, whatever the headings say.
STRANGE_AI = json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False, "columns": [
    {"index": 0, "field": "sale_date"}, {"index": 1, "field": "item"}, {"index": 2, "field": "amount"}]})
STRANGE = b"When,Thing,Takings\r\n" + b"".join(f"2026-01-0{d},Tote,20.00\r\n".encode() for d in range(1, 8))


def test_unfamiliar_headings_reach_the_ai_instead_of_being_refused(env):
    FakeAI.reply = STRANGE_AI
    c = env.signed_in("alice@test.co")
    r = post(env, c, STRANGE, "strange.csv", auto=True)
    assert FakeAI.calls == 1 and r.status_code == 302


def test_a_real_profit_and_loss_is_not_mistaken_for_sales_rows():
    from gambit.web.sales_flow import looks_like_sales_rows
    pl = b"Line,Jan 2026,Feb 2026\r\nRevenue,1000,1200\r\nCost of sales,400,500\r\nRent,200,200\r\nNet profit,400,500\r\n"
    assert not looks_like_sales_rows(pl)
    long_pl = b"Start Date,End Date,Account,Amount\r\n" + b"".join(
        f"2026-0{m}-01,2026-0{m}-28,Rent,100\r\n".encode() for m in range(1, 7))
    assert not looks_like_sales_rows(long_pl)
    assert looks_like_sales_rows(STRANGE)


# 2026-10-17, outside test files: a mostly-right AI answer was thrown away whole, so the owner typed every column.
def _ai_cols(*pairs):
    return json.dumps({"header_row": 1, "skip_rows": [], "date_order": "unknown", "unsure": False,
                       "columns": [{"index": i, "field": f} for i, f in pairs]})


TILL = b"Datum,Artikel,Menge,Einzelpreis,Umsatz brutto\r\n" + b"".join(
    f"2026-01-0{d},Tote,2,10.00,20.00\r\n".encode() for d in range(1, 8))


def test_a_lone_gross_column_is_read_as_the_amount(env):
    FakeAI.reply = _ai_cols((0, "sale_date"), (1, "item"), (2, "quantity"), (3, "unit_price"), (4, "gross_amount"))
    c = env.signed_in("alice@test.co")
    r = post(env, c, TILL, "till.csv", auto=True)
    assert FakeAI.calls == 1 and r.headers["Location"].startswith("/sales/")


PAYOUTS = b"Ref,Created,Listing,Units,Each,Buyer Paid,Platform Fee,Payout\r\n" + b"".join(
    f"MK{d},2026-01-0{d},Tote,2,10.00,20.00,2.40,17.60\r\n".encode() for d in range(1, 8))


def test_fee_and_payout_columns_squeezed_into_other_fields_do_not_sink_the_answer(env):
    FakeAI.reply = _ai_cols((0, "order_id"), (1, "sale_date"), (2, "item"), (3, "quantity"), (4, "unit_price"),
                            (5, "amount"), (6, "gross_amount"), (7, "refund_amount"))
    c = env.signed_in("alice@test.co")
    r = post(env, c, PAYOUTS, "payouts.csv", auto=True)
    assert FakeAI.calls == 1 and r.headers["Location"].startswith("/sales/")


def test_an_ai_answer_nothing_proves_is_still_filled_in_for_the_owner(env):
    data = b"When,What,Tickets,Each,Tender,Other\r\n" + b"".join(f"2026-01-0{d},Tote,2,10.00,20.00,{d}.00\r\n".encode() for d in range(1, 6))
    FakeAI.reply = _ai_cols((0, "sale_date"), (1, "item"), (2, "quantity"), (3, "unit_price"), (5, "amount"))
    c = env.signed_in("alice@test.co")
    r = post(env, c, data, "odd.csv", auto=True)
    assert "/financials/check/" in r.headers["Location"]
    assert held(env).ai_suggestion is not None


def test_the_prompt_says_fees_fit_no_field_and_a_lone_total_is_the_amount():
    from gambit.sales_import.ai_suggest import SYSTEM
    assert "fees" in SYSTEM and "payouts" in SYSTEM and "only a gross or total column" in SYSTEM


def test_a_busy_large_model_falls_back_to_the_small_one_once(env):
    from gambit.research.groq import GroqError, MODEL_ID as SMALL

    class Busy(FakeAI):
        def generate_json(self, system, prompt, **k):
            if FakeAI.calls == 0:
                FakeAI.calls += 1
                raise GroqError("quota", "busy")
            return super().generate_json(system, prompt, **k)

    env.app.extensions["gambit"].client_factory = Busy
    FakeAI.reply = ODD_AI
    c = env.signed_in("alice@test.co")
    r = post(env, c, ODD, "odd.csv", auto=True)
    assert FakeAI.calls == 2 and r.headers["Location"].startswith("/sales/")
    import sqlite3
    rows = sqlite3.connect(env.tmp_path / "ai.db").execute(
        "select model, status, error_code from ai_usage order by rowid").fetchall()
    assert rows == [("openai/gpt-oss-120b", "failed", "quota"), (SMALL, "settled", None)]


# 2026-10-17: a European till export (semicolons, decimal commas) was refused even with the right columns.
EURO = "Datum;Artikel;Menge;Einzelpreis;Umsatz\r\n".encode() + b"".join(
    f"0{d}.01.2026;Tote;2;10,50;21,00\r\n".encode() for d in range(1, 8))


def test_decimal_commas_are_read_when_every_amount_uses_them():
    from gambit.sales_import.values import us_decimals
    assert b"10.50" in us_decimals(EURO) and b"21.00" in us_decimals(EURO) and b"01.01.2026" in us_decimals(EURO)
    assert us_decimals(b"Date,Amount\r\n2026-01-01,3.80\r\n2026-01-02,\"3,80\"\r\n") is None   # mixed: never guessed
    assert us_decimals(b"Date;Amount\r\n2026-01-01;1.234\r\n2026-01-02;3,80\r\n") is None      # 1.234 reads two ways
    assert us_decimals(b"Date,Amount\r\n2026-01-01,3.80\r\n") is None                           # nothing to change


def test_a_european_till_export_is_read_without_typing(env):
    FakeAI.reply = _ai_cols((0, "sale_date"), (1, "item"), (2, "quantity"), (3, "unit_price"), (4, "amount"))
    c = env.signed_in("alice@test.co")
    r = post(env, c, EURO, "kasse.csv", auto=True)
    assert r.headers["Location"].startswith("/sales/"), r.headers["Location"]


# 2026-10-17, the owner's marketplace order history: plain headings, "Price" per order, canceled rows, no sum to check.
ORDERS = b"Order ID,Date,Buyer,Price,Tax,Shipping,Products,Quantity,Street 1,City,Order status\r\n" + b"".join(
    f'11{d}00,"October {d}, 2026",Pat Doe,$29.60,$1.00,$7.60,Shoes,1,1 Main St,Town,{"Canceled" if d == 3 else "Shipped"}\r\n'.encode()
    for d in range(1, 9))


def test_an_order_history_with_no_sum_to_check_is_saved_without_typing(env):
    FakeAI.reply = _ai_cols((0, "order_id"), (1, "sale_date"), (2, "customer_name"), (3, "amount"), (4, "tax"),
                            (6, "item"), (7, "quantity"), (10, "status"))
    c = env.signed_in("alice@test.co")
    r = post(env, c, ORDERS, "orders.csv", auto=True)
    # 2026-10-17: these headings are now a known layout (Price, Tax, Shipping), so no AI call is needed to read them
    assert FakeAI.calls == 0 and r.headers["Location"].startswith("/sales/"), r.headers["Location"]


# 2026-10-17: the same order history read twice gave $6,343.46 and $7,450.22: the second AI answer left out "Order
# status", so 41 canceled orders were counted. A status column is found from its values, never left to the AI's mood.
def test_canceled_orders_are_left_out_even_when_the_ai_forgets_the_status_column(env):
    FakeAI.reply = _ai_cols((0, "order_id"), (1, "sale_date"), (2, "customer_name"), (3, "amount"), (4, "tax"),
                            (6, "item"), (7, "quantity"))
    c = env.signed_in("alice@test.co")
    loc = post(env, c, ORDERS, "orders.csv", auto=True).headers["Location"]
    assert loc.startswith("/sales/"), loc
    page = c.get(loc).get_data(as_text=True)
    assert "$207.20" in page and "$236.80" not in page   # 7 shipped x $29.60, not all 8


def test_the_core_columns_keep_the_status_column():
    from types import MappingProxyType
    from gambit.sales_import import Field
    from gambit.sales_import.ai_suggest import Suggestion, core_of
    s = Suggestion(1, frozenset(), MappingProxyType({0: Field.SALE_DATE, 1: Field.GROSS_AMOUNT, 2: Field.STATUS}), None, False)
    assert core_of(s).columns[2] is Field.STATUS


def test_a_us_state_column_is_not_taken_for_an_order_status():
    from types import MappingProxyType
    from gambit.sales_import import Field
    from gambit.sales_import.ai_suggest import Suggestion, with_status
    from gambit.sales_import.reader import read_sales_grid
    grid = read_sales_grid(b"Date,Amount,State\r\n" + b"".join(f"2026-01-0{d},5.00,{s}\r\n".encode() for d, s in enumerate(["OR", "FL", "NY", "CA"], 1)))
    s = Suggestion(1, frozenset(), MappingProxyType({0: Field.SALE_DATE, 1: Field.AMOUNT}), None, False)
    assert Field.STATUS not in with_status(s, grid).columns.values()
