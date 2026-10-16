"""2026-10-16: a CRM pipeline or a targets sheet that reads is saved straight away; an unstated currency is an assumption."""
import io
import re

import pytest

from crm_support import PIPELINE_CSV, TARGETS_CSV
from gambit.assumptions import from_json
from test_financial_upload_web import FinEnv

OWNER = "id-alice@test.co"


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


def upload(env, client, data, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]


def text(client, location):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", client.get(location).get_data(as_text=True)))


@pytest.mark.parametrize("data, name", [(PIPELINE_CSV, "hubspot_deals.csv"), (TARGETS_CSV, "targets.csv")])
def test_a_crm_file_lands_on_its_report_with_no_other_request(env, data, name):
    client = env.signed_in("alice@test.co")
    location = upload(env, client, data, name)
    assert "/documents/" in location and "/check/" not in location
    assert "Solwise read this file on its own" in text(client, location)


def test_an_unstated_currency_is_a_visible_assumption_that_can_be_changed(env):
    client = env.signed_in("alice@test.co")
    location = upload(env, client, PIPELINE_CSV, "hubspot_deals.csv")
    doc_id = location.split("?")[0].rsplit("/", 1)[1]
    source = env.app.extensions["gambit"].sources_store().get(OWNER, "pipeline", doc_id)
    currency = next(a for a in from_json(source.assumptions_json) if a.id == "currency")
    assert currency.value == "USD" and "does not say" in currency.evidence and not currency.confirm
    changed = client.post(f"/financials/source/pipeline/{doc_id}/change",
                          data={"csrf": env.csrf(client), "assumption": "currency", "value": "GBP"})
    assert changed.status_code == 302 and "GBP" in text(client, changed.headers["Location"])


def test_with_auto_save_off_a_crm_file_still_opens_its_check_page(tmp_path):
    env = FinEnv(tmp_path)
    client = env.signed_in("alice@test.co")
    assert "/check/" in upload(env, client, PIPELINE_CSV, "hubspot_deals.csv")
