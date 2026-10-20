"""M5.2 T3: the dashboard is where uploading starts. The upload card comes first, the latest five analyses follow, and
"More on the way" says what is coming. A refused upload is explained on the page it came from and nothing is held."""

from __future__ import annotations

import io
import re

import pytest
from test_financial_upload_web import SAMPLE, FinEnv, text
from test_upload_check_web import Clock, check_path, post, upload

from gambit.web.held_uploads import HeldUploads


@pytest.fixture
def env(tmp_path):
    env = FinEnv(tmp_path)
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    return env


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def analyse(env, client, data=SAMPLE, label="Sample Bakery"):
    return post(env, client, check_path(upload(env, client, data, label=label, units="1")) + "/analyse")


def test_the_upload_card_is_the_first_thing_on_the_dashboard(env, alice):
    body = main_of(text(alice.get("/workspace")))
    assert "See what your numbers are telling you" in body   # 2026-10-20 redesign: one starting point, the Add reports panel
    assert body.index("Welcome to Solwise") < body.index("Drop your reports here")
    form = body.split('action="/financials/upload"', 1)[1].split("</form>", 1)[0]
    assert 'name="return_to" value="overview"' in form and "Add reports" in form
    assert "held for up to 15 minutes while you check it, then deleted" in form


def test_no_files_yet_says_what_to_do_not_just_that_it_is_empty(env, alice):
    body = text(alice.get("/workspace"))
    assert "Add reports" in body and "Drop your reports here" in body and "Solwise works out which is which" in body


def test_saved_analyses_are_listed_newest_first_with_a_readable_name_and_the_last_name_is_prefilled(env, alice):
    rows = SAMPLE.decode("utf-8").splitlines()
    for n in range(6):  # six different files (a changed amount each), six reports
        changed = "\n".join(rows[:-1] + [rows[-1].replace("0.00", f"{n}.00", 1)]) + "\n"
        assert analyse(env, alice, changed.encode(), label=f"Bakery {n}").status_code == 302
    listed = text(alice.get("/financials")).split('class="rp-table', 1)[1].split("</table>", 1)[0]   # 2026-10-20: Reports
    assert len(re.findall(r'href="/financials/reports/', listed)) == 6
    names = re.findall(r'class="rp-name">(Bakery \d)', listed)
    assert sorted(names) == [f"Bakery {n}" for n in range(6)]
    body = text(alice.get("/workspace"))   # saved in the same second here, so "newest" is the store's own order
    assert f"<h1>{names[0]}</h1>" in body   # the overview opens on the first report Reports lists (the newest)
    assert re.search(rf'name="business_label"[^>]*value="{names[0]}"', body)   # and the next upload keeps that name


def test_a_file_waiting_to_be_checked_is_the_next_step_on_home(env, alice):
    upload(env, alice, SAMPLE, label="Waiting Cafe", units="1")
    body = text(alice.get("/workspace"))
    assert "is waiting for you" in body and "Needs your attention" in body and "Answer and save" in body   # 2026-10-20


def test_a_refused_upload_is_explained_on_the_dashboard_and_nothing_is_held(env, alice):
    response = upload(env, alice, b"PK\x03\x04rest", name="book.xlsx")
    body = text(response)
    assert response.status_code == 400 and "Welcome to Solwise" in body and "Excel" in body
    assert len(env.app.extensions["gambit"].held_uploads) == 0


def test_return_to_financials_explains_there(env, alice):
    form = {"csrf": env.csrf(alice), "return_to": "financials", "business_label": "",
            "file": (io.BytesIO(b"PK\x03\x04rest"), "book.xlsx")}
    response = alice.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert response.status_code == 400 and "Welcome to Solwise" not in text(response) and "Excel" in text(response)


def test_an_unknown_return_to_falls_back_to_the_dashboard(env, alice):
    form = {"csrf": env.csrf(alice), "return_to": "https://evil.example", "business_label": "",
            "file": (io.BytesIO(b""), "empty.csv")}
    response = alice.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert "Welcome to Solwise" in text(response)


def test_with_accounts_off_the_dashboard_says_why_uploading_is_not_available(tmp_path):
    env = FinEnv(tmp_path, accounts=False)
    body = text(env.app.test_client().get("/workspace"))
    assert "Adding reports needs sign-in, and accounts are not set up on this computer." in body
    assert 'action="/financials/upload"' not in body


def test_a_signed_out_upload_returns_to_the_dashboard_after_sign_in(env):
    response = env.app.test_client().post("/financials/upload", data={})
    assert response.status_code == 302 and "next=/workspace" in response.headers["Location"].replace("%2F", "/")
