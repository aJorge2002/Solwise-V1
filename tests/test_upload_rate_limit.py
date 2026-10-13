"""Launch gate task 6 (D5): 20 uploads an hour and 60 a day per account, P&L and sales together, refused files
included; checked before the file is read; per account; 413 and CSRF failures do not count."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text

from gambit.web.upload_limits import DAY, HOUR, UploadRateLimit

SALES = (Path(__file__).parent / "fixtures" / "sales" / "square_item_sales.csv").read_bytes()
PL = b"Account,Jan - Dec 2023\nSales,100\nRent,10\n"


class Clock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def env(tmp_path):
    env = FinEnv(tmp_path)
    env.clock = Clock()
    env.app.extensions["gambit"].upload_limit = UploadRateLimit(clock=env.clock)
    return env


def post(env, client, data=PL, name="statement.csv", csrf=True):
    form = {"csrf": env.csrf(client) if csrf else "wrong", "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def held(env):
    return len(env.app.extensions["gambit"].held_uploads)


def test_the_21st_upload_in_an_hour_is_refused_before_the_file_is_read(env):
    alice = env.signed_in("alice@test.co")
    for _ in range(20):
        assert post(env, alice).status_code == 302
    before = held(env)
    response = post(env, alice)
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    page = text(response)
    assert "You have uploaded 20 files in the last hour" in page and "Nothing was saved." in page
    assert held(env) == before  # the file was not read or held


def test_refused_files_count_and_both_kinds_share_one_count(env):
    alice = env.signed_in("alice@test.co")
    for _ in range(5):
        assert post(env, alice, b"", "empty.csv").status_code == 400  # refused, still counted
    for _ in range(5):
        assert post(env, alice, SALES, "sales.csv").status_code == 302
    for _ in range(10):
        assert post(env, alice).status_code == 302
    assert post(env, alice, SALES, "sales.csv").status_code == 429


def test_the_hour_window_slides(env):
    alice = env.signed_in("alice@test.co")
    for _ in range(20):
        post(env, alice)
    env.clock.now += HOUR - 1
    assert post(env, alice).status_code == 429
    env.clock.now += 1
    assert post(env, alice).status_code == 302


def test_the_day_limit_is_60(env):
    alice = env.signed_in("alice@test.co")
    for _ in range(3):
        for _ in range(20):
            assert post(env, alice).status_code == 302
        env.clock.now += HOUR
    response = post(env, alice)
    assert response.status_code == 429 and "60 files today" in text(response)
    env.clock.now += DAY
    assert post(env, alice).status_code == 302


def test_one_account_does_not_limit_another(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    for _ in range(20):
        post(env, alice)
    assert post(env, alice).status_code == 429
    assert post(env, bob).status_code == 302


def test_csrf_and_too_large_failures_do_not_count(env):
    alice = env.signed_in("alice@test.co")
    for _ in range(25):
        assert post(env, alice, csrf=False).status_code == 403
    limit = env.app.config["MAX_CONTENT_LENGTH"]
    env.app.config["MAX_CONTENT_LENGTH"] = 200
    for _ in range(25):
        assert post(env, alice, b"x" * 1000).status_code == 413
    env.app.config["MAX_CONTENT_LENGTH"] = limit
    assert post(env, alice).status_code == 302


def test_the_limiter_alone():
    clock = Clock()
    limit = UploadRateLimit(clock=clock)
    for _ in range(20):
        assert limit.check("a") is None
        limit.record("a")
    kind, wait = limit.check("a")
    assert kind == "hour" and 0 < wait <= HOUR
    limit.forget("a")
    assert limit.check("a") is None
