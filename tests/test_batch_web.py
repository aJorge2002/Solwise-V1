"""R4: several files in one upload. Each is held and checked on its own; one batch page shows both checks per file; one tick covers the batch."""
import io
import re
from pathlib import Path

import pytest
from insights_support import DECLINING
from test_financial_upload_web import FinEnv, text
from test_review_web import BALANCE, ON, SALES, Reviewer

PDF_LINES = None


def upload_many(env, client, files, **form):
    data = {"csrf": env.csrf(client), "return_to": "dashboard", "unit_scale": "1", **form,
            "file": [(io.BytesIO(content), name) for name, content in files]}
    return client.post("/financials/upload", data=data, content_type="multipart/form-data")


def make(tmp_path, reviewer=None, **extra):
    return FinEnv(tmp_path, model=reviewer or Reviewer(), extra_env={**ON, **extra})


THREE = [("sales.csv", SALES), ("bs.csv", BALANCE), ("pl.csv", DECLINING)]


def test_three_files_become_one_batch_page_with_a_row_each(tmp_path):
    env = make(tmp_path)
    client = env.signed_in("alice@test.co")
    response = upload_many(env, client, THREE)
    assert response.status_code == 302 and "/financials/batch/" in response.headers["Location"]
    page = text(client.get(response.headers["Location"]))
    for expected in ("3 files", "sales.csv", "bs.csv", "pl.csv", "Sales", "Balance sheet", "Profit and loss", "Check 1: Python", "Check 2: AI"):
        assert expected in page
    assert page.count("Not run yet") == 3


def test_a_single_file_still_goes_straight_to_its_own_check_page(tmp_path):
    env = make(tmp_path)
    client = env.signed_in("alice@test.co")
    response = upload_many(env, client, [("bs.csv", BALANCE)])
    assert "/financials/check/" in response.headers["Location"]


def test_a_refused_file_in_a_batch_is_named_and_the_rest_carry_on(tmp_path):
    env = make(tmp_path)
    client = env.signed_in("alice@test.co")
    response = upload_many(env, client, [("old.xls", b"\xd0\xcf\x11\xe0" + b"0" * 50), ("bs.csv", BALANCE), ("pl.csv", DECLINING)])
    page = text(client.get(response.headers["Location"]))
    assert "old.xls was not accepted" in page and "Older Excel files" in page and "2 files" in page and "bs.csv" in page


def test_too_many_files_or_only_refused_files_are_explained(tmp_path):
    env = make(tmp_path)
    client = env.signed_in("alice@test.co")
    six = upload_many(env, client, [(f"f{i}.csv", DECLINING) for i in range(6)])
    assert six.status_code == 400 and "up to 5 files" in text(six)
    none = upload_many(env, client, [("a.xls", b"\xd0\xcf\x11\xe0" + b"0" * 50), ("b.json", b"{}")])
    assert none.status_code == 400 and "None of these files could be used" in text(none)


def test_one_tick_runs_the_second_check_on_each_ready_file_and_each_is_metered(tmp_path):
    reviewer = Reviewer()
    env = make(tmp_path, reviewer)
    client = env.signed_in("alice@test.co")
    batch = upload_many(env, client, THREE).headers["Location"]
    page = text(client.get(batch))
    assert "3 credits" in page and "Run the second check on 3 files" in page
    no_tick = client.post(batch + "/review", data={"csrf": env.csrf(client)})
    assert no_tick.status_code == 302 and reviewer.calls == [] and env.ledger_rows() == []
    assert "Tick the box" in text(client.get(batch))
    client.post(batch + "/review", data={"csrf": env.csrf(client), "ai_consent": "1"})
    assert len(reviewer.calls) == 3 and len(env.ledger_rows()) == 3 and {r[-1] for r in env.ledger_rows()} == {1}
    after = text(client.get(batch))
    assert "The second check ran on 3 files" in after and after.count("Done, no open concerns") == 3
    client.get(batch), client.get(batch)
    assert len(reviewer.calls) == 3                                  # viewing never calls the model


def test_each_file_in_the_batch_is_saved_on_its_own_after_its_check(tmp_path):
    env = make(tmp_path)
    client = env.signed_in("alice@test.co")
    batch = upload_many(env, client, [("bs.csv", BALANCE), ("pl.csv", DECLINING)]).headers["Location"]
    client.post(batch + "/review", data={"csrf": env.csrf(client), "ai_consent": "1"})
    links = re.findall(r'href="(/financials/check/[^"]+)"', client.get(batch).get_data(as_text=True))
    assert len(links) == 2
    results = [client.post(link + "/analyse", data={"csrf": env.csrf(client)}) for link in links]
    assert sorted(r.headers["Location"].split("/")[2] for r in results) == ["balance", "reports"]


def test_the_same_file_twice_in_one_batch_is_a_concern_that_blocks_one_copy_while_both_are_held(tmp_path):
    env = make(tmp_path, GROQ_API_KEY="")
    client = env.signed_in("alice@test.co")
    batch = upload_many(env, client, [("one.csv", BALANCE), ("two.csv", BALANCE)]).headers["Location"]
    links = re.findall(r'href="(/financials/check/[^"]+)"', client.get(batch).get_data(as_text=True))
    flagged = [link for link in links if "exactly the same contents" in text(client.get(link))]
    assert len(flagged) == 1                                           # one copy is flagged, never both
    assert client.post(flagged[0] + "/analyse", data={"csrf": env.csrf(client)}).status_code == 400
    decide = re.search(r'name="concern" value="([^"]+)"', client.get(flagged[0]).get_data(as_text=True)).group(1)
    client.post(flagged[0] + "/review/decide", data={"csrf": env.csrf(client), "concern": decide})
    assert client.post(flagged[0] + "/analyse", data={"csrf": env.csrf(client)}).status_code == 302   # the owner decided


def test_a_batch_is_private_and_a_new_upload_replaces_the_old_batch(tmp_path):
    reviewer = Reviewer()
    env = make(tmp_path, reviewer)
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    batch = upload_many(env, alice, THREE).headers["Location"]
    assert bob.get(batch).status_code == 404
    assert bob.post(batch + "/review", data={"csrf": env.csrf(bob), "ai_consent": "1"}).status_code == 404 and reviewer.calls == []
    second = upload_many(env, alice, [("bs.csv", BALANCE), ("pl.csv", DECLINING)]).headers["Location"]
    assert alice.get(batch).status_code == 404 and alice.get(second).status_code == 200


def test_a_pdf_in_a_batch_waits_for_its_own_read_and_is_not_reviewed_yet(tmp_path):
    from pdf_support import PNL_LINES, make_pdf
    env = make(tmp_path)
    client = env.signed_in("alice@test.co")
    batch = upload_many(env, client, [("a.pdf", make_pdf([PNL_LINES])), ("bs.csv", BALANCE)]).headers["Location"]
    page = text(client.get(batch))
    assert "waiting for you to send it to the AI" in page and "Run the second check on 1 file" in page
