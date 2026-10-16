"""Source failures never hide a material sales doubt or erase a held upload."""
import io

import pytest
from test_financial_upload_web import FinEnv
from test_zero_input_auto_save import AMBIGUOUS, OWNER, report_id, store, upload
from gambit.assumptions import from_json, to_json
from gambit.sources_store import SourceStore
from gambit.web.auto_save import AutoSave


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


def test_reupload_preserves_confirmed_source_metadata(env, monkeypatch):
    from dataclasses import replace
    client = env.signed_in("alice@test.co")
    first = upload(env, client, "ambiguous.csv", AMBIGUOUS).headers["Location"]
    rid = report_id(first)
    saved = store(env).get(OWNER, "sales", rid)
    confirmed = tuple(replace(a, confirm=False, evidence="your choice") for a in from_json(saved.assumptions_json))
    store(env).set_assumptions(OWNER, "sales", rid, to_json(confirmed))
    before = store(env).get(OWNER, "sales", rid)

    def must_not_save(*args, **kwargs):
        pytest.fail("An unchanged re-upload must not overwrite its existing source")

    monkeypatch.setattr(SourceStore, "save", must_not_save)
    repeated = upload(env, client, "ambiguous-again.csv", AMBIGUOUS).headers["Location"]
    assert report_id(repeated) == rid
    assert store(env).get(OWNER, "sales", rid) == before
    assert "1 thing to confirm" not in client.get(repeated).get_data(as_text=True)
    assert env.app.extensions["gambit"].held_uploads.pending(OWNER) == []


@pytest.mark.parametrize("failure", ["source_write", "options_after_save"])
def test_material_source_failure_returns_the_same_held_reading_to_check(env, monkeypatch, failure):
    def broken(*args, **kwargs):
        raise OSError("sensitive error detail")

    monkeypatch.setattr(SourceStore if failure == "source_write" else AutoSave,
                        "save" if failure == "source_write" else "saved_options", broken)
    client = env.signed_in("alice@test.co")
    response = upload(env, client, "ambiguous.csv", AMBIGUOUS)
    location = response.headers["Location"]
    assert "/financials/check/" in location
    state = env.app.extensions["gambit"]
    held = state.held_uploads.pending(OWNER)
    assert len(held) == 1 and held[0].owner_id == OWNER and held[0].data == AMBIGUOUS
    assert held[0].sales_options.date_order == "MDY"
    assert any(a.id == "date_order" and a.confirm for a in held[0].assumptions)
    assert state.sales_store().list_uploads(OWNER) == []
    page = client.get(location)
    assert page.status_code == 200
    assert "could not keep the choices" in page.get_data(as_text=True)


def test_failed_material_save_preserves_other_reports_and_batch_files(env, monkeypatch):
    client = env.signed_in("alice@test.co")
    original = upload(env, client, "fictitious_sales_export.csv").headers["Location"]

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(SourceStore, "save", broken)
    response = client.post("/financials/upload", data={"csrf": env.csrf(client), "return_to": "dashboard",
        "business_label": "", "file": [(io.BytesIO(AMBIGUOUS), "one.csv"),
            (io.BytesIO(AMBIGUOUS.replace(b"6.00", b"8.00")), "two.csv")]}, content_type="multipart/form-data")
    assert response.status_code == 302 and "/financials/batch/" in response.headers["Location"]
    state = env.app.extensions["gambit"]
    pending = state.held_uploads.pending(OWNER)
    assert len(pending) == 2 and pending[0].batch_id == pending[1].batch_id and pending[0].batch_id
    assert all(p.sales_options.date_order == "MDY" for p in pending)
    assert client.get(original).status_code == 200
    assert len(state.sales_store().list_uploads(OWNER)) == 1
    assert client.get(response.headers["Location"]).status_code == 200
