"""Zero-input Task 12: a saved doubt is explicit, editable and owner scoped."""
import io
import json
import re
from dataclasses import replace
from decimal import Decimal
from types import MappingProxyType

import pytest

from test_financial_upload_web import FinEnv
from gambit.assumptions import Assumption, from_json, to_json
from gambit.sales_import import Field
from gambit.sales_import.proof import Candidate, ProofOutcome
from gambit.web import sales_flow

OWNER = "id-alice@test.co"


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})


def data(start=1, amount=10):
    return ("Order Date,Order ID,Product,Net Sales,Alternate\r\n" + "".join(
        f"2026-01-{d:02d},A{start}-{d},Tote,{amount},{amount + 2}\r\n" for d in range(start, start + 7))).encode()


def upload(env, client, raw):
    response = client.post("/financials/upload", data={"csrf": env.csrf(client), "return_to": "dashboard",
        "business_label": "", "file": (io.BytesIO(raw), "sales.csv")}, content_type="multipart/form-data")
    assert response.status_code == 302
    location = response.headers["Location"].split("?")[0]
    assert location.startswith("/sales/"), location
    return location


def source(env, location):
    return env.app.extensions["gambit"].sources_store().get(OWNER, "sales", location.rsplit("/", 1)[1])


def choose(env, client, location, assumption, value):
    return client.post(f"/financials/source/sales/{location.rsplit('/', 1)[1]}/change",
        data={"csrf": env.csrf(client), "assumption": assumption, "value": value})


def overlap_setup(env):
    client = env.signed_in("alice@test.co")
    first = upload(env, client, data())
    second = upload(env, client, data(3, 20))
    a = next(a for a in from_json(source(env, second).assumptions_json) if a.id == "overlap")
    return client, first, second, a


def test_an_overlapping_upload_is_saved_and_asks_on_the_report(env):
    client, first, second, a = overlap_setup(env)
    assert a.value == "keep_both" and a.confirm
    assert a.choices[1][0] == "replace:" + first.rsplit("/", 1)[1]
    page = client.get(second).get_data(as_text=True)
    assert "1 thing to confirm" in page and "Replace the earlier upload" in page
    assert "Your dashboard uses the newest upload" in page
    assert 'type="submit" name="value"' in page


def test_keep_both_clears_only_the_overlap_doubt_without_replacing_the_report(env):
    client, first, second, _ = overlap_setup(env)
    response = choose(env, client, second, "overlap", "keep_both")
    assert response.status_code == 302 and response.headers["Location"] == second
    assert client.get(first).status_code == client.get(second).status_code == 200
    assert not next(a for a in from_json(source(env, second).assumptions_json) if a.id == "overlap").confirm


def test_replace_on_the_card_deletes_the_previous_upload_and_its_cells(env):
    client, first, second, a = overlap_setup(env)
    response = choose(env, client, second, "overlap", a.choices[1][0])
    assert response.status_code == 302 and response.headers["Location"] == second
    assert client.get(first).status_code == 404 and source(env, first) is None
    assert client.get(second).status_code == 200
    assert not next(a for a in from_json(source(env, second).assumptions_json) if a.id == "overlap").confirm


def test_an_unlisted_replacement_id_is_refused_and_changes_nothing(env):
    client, first, second, _ = overlap_setup(env)
    assert choose(env, client, second, "overlap", "replace:made-up-upload-id").status_code == 400
    assert client.get(first).status_code == 200 and source(env, first) is not None


def test_another_owner_cannot_confirm_or_replace_from_the_card(env):
    _, first, second, a = overlap_setup(env)
    bob = env.signed_in("bob@test.co")
    assert choose(env, bob, second, "overlap", a.choices[1][0]).status_code == 404
    assert source(env, first) is not None and source(env, second) is not None


def test_confirmation_still_requires_csrf(env):
    client, first, second, a = overlap_setup(env)
    response = client.post(f"/financials/source/sales/{second.rsplit('/', 1)[1]}/change",
        data={"assumption": "overlap", "value": a.choices[1][0]})
    assert response.status_code == 403 and source(env, first) is not None


def test_source_assumptions_update_is_owner_scoped_and_preserves_other_data(env):
    client = env.signed_in("alice@test.co")
    location = upload(env, client, data())
    saved = source(env, location)
    store = env.app.extensions["gambit"].sources_store()
    value = to_json((Assumption("date_order", "Dates", "MDY", "your choice", (("MDY", "Month first"),)),))
    assert not store.set_assumptions("id-bob@test.co", "sales", saved.report_id, value)
    assert store.get(OWNER, "sales", saved.report_id) == saved
    assert store.set_assumptions(OWNER, "sales", saved.report_id, value)
    after = source(env, location)
    assert after.data == saved.data and after.options_json == saved.options_json and after.created_at == saved.created_at
    assert after.assumptions_json == value


def test_proved_rival_amount_columns_are_saved_with_a_card_and_recalculate(env, monkeypatch):
    original = sales_flow.prove

    def disagree(raw, options, candidates, **kwargs):
        outcome = original(raw, options, candidates, **kwargs)
        chosen = outcome.chosen
        if chosen is None:
            return outcome
        primary = replace(chosen, source="headings")
        columns = {i: f for i, f in chosen.suggestion.columns.items() if f is not Field.AMOUNT}
        columns[4] = Field.AMOUNT
        rival = Candidate("ai", replace(chosen.suggestion, columns=MappingProxyType(columns)))
        return ProofOutcome("doubt", primary, outcome.result,
                            ((primary, Decimal("70")), (rival, Decimal("84"))))

    monkeypatch.setattr(sales_flow, "prove", disagree)
    client = env.signed_in("alice@test.co")
    location = upload(env, client, data())
    saved = source(env, location)
    assumption = next(a for a in from_json(saved.assumptions_json) if a.id == "amount")
    assert assumption.confirm and assumption.value == "headings"
    assert "$70.00" in dict(assumption.choices)["headings"] and "$84.00" in dict(assumption.choices)["ai"]
    assert json.loads(saved.options_json)["rivals"]["ai"]["4"] == "amount"
    page = client.get(location).get_data(as_text=True)
    assert "1 thing to confirm" in page and "$84.00" in page
    response = choose(env, client, location, "amount", "ai")
    assert response.status_code == 302 and response.headers["Location"].startswith("/sales/")
    changed = response.headers["Location"].split("?")[0]
    assert "$84.00" in client.get(changed).get_data(as_text=True)
    assert client.get(location).status_code == 404
    assert not next(a for a in from_json(source(env, changed).assumptions_json) if a.id == "amount").confirm
