"""2026-10-16: when one real money question stays open, the safe defaults are kept so the check page asks only that."""
import io
import re

import pytest

from test_financial_upload_web import FinEnv

ROWS = (["SO-1,2026-01-05,Acme,SW-A,2,10.00,20.00", "SO-2,18.06.2026,Acme,SW-B,1,15.00,15.00",
         "SO-3,03.03.2026,Beta,SW-A,3,10.00,30.00", "SO-4,2026-04-09,Beta,SW-C,1,40.00,40.00",
         "SO-5,04/03/2026,Cora,SW-B,2,15.00,30.00", "SO-6,2026-02-11,Cora,SW-A,1,10.00,10.00",
         "SO-7,2026-07-14,Dune,SW-C,1,40.00,40.00", "SO-8,2026-08-30,Dune,SW-A,5,10.00,50.00"]
        + ["SO-9,2026-09-02,Eve,SW-B,1,15.00,-15.00", "SO-2,18.06.2026,Acme,SW-B,1,15.00,15.00"])
CSV = ("Order #,Order Date,Customer,SKU,Qty,Unit Price,Line Total\r\n" + "\r\n".join(ROWS) + "\r\n").encode()


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


def page(client, location):
    html = client.get(location).get_data(as_text=True)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def upload(env, client):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(CSV), "orders.csv")}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def test_only_the_negative_amounts_are_asked_when_dates_and_copies_have_evidence(env):
    client = env.signed_in("alice@test.co")
    location = upload(env, client)
    assert "/check/" in location                     # the negative row is a money question: it stays open
    text = page(client, location)
    assert "negative amount" in text
    assert "can be read two ways" not in text        # 18.06.2026 settles the date order
    assert "exact cop" not in text                # an order number repeats: counted once, said on the report


def test_the_kept_defaults_are_used_when_the_owner_answers_and_saves(env):
    client = env.signed_in("alice@test.co")
    location = upload(env, client)
    client.post(location.split("?")[0] + "/answers", data={"csrf": env.csrf(client), "ans:negatives": "yes", "currency": "USD"})
    saved = client.post(location.split("?")[0] + "/analyse", data={"csrf": env.csrf(client)})
    assert saved.status_code == 302 and "/sales/" in saved.headers["Location"]
    assert "5,001" not in page(client, saved.headers["Location"])
