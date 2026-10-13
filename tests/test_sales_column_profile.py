"""M6 Task 5: nothing written in a file's text cells reaches the AI input (spec D6, section 5.2)."""
import csv
import io
import json
import secrets
from pathlib import Path

import pytest

from gambit.sales_import.column_profile import MAX_AI_COLUMNS, profile
from gambit.sales_import.reader import read_sales_grid
from gambit.sales_import.values import read_date, read_money

FIX = Path(__file__).parent / "fixtures" / "sales"
ALL_FIXTURES = sorted(FIX.glob("*.csv"))


def tokenise(data: bytes) -> tuple[bytes, dict[str, int]]:
    """Replace EVERY text cell with a unique random token; return token -> 1-based record number."""
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    tokens: dict[str, int] = {}
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            text = cell.strip()
            if not text or read_money(text).kind == "number" or read_date(text, "MDY", True).kind == "date":
                continue
            token = "zq" + secrets.token_hex(6)
            tokens[token] = r + 1
            row[c] = token
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue().encode(), tokens


@pytest.mark.parametrize("path", ALL_FIXTURES, ids=lambda p: p.name)
def test_only_the_one_heading_row_reaches_the_profile(path):
    data, tokens = tokenise(path.read_bytes())
    p = profile(read_sales_grid(data))
    sent = json.dumps(p)
    leaked = [t for t, row in tokens.items() if t in sent and row != p["headings_row"]]
    assert leaked == [], f"{len(leaked)} text cells outside the heading row leaked from {path.name}"
    if p["headings_row"] is not None:   # the chosen heading row comes before every data row
        grid = read_sales_grid(path.read_bytes())
        first_number_row = next((i + 1 for i, row in enumerate(grid.rows)
                                 if any(read_money(c.strip()).kind == "number" for c in row if c.strip())), None)
        assert first_number_row is None or p["headings_row"] < first_number_row


@pytest.mark.parametrize("name, heading_row", [
    ("generic_detail.csv", 1), ("messy_detail.csv", 3), ("square_item_sales.csv", 1),
    ("square_transactions.csv", 1), ("toast_item_details.csv", 1), ("qb_sales_by_customer_detail.csv", 5),
    ("qb_sales_by_customer_summary.csv", 5), ("qb_sales_by_item_summary.csv", 5),
])
def test_the_heading_row_is_the_real_one_and_titles_never_reach_the_profile(name, heading_row):
    p = profile(read_sales_grid((FIX / name).read_bytes()))
    assert p["headings_row"] == heading_row
    assert "Sample Cafe" not in json.dumps(p)          # a title row names the business


def test_contact_columns_send_no_samples_even_when_numeric():
    p = profile(read_sales_grid((FIX / "square_item_sales.csv").read_bytes()))
    pan = next(s for s in p["column_stats"] if s["index"] == 31)   # PAN Suffix: card digits
    assert pan["type"] == "number" and pan["samples"] == []
    phones = b"Date,Amount,Callback\n2024-01-05,9.00,5550100199\n2024-01-06,3.25,5550100142\n"
    stat = profile(read_sales_grid(phones))["column_stats"][2]
    assert stat["samples"] == []


def test_samples_come_only_from_date_and_number_columns():
    p = profile(read_sales_grid((FIX / "generic_detail.csv").read_bytes()))
    for stat in p["column_stats"]:
        if stat["type"] in ("text", "empty"):
            assert stat["samples"] == []
        assert len(stat["samples"]) <= 5


def test_names_never_appear_even_as_samples():
    sent = json.dumps(profile(read_sales_grid((FIX / "generic_detail.csv").read_bytes())))
    for name in ("Jane Doe", "Ann Lee", "Bo Kim", "jane@example.test"):
        assert name not in sent


def test_a_file_wider_than_forty_columns_gets_no_profile():
    wide = (",".join(f"h{i}" for i in range(MAX_AI_COLUMNS + 1)) + "\n" + ",".join("1" for _ in range(MAX_AI_COLUMNS + 1)) + "\n")
    assert profile(read_sales_grid(wide.encode())) is None


def test_the_profile_has_no_filename_business_or_owner():
    sent = json.dumps(profile(read_sales_grid((FIX / "generic_detail.csv").read_bytes())))
    assert "generic_detail" not in sent
