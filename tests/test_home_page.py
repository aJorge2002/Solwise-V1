"""The Home page: where the owner is, what to do next, every file in one list, which of the six areas their files unlock."""
from types import SimpleNamespace as NS

from gambit.web.home_page import build_home


def link(endpoint, **kw):
    return "/" + endpoint + "".join(f"/{v}" for v in kw.values())


def home(**kw):
    base = dict(reports=[], sales=[], balance=[], docs=[], held=[], link=link, seconds_left=lambda r: 600)
    return build_home(**{**base, **kw})


PL = NS(report_id="r1", business_label="Unnamed business", created_at="2026-10-12T20:57:00")
SALES = NS(upload_id="s1", layout_label="Square item sales", created_at="2026-10-13T07:00:00", date_from="2026-01-01", date_to="2026-06-30", rows_read=420)
HELD = NS(upload_id="h1", filename="cash.csv", kind="cashflow", created_at=100.0, batch_id=None)


def test_a_brand_new_owner_is_told_to_upload_one_file_and_sees_no_empty_tables():
    h = home()
    assert h["empty"] and h["next"]["title"] == "Upload your first file" and h["next"]["url"] == "#upload" and h["files"] == []
    assert [s["state"] for s in h["steps"]] == ["current", "todo", "todo", "todo"]
    assert all(a["status"] == "Needs a file" and a["more"] for a in h["areas"])


def test_a_file_waiting_to_be_checked_is_the_next_step_and_comes_first():
    h = home(reports=[PL], held=[HELD])
    assert h["next"]["title"] == "Finish checking cash.csv" and h["next"]["button"] == "Continue" and h["next"]["url"] == "/financial_check/h1"
    assert h["files"][0].status == "Needs review" and h["files"][0].kind == "Cash flow" and "11 more minutes" in h["files"][0].detail
    assert [s["state"] for s in h["steps"]] == ["done", "current", "todo", "todo"]


def test_files_uploaded_together_are_one_row_that_opens_the_batch_page():
    a, b = NS(**{**HELD.__dict__, "upload_id": "a", "batch_id": "B1"}), NS(**{**HELD.__dict__, "upload_id": "b", "batch_id": "B1", "created_at": 101.0})
    h = home(held=[a, b])
    assert len(h["files"]) == 1 and h["files"][0].title == "2 files you uploaded together" and h["files"][0].url == "/financial_batch/B1"


def test_every_kind_of_saved_report_is_in_one_list_newest_first_with_a_readable_title():
    docs = [{"doc_id": "d1", "kind": "cashflow", "label": "Harbor cash", "created_at": "2026-10-13T12:00:00"}]
    h = home(reports=[PL], sales=[SALES], docs=docs, balance=[NS(report_id="b1", label="Harbor bs", created_at="2026-10-11T00:00:00")])
    assert [f.kind for f in h["files"]] == ["Cash flow", "Sales", "Profit and loss", "Balance sheet"]
    assert h["files"][2].title == "Profit and loss" and h["files"][2].when == "12 Oct 2026" and "Unnamed" not in "".join(f.title for f in h["files"])
    assert h["files"][1].detail == "Jan – Jun 2026 · 420 rows" and h["files"][0].url == "/financial_document_report/d1"


def test_the_six_areas_say_what_each_file_unlocks_and_what_to_add():
    only_pl = {a["key"]: a for a in home(reports=[PL])["areas"]}
    assert only_pl["marketing"]["status"] == "Ready" and only_pl["efficiency"]["status"] == "Ready"
    assert only_pl["revenue"]["status"] == "Partly" and "sales export" in only_pl["revenue"]["more"]
    assert only_pl["retention"]["status"] == "Needs a file" and "sales export" in only_pl["retention"]["more"]
    both = home(reports=[PL], sales=[SALES])
    assert all(a["status"] == "Ready" for a in both["areas"]) and both["next"]["title"] == "See what your files say"


def test_with_a_profit_and_loss_only_it_suggests_a_sales_file_and_with_sales_only_a_profit_and_loss():
    assert home(reports=[PL])["next"]["title"] == "Add a sales export to unlock more"
    assert home(sales=[SALES])["next"]["title"] == "Add a profit and loss to unlock more"
