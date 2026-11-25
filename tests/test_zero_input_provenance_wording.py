"""Automatic readings never claim that the owner matched or confirmed their columns."""
import json
from types import SimpleNamespace

import pytest
from test_zero_input_sales_auto import FakeAI, ODD, ODD_AI, PLAIN, env, post
from gambit.assumptions import Assumption, to_json
from gambit.web.source_routes import strip_view


@pytest.mark.parametrize("raw,expected", [(PLAIN, "Read automatically from the file"),
                                          (ODD, "AI suggestion checked against the file")])
def test_real_automatic_upload_labels_its_reading_truthfully(env, raw, expected):
    FakeAI.reply = ODD_AI
    client = env.signed_in("alice@test.co")
    response = post(env, client, raw, "sales.csv", auto=True)
    assert response.status_code == 302 and response.headers["Location"].startswith("/sales/")
    page = client.get(response.headers["Location"]).get_data(as_text=True)
    assert expected in page
    assert "Matched by you" not in page and "confirmed by you" not in page


@pytest.mark.parametrize("value,expected", [("layout", "Read automatically from the file"),
    ("headings", "Read automatically from the file"), ("ai", "AI suggestion checked against the file"),
    ("owner", None)])
def test_reading_label_comes_from_retained_column_provenance(value, expected):
    source = SimpleNamespace(assumptions_json=to_json((Assumption("columns", "Columns read", value, "evidence", ()),)),
                             options_json=json.dumps({}), report_kind="sales", report_id="report123", sheet_index=0)
    assert strip_view(source)["reading_label"] == expected
    assert strip_view(None) is None
