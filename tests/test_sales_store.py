"""M6 Task 6: sales.db keeps owner-scoped uploads, lines and customers; names can be deleted for real."""
from datetime import date
from decimal import Decimal

import pytest

from gambit.sales_import import SalesKind, SalesLine
from gambit.sales_store import MAX_UPLOADS_PER_OWNER, SalesStore, UploadLimitReached


def lines(*rows):
    return [SalesLine(source_row=r, amount=Decimal(a), sale_date=d, customer_name=n, item="Latte")
            for r, a, d, n in rows]


JAN = lines((2, "9.00", date(2024, 1, 5), "Jane Doe"), (3, "3.25", date(2024, 1, 6), None))
FEB = lines((2, "4.50", date(2024, 2, 11), "Jane Doe"), (3, "18.00", date(2024, 2, 12), "Ann Lee"))


@pytest.fixture
def store(tmp_path):
    return SalesStore(str(tmp_path / "sales.db"))


def save(store, owner="alice", business="b1", data=JAN, sha="a" * 64, **kw):
    return store.save_upload(owner, business, kind=SalesKind.DETAIL, layout="square_item_sales",
                             layout_label="Square item sales", matching_source="layout", source_sha256=sha,
                             matching_json="{}", rows_left_out=0, lines=data, **kw)


def test_save_and_read_back_exact_amounts_and_source_rows(store):
    upload_id = save(store)
    saved = store.get_upload("alice", upload_id)
    assert saved.date_from == date(2024, 1, 5) and saved.date_to == date(2024, 1, 6) and saved.rows_read == 2
    got = store.lines("alice", upload_id)
    assert [(l.source_row, l.amount, l.customer_name) for l in got] == [(2, Decimal("9.00"), "Jane Doe"),
                                                                        (3, Decimal("3.25"), None)]


def test_another_owner_sees_nothing(store):
    upload_id = save(store)
    assert store.get_upload("bob", upload_id) is None
    assert store.lines("bob", upload_id) == []
    assert store.delete_upload("bob", upload_id) is False
    assert store.get_upload("alice", upload_id) is not None


def test_a_returning_customer_keeps_one_code_across_uploads(store):
    a, b = save(store), save(store, data=FEB, sha="b" * 64)
    jane = {l.customer_code for u in (a, b) for l in store.lines("alice", u) if l.customer_name == "Jane Doe"}
    assert len(jane) == 1


def test_duplicate_and_overlap(store):
    upload_id = save(store)
    assert store.find_duplicate("alice", "b1", "a" * 64, SalesKind.DETAIL, "{}") == upload_id
    assert store.find_duplicate("alice", "b1", "a" * 64, SalesKind.DETAIL, '{"x":1}') is None
    assert [u.upload_id for u in store.overlapping("alice", "b1", date(2024, 1, 6), date(2024, 2, 1))] == [upload_id]
    assert store.overlapping("alice", "b1", date(2024, 2, 1), date(2024, 2, 28)) == []
    assert store.overlapping("alice", "b2", date(2024, 1, 1), date(2024, 12, 31)) == []


def test_replace_removes_the_earlier_upload_in_the_same_transaction(store):
    first = save(store)
    second = save(store, data=JAN, sha="c" * 64, replace_upload_id=first)
    assert store.get_upload("alice", first) is None and store.get_upload("alice", second) is not None


def test_replacing_an_upload_keeps_each_customers_code(store):
    first = save(store)                                                    # Jane Doe gets code 1
    save(store, data=lines((2, "18.00", date(2024, 3, 1), "Ann Lee")), sha="d" * 64)   # Ann Lee gets code 2
    second = save(store, data=JAN, sha="c" * 64, replace_upload_id=first)
    assert {l.customer_code for l in store.lines("alice", second) if l.customer_name == "Jane Doe"} == {1}


def test_delete_customer_names_removes_them_from_the_file_bytes(store, tmp_path):
    upload_id = save(store)
    assert store.delete_customer_names("alice", "b1") == 1
    assert [l.customer_name for l in store.lines("alice", upload_id)] == [None, None]
    assert all(l.customer_code is not None for l in store.lines("alice", upload_id) if l.source_row == 2)
    assert b"Jane Doe" not in (tmp_path / "sales.db").read_bytes()


def test_delete_upload_removes_rows_and_orphan_customers(store, tmp_path):
    upload_id = save(store)
    assert store.delete_upload("alice", upload_id) is True
    assert store.lines("alice", upload_id) == []
    assert b"Jane Doe" not in (tmp_path / "sales.db").read_bytes()


def test_the_upload_limit(store):
    for i in range(MAX_UPLOADS_PER_OWNER):
        save(store, sha=f"{i:064x}")
    with pytest.raises(UploadLimitReached):
        save(store, sha="f" * 64)
