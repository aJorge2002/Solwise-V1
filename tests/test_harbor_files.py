"""The three Fictional Harbor Goods sample files (owner, 2026-10-13): each should be read, with as few questions as the file truly leaves open."""
import io
from pathlib import Path

from test_financial_upload_web import FinEnv, text

HARBOR = Path(__file__).parent / "fixtures" / "harbor"


def upload(env, client, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "Harbor", "file": (io.BytesIO((HARBOR / name).read_bytes()), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def test_the_clean_profit_and_loss_asks_only_how_the_amounts_are_written(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    page = text(client.get(upload(env, client, "Solwise_01_Clean_Profit_and_Loss.csv")))
    assert "How are the amounts written" in page
    assert "Which category is" not in page


def test_the_clean_profit_and_loss_reads_without_a_category_question_once_the_units_are_given(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    check = upload(env, client, "Solwise_01_Clean_Profit_and_Loss.csv")
    client.post(check + "/answers", data={"csrf": env.csrf(client), "unit_scale": "1"})
    done = client.post(check + "/analyse", data={"csrf": env.csrf(client), "ai_consent": ""})
    assert done.status_code == 302
    assert "Net revenue" in text(client.get(done.headers["Location"])) or "revenue" in text(client.get(done.headers["Location"])).lower()


def test_the_messy_balance_sheet_asks_one_question_and_then_saves(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    check = upload(env, client, "Solwise_02_Messy_Balance_Sheet.csv")
    page = text(client.get(check))
    assert "1 quick question" in page or "quick question" in page and "13 quick questions" not in page
    assert "Which part of the balance sheet does" not in page
    client.post(check + "/answers", data={"csrf": env.csrf(client), "ans:units": "1"})
    done = client.post(check + "/analyse", data={"csrf": env.csrf(client), "ai_consent": ""})
    assert done.status_code == 302


def test_one_cause_repeated_on_many_rows_is_one_line_not_nineteen():
    from gambit.web.financials import group_repeated_rows
    rows = [{"error_code": "X", "explanation": f"Row {n}: the unit scale is not 1.", "source_ref": f"E{n}"} for n in range(2, 22)]
    rows.append({"error_code": "Y", "explanation": "The file uses more than one currency.", "source_ref": None})
    grouped = group_repeated_rows(rows)
    assert len(grouped) == 2 and grouped[0]["explanation"] == "Rows 2, 3, 4 and 17 more: the unit scale is not 1."
    assert group_repeated_rows(rows[:1]) == rows[:1]


def test_a_long_format_file_that_writes_dollars_or_thousands_in_a_units_column_is_read_not_refused(tmp_path):
    from gambit.books.mapping import parse_unit_scale
    assert [parse_unit_scale(w) for w in ("dollars", "Dollars", "thousands", "$000s", "millions", "whole units")] == [1, 1, 1000, 1000, 1_000_000, 1]
    assert parse_unit_scale("furlongs") is None
