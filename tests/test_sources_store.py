"""Zero-input Task 7: the cells and choices behind a saved report, owner-only, deleted with it."""
import os
import sqlite3

import pytest

from gambit.sources_store import SourceStore, SourceStoreError


@pytest.fixture
def store(tmp_path):
    return SourceStore(tmp_path / "sources.db")


def _save(store, owner="o1", kind="sales", rid="r" * 16, data=b"x"):
    store.save(owner, kind, rid, filename="a.csv", sheet_index=0, data=data, options_json="{}", assumptions_json="[]")


def test_save_get_round_trip(store):
    store.save("o1", "sales", "r" * 16, filename="a.csv", sheet_index=0, data=b"x,y\r\n1,2\r\n", options_json="{}", assumptions_json="[]")
    got = store.get("o1", "sales", "r" * 16)
    assert got.data == b"x,y\r\n1,2\r\n" and got.filename == "a.csv"


def test_another_owner_never_sees_it(store):
    store.save("o1", "sales", "r" * 16, filename="a.csv", sheet_index=0, data=b"x", options_json="{}", assumptions_json="[]")
    assert store.get("o2", "sales", "r" * 16) is None
    assert store.delete("o2", "sales", "r" * 16) is False
    assert store.get("o1", "sales", "r" * 16) is not None


def test_saving_again_replaces_and_delete_removes(store):
    for data in (b"one", b"two"):
        store.save("o1", "pl", "p" * 16, filename="p.csv", sheet_index=0, data=data, options_json="{}", assumptions_json="[]")
    assert store.get("o1", "pl", "p" * 16).data == b"two"
    assert store.delete("o1", "pl", "p" * 16) is True and store.get("o1", "pl", "p" * 16) is None


def test_an_unknown_kind_or_too_big_data_is_refused(store):
    with pytest.raises(ValueError):
        store.save("o1", "photos", "p" * 16, filename="p", sheet_index=0, data=b"x", options_json="{}", assumptions_json="[]")
    with pytest.raises(ValueError):
        store.save("o1", "pl", "p" * 16, filename="p", sheet_index=0, data=b"x" * (20 * 1024 * 1024 + 1), options_json="{}", assumptions_json="[]")


def test_every_field_comes_back(store):
    store.save("o1", "balance", "b" * 16, filename="bs.xlsx", sheet_index=2, data=b"\x00\x01", options_json='{"a":1}', assumptions_json='["x"]')
    got = store.get("o1", "balance", "b" * 16)
    assert (got.report_kind, got.report_id, got.sheet_index, got.options_json, got.assumptions_json) == ("balance", "b" * 16, 2, '{"a":1}', '["x"]')
    assert got.created_at


def test_the_same_id_under_another_kind_is_a_different_row(store):
    _save(store, kind="sales", data=b"s")
    _save(store, kind="pl", data=b"p")
    assert store.get("o1", "sales", "r" * 16).data == b"s" and store.get("o1", "pl", "r" * 16).data == b"p"


def test_an_owner_is_required(store):
    for bad in ("", "  ", None):
        with pytest.raises(ValueError):
            _save(store, owner=bad)
        with pytest.raises(ValueError):
            store.get(bad, "sales", "r" * 16)


def test_move_renames_the_report_id_for_its_owner_only(store):
    _save(store, data=b"keep")
    store.move("o2", "sales", "r" * 16, "n" * 16)
    assert store.get("o1", "sales", "r" * 16) is not None and store.get("o1", "sales", "n" * 16) is None
    store.move("o1", "sales", "r" * 16, "n" * 16)
    assert store.get("o1", "sales", "r" * 16) is None
    assert store.get("o1", "sales", "n" * 16).data == b"keep"
    assert store.get("o2", "sales", "n" * 16) is None


def test_reopening_an_existing_file_keeps_its_rows(tmp_path):
    path = tmp_path / "sources.db"
    _save(SourceStore(path))
    assert SourceStore(path).get("o1", "sales", "r" * 16).data == b"x"


def test_a_file_with_an_unknown_version_is_refused_and_left_untouched(tmp_path):
    path = tmp_path / "sources.db"
    conn = sqlite3.connect(path)
    conn.executescript("CREATE TABLE other (a TEXT); INSERT INTO other VALUES ('keep'); PRAGMA user_version = 99;")
    conn.close()
    before = path.read_bytes()
    with pytest.raises(SourceStoreError):
        SourceStore(path)
    assert path.read_bytes() == before


def test_the_path_comes_from_the_environment_when_none_is_given():
    from pathlib import Path

    assert SourceStore().path == Path(os.environ["GAMBIT_SOURCES_DB_PATH"]).resolve()


def test_the_app_exposes_the_store_on_its_state(tmp_path):
    from gambit.web.app import create_app

    app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"), sources_db_path=str(tmp_path / "s.db"))
    state = app.extensions["gambit"]
    assert state.sources_store() is state.sources_store()
    assert state.sources_store().path == (tmp_path / "s.db").resolve()
