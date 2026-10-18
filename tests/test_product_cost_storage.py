"""Product cost on a sales line: kept exactly, and an older sales.db gains the column without losing a line."""
import sqlite3
from datetime import date
from decimal import Decimal

from gambit.sales_import import SalesKind, SalesLine
from gambit.sales_store import SalesStore
from gambit.sales_store import store as store_module


def save(store, lines):
    return store.save_upload("alice", "b1", kind=SalesKind.DETAIL, layout=None, layout_label=None, matching_source="owner",
                             source_sha256="a" * 64, matching_json="{}", rows_left_out=0, lines=lines)


def test_a_product_cost_is_kept_exactly_and_a_missing_one_stays_missing(tmp_path):
    store = SalesStore(str(tmp_path / "sales.db"))
    upload = save(store, [SalesLine(2, Decimal("36.10"), date(2026, 4, 6), item="Tote", product_cost=Decimal("12.00")),
                          SalesLine(3, Decimal("30.40"), date(2026, 4, 7), item="Bottle")])
    got = store.lines("alice", upload)
    assert [l.product_cost for l in got] == [Decimal("12.00"), None]


def test_a_version_1_database_is_upgraded_in_place_and_keeps_its_lines(tmp_path):
    path = str(tmp_path / "sales.db")
    conn = sqlite3.connect(path)
    conn.executescript(store_module._SCHEMA)   # exactly what a version 1 file held
    conn.execute("INSERT INTO sales_uploads VALUES ('u1','alice','b1','detail',NULL,NULL,'owner','x','{}','2024-01-05','2024-01-05',1,0,'t')")
    conn.execute("INSERT INTO sales_lines (upload_id,line_no,source_row,sale_date,amount,item) VALUES ('u1',1,2,'2024-01-05','9.00','Latte')")
    conn.commit()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    conn.close()
    store = SalesStore(path)
    got = store.lines("alice", "u1")
    assert [(l.amount, l.item, l.product_cost) for l in got] == [(Decimal("9.00"), "Latte", None)]
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0] == 3
